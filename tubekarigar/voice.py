"""Turns the script into speech. Every engine returns the audio and the start and end of each word."""
from __future__ import annotations

import asyncio
import contextvars
import html
import io
import re
import shutil
import tarfile
import tempfile
import threading
import wave
from functools import lru_cache, partial
from pathlib import Path

import numpy as np

from . import config, languages
from .aloud import aloud, own_list, share
from .languages import joiner
from .net import breaker
from .text import ends_phrase, nfc, split_sentences, split_words, spoken_words
from .util import DATA, MODELS, Problem, digest, log, read_json, replace_retry, run_ffmpeg, side_by_side, write_atomic, write_json

RATE = 48000
EDGE_LAG = 0.05        # the MP3 decoder delays the sound slightly; measured on this voice
# Less rumble and boom, a little more of what makes words clear
CLEAR = "highpass=f=75,equalizer=f=240:t=q:w=0.9:g=-1.5,equalizer=f=3300:t=q:w=0.8:g=2.5"
GAP = {"short": 0.20, "long": 0.35}
BREATH = (1.0, 1.35, 0.85, 1.6, 0.95, 1.25)  # a person never leaves the same pause twice
PACE = (0, 2, -2, 1, -1, 3)  # nor does anybody speak every part at exactly the same speed (percent)
REST = {"short": (0.36, 0.20), "long": (0.48, 0.24)}  # the longest pause after a sentence, and after a comma
NO_REST = 0.16         # the longest pause where nothing is written
EDGE_TIMEOUT = 75

VOICES = {**languages.VOICES,
          "offline-bn": {"name": "Offline Bangla", "language": "bn", "engine": "offline", "label": "backup, robotic"}}
PATIENCE = 5  # how often a voice that can speak is asked for the same sentence
SPARE = 2  # how many other natural voices are tried when the chosen one fails
OFFLINE = {"bn": {
    "folder": "vits-coqui-bn-custom_female",
    "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-coqui-bn-custom_female.tar.bz2",
    "bytes": 108053596, "files": ("model.onnx", "tokens.txt"), "min_model": 100_000_000}}


# ---------------------------------------------------------------- lining words up with sound

def align(words: list[str], events: list[tuple[float, float, str]], total: float, gap: str = " ") -> list[tuple[float, float]]:
    """Give each written word the time of the spoken events inside it. Gaps are filled evenly."""
    text, spans = "", []
    for w in words:
        spans.append((len(text), len(text) + len(w)))
        text += w + gap
    times: list[list[float] | None] = [None] * len(words)
    cursor = 0
    for start, end, said in events:
        said = nfc(html.unescape(said)).strip()
        at = text.find(said, cursor) if said else -1
        if at < 0:
            continue
        cursor = at + len(said)
        inside = [i for i, (a, b) in enumerate(spans) if a < cursor and b > at]
        # One sound can hold several written words, like “In 1997”. They share its time. A digit takes longer to say.
        weight = [sum(4 if c.isdigit() else 1 for c in words[i]) for i in inside]
        t = start
        for i, share in zip(inside, weight):
            s, t = t, t + (end - start) * share / sum(weight)
            times[i] = [min(times[i][0], s), max(times[i][1], t)] if times[i] else [s, t]
    i = 0
    while i < len(words):
        if times[i]:
            i += 1
            continue
        j = i
        while j < len(words) and not times[j]:
            j += 1
        a = times[i - 1][1] if i else 0.0
        b = times[j][0] if j < len(words) else max(total, a)
        step = max(0.0, b - a) / (j - i)
        for k in range(i, j):
            times[k] = [a + step * (k - i), a + step * (k - i + 1)]
        i = j
    out, last = [], 0.0
    for s, e in times:  # never backwards, never outside the sound
        s = min(max(s, last), total)
        e = min(max(e, s + 0.02), total) if s < total else total
        out.append((round(s, 3), round(e, 3)))
        last = s
    return out


# ---------------------------------------------------------------- engines

def rest(seconds: float) -> None:
    threading.Event().wait(seconds)


_finer = contextvars.ContextVar("finer", default=False)


@lru_cache(maxsize=1)
def _twice_the_quality() -> None:
    """The service also sends its sound with twice the data. The library has no setting for it and always asks for the small one."""
    from aiohttp import ClientWebSocketResponse as Line
    send = Line.send_str

    async def better(self, data, *a, **k):
        return await send(self, data.replace("24khz-48kbitrate", "24khz-96kbitrate") if _finer.get() else data, *a, **k)
    Line.send_str = better


