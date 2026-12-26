"""The picture people see before they press play: a photo of the video with a few big words, in any language."""
from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np

from .captions import Look, ass_text
from .jobs import Job
from .text import split_words, tidy
from .util import DATA, Problem, digest, read_json, replace_retry, run_ffmpeg, write_atomic, write_json

SIZE = {"long": (1280, 720), "short": (1080, 1920)}
STYLES = {"bold": "Big words", "band": "Words on red", "clean": "Picture only"}
LINES = {"long": 4, "short": 6}
WHITE, YELLOW, INK, RED = "&H00FFFFFF", "&H002CC4FF", "&H000B0708", "&H00301BD8"  # ASS colours are BGR


def wrap(words: list[str], look: Look, em: float, room: float) -> list[list[str]]:
    lines: list[list[str]] = [[]]
    for w in words:
        if lines[-1] and look.wide([*lines[-1], w], em) > room:
            lines.append([])
        lines[-1].append(w)
    return lines


def fit(words: list[str], look: Look, fmt: str) -> tuple[list[list[str]], float]:
    """The biggest letters with which every word still fits."""
    w, h = SIZE[fmt]
    room, tall = w * 0.86, h * (0.74 if fmt == "long" else 0.5)
    for em in range(200, 40, -4):
        lines = wrap(words, look, em, room)
        if len(lines) <= LINES[fmt] and len(lines) * em * 1.24 <= tall and max(look.wide(x, em) for x in lines) <= room:
            while len(lines) > 1 and len(lines[-1]) == 1 and len(lines[-2]) > 2 and look.wide([lines[-2][-1], *lines[-1]], em) <= room:
                lines[-1].insert(0, lines[-2].pop())  # no lonely last word
            return lines, em
    em = 44.0
    lines = wrap(words, look, em, room)
    return lines[:LINES[fmt] + 2], em * min(1.0, room / max(look.wide(x, em) for x in lines))


def _words(text: str, language: str, fmt: str, style: str) -> tuple[str, Look]:
    look = Look(language, text)
    lines, em = fit(split_words(ass_text(text), language), look, fmt)
    w, h = SIZE[fmt]
    size, step = em * look.font.tall, em * 1.24
    way = -1 if look.rtl else 1
    bottom = h - (54 if fmt == "long" else 330)  # a Short's title and buttons cover the lowest part
    out = []
    for i, line in enumerate(lines):
        y = bottom - step * (len(lines) - 1 - i) - step / 2
        last = len(lines) > 1 and i == len(lines) - 1
        colour = YELLOW if style == "bold" and last else WHITE
        x = w / 2 if fmt == "short" else w * 0.93 if look.rtl else w * 0.07
        place = 5 if fmt == "short" else 6 if look.rtl else 4
        said = f"{{\\an{place}\\pos({x:.0f},{y:.0f})\\c{colour}&}}{look.joiner.join(line).strip()}"
        if style == "band":  # every box lies under every word, so no line covers the one above it
            out.append(f"Dialogue: 0,0:00:00.00,0:00:10.00,B,,0,0,0,,{{\\1a&HFF&}}{said}")
        out.append(f"Dialogue: 1,0:00:00.00,0:00:10.00,T,,0,0,0,,{said}")
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: T,{look.font.family},{size:.0f},{WHITE},{WHITE},{INK},&H64000000,-1,0,0,0,100,100,0,0,1,{0 if style == 'band' else max(5, em * 0.075):.1f},{0 if style == 'band' else 3},4,0,0,0,{way}
Style: B,{look.font.family},{size:.0f},{WHITE},{WHITE},{RED},{RED},-1,0,0,0,100,100,0,0,3,{max(6, em * 0.06):.1f},0,4,0,0,0,{way}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(out) + "\n", look


def shadow(fmt: str) -> bytes:
    """A soft dark veil that grows towards the words, as one RGBA picture."""
    w, h = SIZE[fmt]
    down = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    veil = np.clip((down - 0.12) / 0.88, 0, 1) ** 1.15 * 0.86
    grain = np.random.default_rng(5).uniform(-0.6, 0.6, (h, w)).astype(np.float32)  # hides steps in the dark
    out = np.zeros((h, w, 4), dtype=np.uint8)
    out[..., 3] = np.clip(veil * 255 + grain, 0, 255)
    return out.tobytes()


def make(job: Job, text: str | None = None, shot: int | None = None, style: str = "bold") -> Path:
    """Draw thumbnail.jpg. Without choices: the title over the first real picture."""
    folder, fmt = job.dir, job.state["format"]
    shots = (read_json(folder / "pictures.json") or {}).get("shots") or []
    text = " ".join(tidy(job.state["title"] if text is None else str(text)).split())[:120]
    if style not in STYLES:
        raise Problem("Choose a style for the thumbnail.")
    if shot is None:
        shot = next((i for i, s in enumerate(shots) if s["picture"]["licence"] != "Own work"), 0)
    if not isinstance(shot, int) or isinstance(shot, bool) or not 0 <= shot < len(shots):
        raise Problem("Choose a picture of this video.")
    picture = folder / shots[shot]["file"]
    if not picture.exists():
        raise Problem("The picture for the thumbnail is missing. Choose another one.")
    w, h = SIZE[fmt]
    graph = (f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1,eq=contrast=1.07:saturation=1.22,format=rgba[p];"
             f"[p][1:v]overlay=format=rgb")
    if not text:
        style = "clean"
    work = DATA / "cache" / "thumbs" / digest(job.id, text, shot, style)
    work.mkdir(parents=True, exist_ok=True)
    try:
        if style == "clean":
            graph = f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1,eq=contrast=1.05:saturation=1.12"
        else:
            ass, look = _words(text, job.state["language"], fmt, style)
            write_atomic(work / "t.ass", ass)
            (work / "fonts").mkdir(exist_ok=True)
            shutil.copyfile(look.font.path, work / "fonts" / look.font.path.name)
            graph += ",ass=t.ass:fontsdir=fonts:shaping=complex"
        shade = [] if style == "clean" else ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}", "-i", "pipe:0"]
        run_ffmpeg(["-i", picture, *shade, "-filter_complex", graph + ",scale=out_range=pc:out_color_matrix=bt601,format=yuvj420p[v]", "-map", "[v]", "-frames:v", "1", "-q:v", "2",
                    "-update", "1", "t.jpg"], cwd=work, timeout=60, stdin=shadow(fmt) if shade else None)
        replace_retry(work / "t.jpg", folder / "thumbnail.jpg")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    write_json(folder / "thumbnail.json", {"text": text, "shot": shot, "style": style, "film": job.state.get("finished")})
    return folder / "thumbnail.jpg"


def ready(job: Job) -> Path:
    """The thumbnail as it is now, made first if there is none for this film."""
    have = read_json(job.dir / "thumbnail.json") or {}
    if (job.dir / "thumbnail.jpg").exists() and have.get("film") == job.state.get("finished"):
        return job.dir / "thumbnail.jpg"
    if have:  # the pictures changed after your choice: keep the words
        return make(job, have.get("text"), None, have.get("style") or "bold")
    return make(job)
