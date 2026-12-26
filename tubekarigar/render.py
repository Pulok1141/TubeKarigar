"""Renders each shot to its own file, then joins them without encoding again."""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from functools import partial
from pathlib import Path

import numpy as np

from . import cartoon
from .captions import FPS, SHAPE, Look, ass_for_shot, events, srt
from .util import DATA, Problem, digest, ffmpeg_exe, log, read_json, replace_retry, run_ffmpeg, side_by_side, write_atomic, write_json
from .voice import CLEAR

VERSION = "render-10"
COLOUR = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv"]
AT_ONCE = 2 if (os.cpu_count() or 1) >= 4 else 1  # more than two was not faster when measured
LOUDNESS, PEAK = -14.0, -1.5  # half a decibel of room, so the AAC file still stays under -1
CARD = {"short": {"side": 40, "top": 322, "max_h": 1010}, "long": {"side": 90, "top": 190, "max_h": 640}}


def even(x: float) -> int:
    return max(2, int(round(x / 2)) * 2)


# ---------------------------------------------------------------- choosing the encoder

SOFTWARE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-profile:v", "high", "-g", "60"]
HARDWARE = {
    "h264_qsv": ["-c:v", "h264_qsv", "-global_quality", "21", "-preset", "medium", "-profile:v", "high", "-g", "60", "-bf", "2"],
    "h264_nvenc": ["-c:v", "h264_nvenc", "-rc", "vbr", "-cq", "21", "-preset", "p4", "-profile:v", "high", "-g", "60"],
    "h264_amf": ["-c:v", "h264_amf", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22", "-profile:v", "high", "-g", "60"],
}


_encoder_lock, _card_lock = threading.Lock(), threading.Lock()


def pick_encoder() -> tuple[str, list[str]]:
    with _encoder_lock:
        return _pick_encoder()


def _pick_encoder() -> tuple[str, list[str]]:
    """Use the laptop's hardware encoder only if it works here and really is faster. Measured once, then remembered."""
    path = DATA / "cache" / "encoder.json"
    tag = Path(ffmpeg_exe()).name
    known = read_json(path)
    if known and known.get("ffmpeg") == tag and known.get("name") in {"libx264", *HARDWARE}:
        name = known["name"]
        return name, HARDWARE.get(name, SOFTWARE)

    def seconds(args: list[str]) -> float | None:
        work = path.parent / "encoder-test.mp4"
        work.parent.mkdir(parents=True, exist_ok=True)
        t = time.monotonic()
        try:
            run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=4,noise=alls=12:allf=t,format=yuv420p",
                        *args, "-pix_fmt", "yuv420p" if "libx264" in args else "nv12", work], timeout=60, quiet=True)
            return time.monotonic() - t if work.stat().st_size > 10_000 else None
        except Problem:
            return None
        finally:
            work.unlink(missing_ok=True)

    base = seconds(SOFTWARE) or 999.0
    times = {"libx264": round(base, 2)}
    best, best_time = "libx264", base * 0.9  # hardware must win clearly: software looks a little better
    for name, args in HARDWARE.items():
        t = seconds(args)
        if t is not None:
            times[name] = round(t, 2)
            if t < best_time:
                best, best_time = name, t
    write_json(path, {"ffmpeg": tag, "name": best, "seconds": times})
    log.info("video encoder: %s %s", best, times)
    return best, HARDWARE.get(best, SOFTWARE)


def forget_encoder() -> None:
    (DATA / "cache" / "encoder.json").unlink(missing_ok=True)


# ---------------------------------------------------------------- the look of one shot