def whole(voice: str) -> str:
    """The voice's full name. The library refuses the short names of some languages, such as Inuktitut."""
    place, name = voice.rsplit("-", 1)
    return f"Microsoft Server Speech Text to Speech Voice ({place}, {name})"


class Quiet(Problem):
    """The service took the words and sent no sound: this one voice has a bad hour, the others usually work."""


async def _edge_one(text: str, voice: str, rate: str) -> tuple[bytes, list]:
    import edge_tts
    audio, events = bytearray(), []
    async for part in edge_tts.Communicate(text, whole(voice), rate=rate, boundary="WordBoundary").stream():
        if part["type"] == "audio":
            audio += part["data"]
        elif part["type"] == "WordBoundary":
            s = part["offset"] / 1e7 + EDGE_LAG
            events.append((s, s + part["duration"] / 1e7, part["text"]))
    return bytes(audio), events


def _to_pcm(audio: bytes) -> np.ndarray:
    raw = run_ffmpeg(["-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", str(RATE), "pipe:1"], stdin=audio, timeout=60).stdout
    return np.frombuffer(raw, dtype="<i2")


def _quiet(pcm: np.ndarray, a: int, b: int) -> tuple[int, int]:
    """The longest stretch without sound between two places."""
    step = RATE // 200
    a, n = max(0, a), max(0, (min(b, len(pcm)) - max(0, a)) // step)
    if not n:
        return a, a
    x = pcm[a:a + n * step].astype(np.float32).reshape(n, step)
    still = np.concatenate([[0], np.sqrt((x * x).mean(axis=1)) < 130, [0]])
    edges = np.flatnonzero(np.diff(still))
    if not len(edges):
        return a, a
    runs = edges.reshape(-1, 2)
    first, last = runs[np.argmax(runs[:, 1] - runs[:, 0])]
    return a + int(first) * step, a + int(last) * step


def breathe(pcm: np.ndarray, times: list, words: list[str], fmt: str, n: int = 0) -> tuple[np.ndarray, list]:
    """Most of these voices stop for a whole second after every sentence, which no person does. This shortens such pauses,
    each one a little differently, and never touches a sound."""
    keep, moved, at, cut = [], [], 0, 0.0
    for i, (s, e) in enumerate(times):
        moved.append((round(s - cut, 3), round(e - cut, 3)))
        if i + 1 == len(times):
            break
        end = words[i].rstrip().rstrip("\"'”’»)]）」』")[-1:]
        sentence, comma = REST[fmt]
        most = sentence * BREATH[(n + i) % len(BREATH)] / 1.17 if end in tuple("।॥?!。！？؟۔።။។։….") else comma if ends_phrase(words[i]) else NO_REST
        a, b = _quiet(pcm, int((e - 0.12) * RATE), int((times[i + 1][0] + 0.12) * RATE))
        extra = b - a - int(most * RATE)
        if extra > 0.03 * RATE:
            middle = a + int(most * RATE) // 2
            keep.append(pcm[at:middle])
            at = middle + extra
            cut += extra / RATE
    return np.concatenate([*keep, pcm[at:]]), moved


def edge(text: str, voice: str, language: str, fmt: str, n: int = 0, own=()) -> tuple[np.ndarray, list, str]:
    """Microsoft Edge's free online voices, through an unofficial route that may break one day."""
    if breaker.resting(f"Edge voice {voice}"):
        raise Problem("The Edge voice keeps failing, so it is resting for a few minutes.")
    words, gap = split_words(text, language), joiner(language)
    groups = aloud(words, language, own)
    said = [x for _, x in groups]
    rate = f"{(6 if fmt == 'short' else 0) + PACE[n % len(PACE)]:+d}%"
    _twice_the_quality()
    why, silent = "", 0
    for attempt in range(3):
        try:
            _finer.set(attempt < 2)  # the last try asks for exactly what the library knows
            audio, events = asyncio.run(asyncio.wait_for(_edge_one(gap.join(said), voice, rate), EDGE_TIMEOUT))
            if len(audio) < 1000 or not events:
                raise ValueError("empty answer")
            pcm = _to_pcm(audio)
            breaker.worked(f"Edge voice {voice}")
            pcm, times = breathe(pcm, share(groups, align(said, events, len(pcm) / RATE, gap), words), words, fmt, n)
            return pcm, times, "exact"
        except Exception as e:  # the library raises many different network errors
            why = type(e).__name__
            log.info("edge voice attempt %d: %s: %s", attempt + 1, why, e)
            silent += why == "ConnectionClosedBeforeAudio"
            if silent == 2:  # this voice has gone quiet, sometimes for days: do not make people wait for it
                break
            if attempt < 2:
                rest(1.5 * (attempt + 1))
    breaker.failed(f"Edge voice {voice}")
    raise (Quiet if silent else Problem)(f"The Edge voice did not answer ({why}).")


_offline_lock = threading.Lock()
_offline_cache: dict = {}


def offline_ready(language: str = "bn") -> bool:
    spec = OFFLINE.get(language)
    if not spec:
        return False
    d = MODELS / spec["folder"]
    return all((d / f).exists() for f in spec["files"]) and (d / "model.onnx").stat().st_size >= spec["min_model"]


def _offline_tts(language: str):
    with _offline_lock:
        if language not in _offline_cache:
            import sherpa_onnx
            d = MODELS / OFFLINE[language]["folder"]
            vits = sherpa_onnx.OfflineTtsVitsModelConfig(model=str(d / "model.onnx"), lexicon="", tokens=str(d / "tokens.txt"))
            _offline_cache[language] = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
                model=sherpa_onnx.OfflineTtsModelConfig(vits=vits, num_threads=4, provider="cpu")))
        return _offline_cache[language]


