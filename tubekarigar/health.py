"""The self-check: is everything this app needs in place? Runs at start-up and on request."""
from __future__ import annotations

import shutil
import sys

from . import fonts, voice
from .languages import LANGUAGES
from .util import ASSETS, DATA, Problem, folder_size, log, run_ffmpeg, write_atomic

FONTS = ("HindSiliguri-Regular.ttf", "HindSiliguri-Medium.ttf", "HindSiliguri-SemiBold.ttf", "HindSiliguri-Bold.ttf", "AnekBangla.ttf")
LOW, NONE = 5, 1.5  # gigabytes


def disk() -> dict:
    DATA.mkdir(parents=True, exist_ok=True)
    return {"free": shutil.disk_usage(DATA).free, "used": folder_size(DATA)}


def run() -> list[dict]:
    """Each line: what was checked, ok | warn | bad, and plain words about what to do."""
    out = []

    def add(name: str, state: str, text: str) -> None:
        out.append({"name": name, "state": state, "text": text})

    if sys.version_info >= (3, 12):
        add("Python", "ok", f"Version {sys.version_info.major}.{sys.version_info.minor}")
    else:
        add("Python", "bad", "Python 3.12 or newer is needed. Install TubeKarigar again.")
    try:
        filters = run_ffmpeg(["-filters"], timeout=30).stdout.decode("utf-8", "replace")
        missing = [f for f in ("ass", "perspective", "loudnorm", "alphamerge") if f" {f} " not in filters]
        if missing:
            add("Video maker", "bad", f"FFmpeg is missing {', '.join(missing)}. Install TubeKarigar again.")
        else:
            add("Video maker", "ok", "FFmpeg is ready")
    except (Problem, OSError) as e:
        log.error("ffmpeg check failed: %s", e)
        add("Video maker", "bad", "FFmpeg does not start. Your antivirus may have blocked it. Allow it, then check again.")
    lost = [f for f in FONTS if not (ASSETS / "fonts" / f).exists()]
    absent = sorted(v.name for v in LANGUAGES.values() if not fonts.load(v.font))
    if lost:
        add("Fonts", "bad", f"Missing: {', '.join(lost)}. Install TubeKarigar again.")
    elif absent:
        add("Fonts", "warn", f"This Windows has no font for {', '.join(absent)}. Every other language is ready.")
    else:
        add("Fonts", "ok", f"Ready for all {len(LANGUAGES)} languages")
    try:
        write_atomic(DATA / "write-test", b"ok")
        (DATA / "write-test").unlink()
        free = disk()["free"] / 1e9
        if free < NONE:
            add("Disk space", "bad", f"Only {free:.1f} GB left. Free up some space before making a video.")
        elif free < LOW:
            add("Disk space", "warn", f"{free:.1f} GB left. That is enough for now, but getting low.")
        else:
            add("Disk space", "ok", f"{free:.0f} GB free")
    except OSError:
        add("Disk space", "bad", "This folder cannot be written to. Move the app to a normal folder, such as Documents.")
    if voice.offline_ready("bn"):
        add("Offline voice", "ok", "Installed. Bangla videos can be made without internet")
    else:
        add("Offline voice", "warn", "Not installed. Without it, making a video needs the internet")
    return out