def layout(size: tuple[int, int], fmt: str) -> dict:
    """Fill the frame when the picture is sharp enough for it. Otherwise show it on a card."""
    w, h = SHAPE[fmt]
    sw, sh = size
    crop = min(sw / w, sh / h)  # how many picture pixels stand behind one screen pixel
    if crop * crop >= 0.5:
        return {"kind": "full", "w": w, "h": h}
    c = CARD[fmt]
    if fmt == "short":
        cw = w - 2 * c["side"]
        ch = min(c["max_h"], max(cw * sh / sw, 1.6 * sh))
        ch = max(ch, cw * 0.62)
    else:
        ch = c["max_h"]
        cw = min(w - 2 * c["side"], max(ch * sw / sh, ch * 1.1))
    cw, ch = even(cw), even(ch)
    return {"kind": "card", "w": cw, "h": ch, "x": (w - cw) // 2, "y": c["top"] + (c["max_h"] - ch) // 2}


def motion(n: int, size: tuple[int, int], box: tuple[int, int], frames: int) -> dict:
    """A slow, even move that differs from the shot before it. Values are parts of the picture's own size."""
    sw, sh = size
    bw, bh = box
    scale = max(bw / sw, bh / sh)
    spare_x, spare_y = sw * scale / bw - 1, sh * scale / bh - 1  # picture outside the window, in window widths
    seconds = frames / FPS
    if spare_x > 0.12:  # a wide picture in a tall window: travel sideways to show more of it
        d = min(spare_x, 0.036 * seconds + 0.03)
        a, b = -d / 2, d / 2
        return {"z": (1.0, 1.0), "x": (a, b) if n % 2 == 0 else (b, a), "y": (0, 0)}
    if spare_y > 0.12 and n % 3 == 2:
        d = min(spare_y, 0.022 * seconds + 0.02)
        return {"z": (1.0, 1.0), "x": (0, 0), "y": (d / 2, -d / 2)}
    zoom = 1 + min(0.10, 0.025 * seconds + 0.025)
    return {"z": (1.0, zoom) if n % 2 == 0 else (zoom, 1.0), "x": (0, 0), "y": (0, 0)}


# Everything before this runs once and the ready frame is repeated. Decoding and resizing a photo for every frame is slow.
HOLD = f"loop=loop=-1:size=1:start=0,setpts=N/{FPS}/TB"


def moving(size: tuple[int, int], box: tuple[int, int], move: dict, frames: int) -> str:
    """The FFmpeg filters for that move. “perspective” works in fractions of a pixel, so nothing jitters."""
    bw, bh = box
    grow_x = even(bw * (1 + abs(move["x"][1] - move["x"][0])))
    grow_y = even(bh * (1 + abs(move["y"][1] - move["y"][0])))
    p = f"min(on/{max(1, frames - 1)}\\,1)"

    def ramp(a: float, b: float) -> str:
        return f"({a:.5f}+({b - a:.5f})*{p})"

    z = ramp(*move["z"])
    cx, cy = f"({grow_x / 2:.2f}+{bw}*{ramp(*move['x'])})", f"({grow_y / 2:.2f}+{bh}*{ramp(*move['y'])})"
    left, right = f"{cx}-{bw / 2:.2f}/{z}", f"{cx}+{bw / 2:.2f}/{z}"
    top, bottom = f"{cy}-{bh / 2:.2f}/{z}", f"{cy}+{bh / 2:.2f}/{z}"
    out = (f"scale={grow_x}:{grow_y}:force_original_aspect_ratio=increase:flags=lanczos:out_color_matrix=bt709:out_range=tv,"
           f"crop={grow_x}:{grow_y},setsar=1,format=yuv444p,{HOLD},"
           f"perspective=x0={left}:y0={top}:x1={right}:y1={top}:x2={left}:y2={bottom}:x3={right}:y3={bottom}"
           f":interpolation=cubic:sense=source:eval=frame")
    if (grow_x, grow_y) != (bw, bh):
        out += f",scale={bw}:{bh}:flags=bicubic"
    return out + ",setsar=1"


def running(box: tuple[int, int], shot: dict) -> str:
    """The FFmpeg filters for a moving clip: it fills the box, and is slowed a little when it is shorter than the shot."""
    bw, bh = box
    return (f"setpts=(PTS-STARTPTS)*{shot['slow']},fps={FPS},scale={bw}:{bh}:force_original_aspect_ratio=increase:flags=bicubic:out_color_matrix=bt709:out_range=tv,"
            f"crop={bw}:{bh},setsar=1,tpad=stop=-1:stop_mode=clone")


def _rounded(w: int, h: int, x: float, y: float, bw: float, bh: float, r: float, soft: float) -> np.ndarray:
    """How much of each pixel is inside a rounded box, from 0 to 1."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx = np.abs(xx + 0.5 - (x + bw / 2)) - (bw / 2 - r)
    dy = np.abs(yy + 0.5 - (y + bh / 2)) - (bh / 2 - r)
    d = np.hypot(np.maximum(dx, 0), np.maximum(dy, 0)) + np.minimum(np.maximum(dx, dy), 0) - r
    return np.clip(0.5 - d / soft, 0, 1)


def card_parts(work: Path, picture: Path, lay: dict, fmt: str) -> tuple[str, str]:
    """The still background (dark, blurred, with a shadow) and the rounded mask, made once per picture."""
    w, h = SHAPE[fmt]
    key = digest(VERSION, picture.name, lay, fmt)
    bg, mask = work / f"bg-{key}.ppm", work / f"mask-{lay['w']}x{lay['h']}.pgm"
    if not bg.exists():
        sw, sh = w // 24 * 2, h // 24 * 2
        raw = run_ffmpeg(["-i", picture, "-vf",
                          f"scale={sw}:{sh}:force_original_aspect_ratio=increase:flags=area,crop={sw}:{sh},gblur=sigma=7,"
                          f"scale={w}:{h}:flags=bicubic,eq=saturation=1.15", "-frames:v", "1", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "pipe:1"], timeout=60).stdout
        img = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3).astype(np.float32) * 0.42
        shade = _rounded(w, h, lay["x"], lay["y"] + 18, lay["w"], lay["h"], 40, 90)[..., None]
        img = img * (1 - 0.6 * shade)
        rng = np.random.default_rng(7)
        img += rng.uniform(-1.2, 1.2, (h, w, 1))  # a trace of grain, so the dark blur does not show bands
        write_atomic(bg, b"P6\n%d %d\n255\n" % (w, h) + np.clip(img, 0, 255).astype(np.uint8).tobytes())
    if not mask.exists():
        m = _rounded(lay["w"], lay["h"], 0, 0, lay["w"], lay["h"], 34, 1.0)
        write_atomic(mask, b"P5\n%d %d\n255\n" % (lay["w"], lay["h"]) + (m * 255).astype(np.uint8).tobytes())
    return bg.name, mask.name


def shot_command(n: int, shot: dict, ass: str, work: Path, folder: Path, fmt: str, encoder: list[str], out: str) -> list[str]:
    frames = shot["end"] - shot["start"]
    lay = layout(tuple(shot["size"]), fmt)
    box = (lay["w"], lay["h"])
    still = ["-framerate", str(FPS)]
    if clip := shot.get("clip"):
        pic, picture = running(box, shot), ["-ss", str(shot["from"]), "-i", f"../{clip}"]
    else:
        pic, picture = moving(tuple(shot["size"]), box, motion(n, tuple(shot["size"]), box, frames), frames), [*still, "-i", f"../{shot['file']}"]
    burn = f"ass={ass}:fontsdir=fonts:shaping=complex"
    if "cartoon" in shot:  # the frames come from cartoon.py, one after the other
        pic, picture = "scale=out_color_matrix=bt709:out_range=tv,setsar=1", ["-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{lay['w']}x{lay['h']}", "-r", str(FPS), "-i", "pipe:0"]
    if lay["kind"] == "full":
        inputs = picture
        graph = f"[0:v]{pic},format=yuv420p,{burn}[v]"
    else:
        with _card_lock:  # shots share these files
            bg, mask = card_parts(work, folder / shot["file"], lay, fmt)
        inputs = [*picture, *still, "-i", bg, *still, "-i", mask]
        graph = (f"[0:v]{pic},format=yuva444p[p];[2:v]format=gray,{HOLD}[m];[p][m]alphamerge[c];"
                 f"[1:v]scale=out_color_matrix=bt709:out_range=tv,format=yuv444p,{HOLD}[b];"
                 f"[b][c]overlay={lay['x']}:{lay['y']}:format=yuv444,format=yuv420p,{burn}[v]")
    pix = "yuv420p" if "libx264" in encoder else "nv12"
    return [*inputs, "-filter_complex", graph, "-map", "[v]", "-frames:v", str(frames), "-r", str(FPS), *encoder,
            "-pix_fmt", pix, *COLOUR, "-video_track_timescale", "15360", "-an", "-movflags", "+faststart", out]


# ---------------------------------------------------------------- sound

def sound(folder: Path, music: Path | None, patience: int = 300) -> None:
    """Voice, optional quiet music that ducks under it, and an exact final loudness."""
    inputs = ["-i", "voice.wav"]
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
        mix = ("[0:a]asplit=2[v][k];[1:a]aresample=48000,pan=mono|c0=0.5*c0+0.5*c1,loudnorm=I=-34:TP=-9:LRA=7,aresample=48000[m];"
               "[m][k]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[d];"
               "[v][d]amix=inputs=2:duration=first:normalize=0[x]")
    else:
        mix = "[0:a]anull[x]"
    stereo = "pan=stereo|c0=c0|c1=c0"  # before measuring: two equal channels are 3 dB louder than one
    target = f"loudnorm=I={LOUDNESS}:TP={PEAK}:LRA=11"
    # A gentle compressor and limiter first: speech has peaks that would stop it from reaching the target loudness.
    shape = f"{CLEAR},acompressor=threshold=0.1:ratio=3:attack=8:release=160:makeup=2,alimiter=limit=0.8:level=disabled"
    p = run_ffmpeg([*inputs, "-filter_complex", f"{mix};[x]{shape},{stereo},{target}:print_format=json[o]", "-map", "[o]",
                    "-f", "null", "-"], cwd=folder, loglevel="info", timeout=patience)
    text = p.stderr.decode("utf-8", "replace")
    m = json.loads(text[text.rindex("{"): text.rindex("}") + 1])
    if m["input_i"] in ("-inf", "inf"):
        raise Problem("The voice recording is silent.")
    second = (f"{target}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
              f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    run_ffmpeg([*inputs, "-filter_complex", f"{mix};[x]{shape},{stereo},{second},aresample=48000[o]",
                "-map", "[o]", "-c:a", "pcm_s16le", "work/sound.wav"], cwd=folder, timeout=patience)


# ---------------------------------------------------------------- the render step

def render(folder: Path, scenes: list[dict], voice: dict, shots: list[dict], fmt: str, music: Path | None, check, tick) -> dict:
    work, done = folder / "work", folder / "shots"
    (work / "fonts").mkdir(parents=True, exist_ok=True)
    done.mkdir(exist_ok=True)
    keys = [s.get("key", "") for s in scenes]
    look = Look.of(voice, keys)
    letters = work / "fonts" / look.font.path.name
    if not letters.exists():
        shutil.copyfile(look.font.path, letters)
    evs = events(voice, keys, fmt, look)
    enc_name, encoder = pick_encoder()

    def make_shot(n: int, shot: dict, text: str, key: str, encoder: list[str]) -> bool:
        if (done / f"{key}.mp4").exists():
            return False
        ass = f"shot-{n:03d}.ass"
        write_atomic(work / ass, text)
        cmd = shot_command(n, shot, ass, work, folder, fmt, encoder, f"../shots/{key}.part.mp4")
        for tries in (1, 2):  # the watchdog: a frozen shot is stopped and tried once more
            try:
                run_ffmpeg(cmd, cwd=work, timeout=60 + (shot["end"] - shot["start"]), feed=cartoon.frames(shot, fmt) if "cartoon" in shot else None)
                break
            except Problem:
                if tries == 2:
                    raise
                log.warning("shot %d failed once, trying again", n)
        replace_retry(done / f"{key}.part.mp4", done / f"{key}.mp4")
        return True

    attempt = 0
    while True:
        jobs, names = [], []
        for n, shot in enumerate(shots):
            text = ass_for_shot(evs, shot["start"] / FPS, shot["end"] / FPS, fmt, look)
            key = digest(VERSION, fmt, encoder, text, shot["hash"], shot["size"], shot["end"] - shot["start"], n % 6, *([shot["from"], shot["slow"]] if "clip" in shot else []))
            names.append(f"{key}.mp4")
            jobs.append(partial(make_shot, n, shot, text, key, encoder))
        try:
            tick(0, len(shots), "shot")
            made = sum(side_by_side(jobs, AT_ONCE, check, lambda n: tick(min(n, len(shots) - 1), len(shots), "shot")))
            break
        except Problem:
            if attempt or enc_name == "libx264":
                raise
            # Use software for this video only. If the picture was the problem and not the encoder, software fails too and says why.
            attempt, enc_name, encoder = 1, "libx264", SOFTWARE
            forget_encoder()  # the next video measures the encoders again
            log.warning("a shot failed with the hardware encoder, using libx264 for this video")
    check()
    tick(len(shots), len(shots), "sound")
    patience = 300 + shots[-1]["end"] // FPS  # a long video may take longer
    sound(folder, music, patience)
    write_atomic(work / "list.txt", "".join(f"file '../shots/{n}'\n" for n in names))
    tick(len(shots), len(shots), "join")
    run_ffmpeg(["-f", "concat", "-safe", "0", "-i", "list.txt", "-i", "sound.wav", "-map", "0:v", "-map", "1:a",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{shots[-1]['end'] / FPS:.4f}",
                "-movflags", "+faststart", "../final.part.mp4"], cwd=work, timeout=patience)
    replace_retry(folder / "final.part.mp4", folder / "final.mp4")
    run_ffmpeg(["-i", "sound.wav", "-c:a", "libmp3lame", "-b:a", "192k", "-f", "mp3", "../audio.part.mp3"], cwd=work, timeout=patience)
    replace_retry(folder / "audio.part.mp3", folder / "audio.mp3")
    write_atomic(folder / "captions.srt", srt(voice))
    run_ffmpeg(["-ss", "0.9", "-i", "final.mp4", "-frames:v", "1", "-q:v", "3", "-update", "1", "poster.jpg"], cwd=folder, timeout=60)
    for old in done.glob("*.mp4"):
        if old.name not in names:
            old.unlink(missing_ok=True)
    return {"encoder": enc_name, "rendered": made, "reused": len(shots) - made}


# ---------------------------------------------------------------- the final check

def inspect(folder: Path, voice: dict, shots: list[dict], fmt: str, keys: list[str] | None = None) -> list[dict]:
    """Look at the finished file the way a careful viewer would. Each line is shown before approval."""
    from .util import probe
    path = folder / "final.mp4"
    info = probe(path)
    w, h = SHAPE[fmt]
    out = []

    def add(name: str, ok: bool, text: str) -> None:
        out.append({"name": name, "ok": bool(ok), "text": text})

    v, want = info["video"] or {}, shots[-1]["end"] / FPS
    add("Picture size", v.get("width") == w and v.get("height") == h and v.get("codec") == "h264",
        f"{v.get('width')}×{v.get('height')}, {v.get('fps') or 0:g} frames a second")
    p = run_ffmpeg(["-i", "final.mp4", "-map", "0:v", "-map", "0:a", "-vf", "blackdetect=d=0.2:pix_th=0.06:pic_th=0.98",
                    "-af", "silencedetect=n=-45dB:d=1.6,ebur128=peak=true", "-f", "null", "-"],
                   cwd=folder, loglevel="info", timeout=600 + int(want)).stderr.decode("utf-8", "replace")
    frames = [int(x) for x in re.findall(r"frame=\s*(\d+)", p)]
    got = frames[-1] if frames else 0
    add("Length", got == shots[-1]["end"] and abs((info["duration"] or 0) - want) < 0.1, f"{want:.1f} seconds, {got} frames")
    black = re.findall(r"black_start:([\d.]+)", p)
    add("No black frames", not black, "None found" if not black else f"Black at {', '.join(black[:4])} s")
    quiet = [x for x in re.findall(r"silence_start: ([\d.]+)", p) if float(x) < want - 1.7]
    add("No long silence", not quiet, "None found" if not quiet else f"Silent at {', '.join(quiet[:4])} s")
    summary = p[p.rindex("Summary:"):] if "Summary:" in p else ""
    loud, peak = re.search(r"I:\s+(-?[\d.]+) LUFS", summary), re.search(r"Peak:\s+(-?[\d.]+) dBFS", summary)
    lv, pv = float(loud[1]) if loud else -99, float(peak[1]) if peak else 0
    add("Loudness", abs(lv - LOUDNESS) <= 1.0 and pv <= -1.0, f"{lv:g} LUFS, peak {pv:g} dB")
    shown = sum(len(s["words"]) for s in voice["scenes"])
    look = Look.of(voice, keys or [])
    covered = sum(1 for e in events(voice, [""] * len(voice["scenes"]), fmt, look) if e["kind"] == "cap")
    add("Captions", shown == covered, f"{covered} of {shown} words are highlighted on time")
    add("Letters", not look.missing, f"Every letter can be drawn in {look.font.family}" if not look.missing
        else f"No font on this computer has: {' '.join(look.missing[:12])}")
    from .pictures import APART, CARTOON, MADE_WITH_AI, YOURS, allowed
    ids = [s["picture"]["id"] for s in shots if s["picture"]["licence"] != YOURS]  # your own files are shown as often as you wish
    close = any(x in ids[max(0, i - APART):i] for i, x in enumerate(ids))
    add("No repeated picture", not close, f"{len(set(ids))} different pictures in {len(ids)} shots" if ids else "All of them are your own")
    bad = [s for s in shots if not (s["picture"]["licence"] in ("Own work", MADE_WITH_AI, CARTOON, YOURS) or (allowed(s["picture"]["licence"]) and s["picture"]["page"]))]
    add("Licences", not bad, "Every picture has a free licence on record" + (", or is your own" if len(ids) < len(shots) else "") if not bad else f"{len(bad)} pictures have no licence record")
    write_json(folder / "checks.json", out)
    return out