def release_offline() -> None:
    """Give the memory back before rendering starts."""
    with _offline_lock:
        _offline_cache.clear()


# This voice was trained with one-character য় ড় ঢ়, which NFC always splits into two.
_COMPOSE = {"\u09af\u09bc": "\u09df", "\u09a1\u09bc": "\u09dc", "\u09a2\u09bc": "\u09dd"}


def offline_text(spoken: str) -> str:
    for a, b in _COMPOSE.items():
        spoken = spoken.replace(a, b)
    return re.sub(r"[^\u0980-\u09ff।,?! -]", " ", spoken)


def _trim(x: np.ndarray, rate: int) -> np.ndarray:
    loud = np.flatnonzero(np.abs(x) > 0.012)
    if not len(loud):
        return x
    return x[max(0, loud[0] - int(rate * 0.02)): loud[-1] + int(rate * 0.06)]


def offline(text: str, voice: str, language: str, fmt: str, n: int = 0, own=()) -> tuple[np.ndarray, list, str]:
    """Runs on this laptop with no internet. Word times are estimated from the length of each word."""
    if not offline_ready(language):
        raise Problem("The offline voice is not installed. Add it under Setup.")
    tts = _offline_tts(language)
    chunks, times, at = [], [], 0.0
    for sentence in split_sentences(text):
        words = split_words(sentence)
        said = spoken_words(sentence, language)
        line = offline_text(" ".join(said)).strip()
        if not line:
            raise Problem("The offline voice cannot read this sentence.")
        a = tts.generate(line, sid=0, speed=1.0)
        x = _trim(np.asarray(a.samples, dtype=np.float32), a.sample_rate)
        if len(x) < a.sample_rate * 0.1:
            raise Problem("The offline voice made no sound for one sentence.")
        length = len(x) / a.sample_rate
        weight = [len(re.sub(r"[\u09cd\u200c]", "", w)) + (2.5 if ends_phrase(w) else 0.6) for w in said]
        total, t = sum(weight), at
        for w in weight:
            d = length * w / total
            times.append((round(t, 3), round(t + d, 3)))
            t += d
        n = int(round(length * RATE))
        up = np.interp(np.arange(n) * (a.sample_rate / RATE), np.arange(len(x)), x)
        chunks += [up, np.zeros(int(0.18 * RATE))]
        at += n / RATE + int(0.18 * RATE) / RATE
    pcm = np.clip(np.concatenate(chunks) * 32767, -32767, 32767).astype("<i2")
    return pcm, times, "estimated"


AT_ONCE = {"edge": 3, "offline": 1}  # sentences spoken next to each other
ENGINES = {"edge": edge, "offline": offline}  # plug-ins: (text, voice, language, format, number of the scene, own words) -> sound, word times, quality


# ---------------------------------------------------------------- the voice step

