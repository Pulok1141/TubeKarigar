"""Listens to the voices with free speech recognition (Whisper) and compares what it hears with the text. Runs on GitHub, by hand.

    python tools/listen.py <model folder> <part> <parts>

Each language says a sentence or two about tea from its own Wikipedia, twice: as the service sends it, and as TubeKarigar plays it
(calmer pauses, clearer tone). The second must not be harder to understand than the first. Whisper knows some languages badly, so the
number alone does not judge a voice; the difference between the two does. Then a few lines with numbers, signs and years are read out."""
from __future__ import annotations

import asyncio
import re
import sys
import unicodedata
from pathlib import Path

import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tubekarigar import config, languages, voice  # noqa: E402
from tubekarigar.text import split_sentences  # noqa: E402
from tubekarigar.util import run_ffmpeg  # noqa: E402

SIGNS = {
    "en": "It was −15 °C in 1971, and 45% of the ships were gone. A ticket cost $3.50 for 120 km.",
    "bn": "১৯৭১ সালে তাপমাত্রা ছিল ১৫°C। দাম ছিল ৳২৫০, আর ৪৫% মানুষ ১২০ কিমি পথ হেঁটেছিল।",
    "hi": "1947 में तापमान 15°C था। 45% लोग 120 किमी चले और टिकट ₹250 का था।",
    "ar": "في عام 1971 كانت الحرارة 15°C، وسار 45% من الناس 120 كم.", "es": "En 1971 hacía −15 °C y el 45% caminó 120 km por $30.",
    "fr": "En 1971, il faisait −15 °C et 45 % des gens ont marché 120 km pour 30 €.", "de": "1971 waren es −15 °C, und 45 % gingen 120 km für 30 €.",
    "pt": "Em 1971 fazia −15 °C e 45% andaram 120 km por $30.", "ru": "В 1971 году было −15 °C, и 45% прошли 120 км за $30.", "id": "Tahun 1971 suhunya 15°C, dan 45% orang berjalan 120 km.",
    "ja": "1971年の気温は−15°Cで、45%の人が120km歩きました。", "zh": "1971年气温是−15°C，45%的人走了120km。", "tr": "1971'de hava −15 °C idi ve insanların %45'i 120 km yürüdü.",
    "ur": "1971 میں درجہ حرارت 15°C تھا اور 45% لوگ 120 کلومیٹر چلے۔", "ko": "1971년 기온은 −15°C였고, 45%가 120km를 걸었습니다.", "vi": "Năm 1971 trời −15 °C và 45% người đi 120 km."}


def plain(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).casefold()
    return "".join(c for c in s if unicodedata.category(c)[0] in "LMN")


def distance(a: str, b: str) -> float:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return row[-1] / max(1, len(a))


def tea(names: dict, code: str) -> str:
    wiki = {"nb": "no", "fil": "tl"}.get(code, code)
    title = names.get(f"{wiki}wiki", {}).get("title")
    if not title:
        return ""
    r = requests.get(f"https://{wiki}.wikipedia.org/w/api.php", timeout=30, headers={"User-Agent": "TubeKarigar-listen/1.0"},
                     params={"action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1, "redirects": 1, "titles": title, "format": "json", "formatversion": 2})
    text = r.json()["query"]["pages"][0].get("extract", "")
    for _ in range(3):
        text = re.sub(r"\s*[(（\[][^()（）\[\]]*[)）\]]", "", text)
    out = ""
    for s in split_sentences(" ".join(text.split())):
        if len(out) + len(s) > 260 and out:
            break
        out = f"{out} {s}".strip()
    return out if len(out) < 420 else ""


def main(model: Path, part: int, parts: int) -> int:
    import sherpa_onnx
    name = lambda what: str(next(iter(sorted(model.glob(f"*{what}.int8.onnx")) or sorted(model.glob(f"*{what}.onnx")))))  # noqa: E731

    def heard(pcm: np.ndarray, code: str) -> str:
        said = []
        ears = sherpa_onnx.OfflineRecognizer.from_whisper(name("encoder"), name("decoder"), str(next(model.glob("*tokens.txt"))), language={"fil": "tl", "nb": "no"}.get(code, code), num_threads=4)
        x = pcm.astype(np.float32) / 32768
        for a in range(0, len(x), 28 * voice.RATE):
            s = ears.create_stream()
            s.accept_waveform(voice.RATE, x[a:a + 28 * voice.RATE])
            ears.decode_stream(s)
            said.append(s.result.text.strip())
        return " ".join(said)

    def polish(pcm: np.ndarray) -> np.ndarray:
        return np.frombuffer(run_ffmpeg(["-f", "s16le", "-ar", str(voice.RATE), "-ac", "1", "-i", "pipe:0", "-af", voice.CLEAR, "-f", "s16le", "-ar", str(voice.RATE), "pipe:1"], stdin=pcm.tobytes(), timeout=60).stdout, dtype=np.int16)

    names = requests.get("https://www.wikidata.org/w/api.php", timeout=60, headers={"User-Agent": "TubeKarigar-listen/1.0"},
                         params={"action": "wbgetentities", "ids": "Q6097", "props": "sitelinks", "format": "json"}).json()["entities"]["Q6097"]["sitelinks"]
    worse, sums = [], [0.0, 0.0, 0]
    for code in sorted(languages.LANGUAGES)[part::parts]:
        v = voice.order(code, "")[0]
        try:
            text = tea(names, code) or languages.get(code).hello
            pcm, _, _ = voice.edge(text, v, code, "long")
            raw = voice._to_pcm(asyncio.run(voice._edge_one(text, v, "+0%"))[0])
            a, b = (distance(plain(text), plain(heard(x, code))) for x in (raw, polish(pcm)))
        except Exception as e:  # one language that fails must not hide the others
            print(f"{code:4} {type(e).__name__}: {str(e)[:120]}", flush=True)
            continue
        sums = [sums[0] + a, sums[1] + b, sums[2] + 1]
        print(f"{code:4} {v:34} as sent {a:5.1%}   as played {b:5.1%}   {len(pcm) / voice.RATE:4.1f} s of {len(raw) / voice.RATE:4.1f} s {'  <-- worse' if b > a + 0.06 else ''}", flush=True)
        if b > a + 0.06:
            worse.append(code)
        if code in SIGNS:
            pcm, _, _ = voice.edge(SIGNS[code], v, code, "long")
            print(f"       text:  {SIGNS[code]}\n       heard: {heard(polish(pcm), code)}", flush=True)
    print(f"\n{sums[2]} languages. Letters misheard on average: as sent {sums[0] / max(1, sums[2]):.1%}, as played {sums[1] / max(1, sums[2]):.1%}. Worse: {worse or 'none'}")
    return 0


if __name__ == "__main__":
    config.settings()
    raise SystemExit(main(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])))