def order(language: str, wanted: str) -> list[str]:
    """The chosen voice first, then a few others of the language, the same gender first, and backup voices last."""
    same = [v for v, d in VOICES.items() if d["language"] == language]
    if not same:
        raise Problem("There is no voice for this language yet.")
    first = wanted if wanted in same else same[0]
    kind = VOICES[first]["label"].split(",")[0]
    natural = [v for v in same if v != first and VOICES[v]["engine"] == "edge"]
    natural.sort(key=lambda v: VOICES[v]["label"].split(",")[0] != kind)
    backup = [v for v in same if v != first and VOICES[v]["engine"] != "edge"]
    return [first, *natural[:SPARE], *backup]


def own_words(language: str) -> list:
    """How the user wants names and rare words of this language to sound."""
    return own_list(config.settings()["aloud"].get(language, ""))


def sample(voice: str, text: str = "") -> Path:
    """A short spoken line, so a voice can be heard before it is chosen."""
    info = VOICES[voice]
    line = " ".join((split_sentences(text) or [""])[0].split())[:160]
    if not any(c.isalnum() for c in line):
        line = languages.get(info["language"]).hello
    own = own_words(info["language"])
    out = DATA / "cache" / "samples" / f"{digest('sample-2', voice, line, own)}.mp3"
    if not out.exists():
        pcm, _, _ = ENGINES[info["engine"]](line, voice, info["language"], "short", 0, own)
        if not len(pcm):
            raise Problem("This voice made no sound. Try another one.")
        mp3 = run_ffmpeg(["-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "pipe:0", "-af", CLEAR, "-f", "mp3", "-b:a", "128k", "pipe:1"],
                         stdin=pcm.tobytes(), timeout=60).stdout
        write_atomic(out, mp3)
    return out


def speak_scenes(folder: Path, scenes: list[dict], language: str, fmt: str, wanted: str, check, tick) -> dict:
    """Speak every scene with one voice. If that voice fails, start again with the next one.
    A voice that says nothing at all is left quickly, and asked again after the others. One that has already spoken gets more tries."""
    (folder / "voice").mkdir(exist_ok=True)
    tried, own, quiet, spoken = {}, own_words(language), set(), set()

    def speak(voice: str, over: threading.Event, n: int, say: str) -> tuple[np.ndarray, dict]:
        key = digest("voice-6", voice, fmt, language, nfc(say), n % len(PACE), [w for w in own if w[0].casefold() in nfc(say).casefold()])
        wav, meta = folder / "voice" / f"{key}.npy", folder / "voice" / f"{key}.json"
        m = read_json(meta)
        if not (m and wav.exists()):
            for go in range(PATIENCE):
                try:
                    pcm, times, timing = ENGINES[VOICES[voice]["engine"]](say, voice, language, fmt, n, own)
                    break
                except Quiet:
                    if go == PATIENCE - 1 or over.is_set() or voice not in spoken:
                        raise
                    breaker.worked(f"Edge voice {voice}")  # asked again on purpose, so it must not rest
                    rest(2.0 * (go + 1))
            sound = io.BytesIO()
            np.save(sound, pcm)
            write_atomic(wav, sound.getvalue())
            m = {"times": times, "timing": timing}
            write_json(meta, m)
        spoken.add(voice)
        return np.load(wav), m

    def turns():
        voices = order(language, wanted)
        natural = [v for v in voices if VOICES[v]["engine"] == "edge"]
        if voices[0] == wanted and wanted not in natural:  # somebody chose the offline voice
            yield wanted
        yield from natural
        for _ in range(3):
            for v in sorted((v for v in natural if v in quiet), key=lambda v: v not in spoken):
                breaker.worked(f"Edge voice {v}")
                yield v
        yield from (v for v in voices if v not in natural and v not in tried)

    for voice in turns():
        info, over = VOICES[voice], threading.Event()
        try:
            tick(0, len(scenes), info["name"])
            parts = side_by_side([partial(speak, voice, over, n, s["say"]) for n, s in enumerate(scenes)], AT_ONCE[info["engine"]], check,
                                 lambda n, name=info["name"]: tick(n, len(scenes), name), patient=False)
            tried.pop(voice, None)
            return _join(folder, scenes, parts, voice, language, fmt, list(tried.values()))
        except Problem as e:
            log.warning("voice %s gave up: %s", voice, e)
            tried[voice] = {"voice": info["name"], "why": str(e)}
            (quiet.add if isinstance(e, Quiet) else quiet.discard)(voice)
        finally:
            over.set()
    raise Problem("No voice worked. " + " ".join(t["why"] for t in tried.values()))


def _join(folder: Path, scenes, parts, voice: str, language: str, fmt: str, tried) -> dict:
    """Trim the silence around each scene, put the scenes one after another, save voice.wav and voice.json."""
    tmp = folder / "voice.part.wav"
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        out, at = _put_together(w, scenes, parts, language, fmt)
    replace_retry(tmp, folder / "voice.wav")
    info = VOICES[voice]
    result = {"voice": voice, "language": language, "name": info["name"], "label": info["label"], "engine": info["engine"],
              "timing": "exact" if all(m["timing"] == "exact" for _, m in parts) else "estimated",
              "duration": round(at / RATE, 3), "scenes": out, "tried": tried}
    write_json(folder / "voice.json", result)
    return result


def _put_together(w, scenes: list[dict], parts, language: str, fmt: str) -> tuple[list[dict], int]:
    """Writes each scene as soon as it is ready, so two hours of sound never sit in memory twice."""
    out, at = [], int(0.10 * RATE)
    w.writeframes(np.zeros(at, dtype="<i2").tobytes())
    for n, (scene, (pcm, m)) in enumerate(zip(scenes, parts)):
        gap = int(GAP[fmt] * BREATH[n % len(BREATH)] * RATE)
        words = split_words(scene["say"], language)
        first, last = m["times"][0][0], m["times"][-1][1]
        a = max(0, int((first - 0.06) * RATE))
        b = min(len(pcm), int((last + 0.16) * RATE))
        piece = pcm[a:b].copy()
        fade = min(len(piece) // 2, int(0.008 * RATE))  # no clicks at the joins
        ramp = np.linspace(0, 1, fade)
        piece[:fade] = (piece[:fade] * ramp).astype("<i2")
        piece[-fade:] = (piece[-fade:] * ramp[::-1]).astype("<i2")
        shift = (at - a) / RATE
        timed = [{"t": w, "s": round(s + shift, 3), "e": round(e + shift, 3)} for w, (s, e) in zip(words, m["times"])]
        out.append({"start": round(at / RATE, 3), "end": round((at + len(piece)) / RATE, 3), "words": timed})
        w.writeframes(piece.tobytes() + np.zeros(gap, dtype="<i2").tobytes())
        at += len(piece) + gap
    end = int(0.35 * RATE)
    w.writeframes(np.zeros(end, dtype="<i2").tobytes())
    return out, at + end


# ---------------------------------------------------------------- installing the offline voice

install_state: dict = {"status": "idle", "done": 0, "total": 0, "error": None}
_install_lock = threading.Lock()


def install_offline(language: str = "bn") -> bool:
    """Start the download in the background. Returns False if it is already running."""
    with _install_lock:
        if install_state["status"] == "running":
            return False
        install_state.update(status="running", done=0, total=OFFLINE[language]["bytes"], error=None)
    threading.Thread(target=_install, args=(OFFLINE[language],), name="voice-install", daemon=True).start()
    return True


def _install(spec: dict) -> None:
    from .services import call
    MODELS.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="voice-", dir=MODELS))
    try:
        archive = tmp / "voice.tar.bz2"
        with call("GET", spec["url"], stream=True, timeout=(10, 60)) as r:
            r.raise_for_status()
            install_state["total"] = int(r.headers.get("content-length") or spec["bytes"])
            with open(archive, "wb") as f:
                for chunk in r.iter_content(1 << 18):
                    f.write(chunk)
                    install_state["done"] += len(chunk)
        if archive.stat().st_size != install_state["total"]:
            raise Problem("The download stopped early. Try again.")
        with tarfile.open(archive, "r:bz2") as t:
            t.extractall(tmp / "x", filter="data")  # refuses paths that leave the folder
        src = tmp / "x" / spec["folder"]
        if not all((src / f).exists() for f in spec["files"]):
            raise Problem("The downloaded voice is missing a file. Try again.")
        dst = MODELS / spec["folder"]
        shutil.rmtree(dst, ignore_errors=True)
        src.replace(dst)
        install_state.update(status="done")
    except Problem as e:
        install_state.update(status="failed", error=str(e))
    except Exception as e:
        log.exception("voice install failed")
        install_state.update(status="failed", error=f"The download did not finish ({type(e).__name__}). Try again.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
