"""Your own photos and videos. They stay on this PC and are shown first, in the order you chose them."""
from __future__ import annotations

import hashlib
import re
import shutil
import threading
import time
from pathlib import Path

from . import config
from .captions import FPS
from .jobs import list_jobs
from .pictures import YOURS
from .util import DATA, Problem, digest, file_digest, probe, replace_retry, run_ffmpeg

MOST = 200                      # files for one video
PHOTO, FILM = 80_000_000, 6_000_000_000  # bytes
_ID = re.compile(r"[0-9a-f]{24}\.(jpg|film)")


def _folder() -> Path:
    return DATA / "own"


def _is_film(start: bytes) -> bool:
    """MP4, MOV, MKV, WebM or AVI by their first bytes. Never a playlist, which could name other files of this PC."""
    return start[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip") or start[:4] == b"\x1a\x45\xdf\xa3" or (start[:4] == b"RIFF" and start[8:12] == b"AVI ")


def keep(stream, name: str, film: bool) -> dict:
    """Save one file from the page. A photo arrives upright, as a plain JPEG without the place where it was taken."""
    folder, most = _folder(), FILM if film else PHOTO
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f"{threading.get_ident()}-{time.monotonic_ns()}.part"
    title = " ".join(re.sub(r"[\x00-\x1f]", " ", name).split())[-120:] or ("Video" if film else "Photo")
    known, size, start = hashlib.sha256(), 0, b""
    try:
        with open(part, "wb") as f:
            while data := stream.read(1 << 20):
                start = start or data[:16]
                size += len(data)
                if size > most:
                    raise Problem(f"“{title}” is too large. A {'video' if film else 'photo'} can have {most // 1_000_000:,} MB.")
                if size % (64 << 20) < len(data) and shutil.disk_usage(folder).free < 2_000_000_000:
                    raise Problem("There is too little disk space for this file.")
                known.update(data)
                f.write(data)
        if not (_is_film(start) if film else start[:3] == b"\xff\xd8\xff"):
            raise Problem(f"“{title}” is not a {'video' if film else 'photo'} that can be used here.")
        about = probe(part)
        if not about["video"] or (film and (about["duration"] or 0) < 1):
            raise Problem(f"“{title}” could not be opened." if not about["video"] else f"“{title}” is shorter than one second.")
        file = f"{known.hexdigest()[:24]}.{'film' if film else 'jpg'}"
        replace_retry(part, folder / file)
    finally:
        part.unlink(missing_ok=True)
    return {"file": file, "name": title, "film": film}


def chosen(sent) -> list[dict]:
    """What the page wants to use, checked."""
    out = [{"file": str(o.get("file")), "name": " ".join(str(o.get("name") or "").split())[:120] or "Your file"} for o in sent if isinstance(o, dict)][:MOST] if isinstance(sent, list) else []
    if any(not _ID.fullmatch(o["file"]) or not (_folder() / o["file"]).exists() for o in out):
        raise Problem("One of your own files is not here any more. Remove them and choose them again.")
    return out


def _piece(path: Path, start: float, length: float) -> Path:
    """The seconds for one shot, upright and quick to draw."""
    out = DATA / "cache" / "clips" / f"own-{digest(path.name, round(start, 2), round(length, 2))}.mp4"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f"{out.stem}.{threading.get_ident()}.tmp.mp4")
        try:
            run_ffmpeg(["-ss", f"{start:.2f}", "-t", f"{length:.2f}", "-i", path, "-map", "0:v:0", "-an", "-sn", "-vf",
                        f"scale='min(iw,1920)':'min(ih,1920)':force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,setsar=1,fps={FPS},format=yuv420p",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-g", "15", "-movflags", "+faststart", tmp], timeout=300)
            replace_retry(tmp, out)
        finally:
            tmp.unlink(missing_ok=True)
    return out


def place(files: list[dict], scenes: list[dict], shots: list[dict], cartoon: bool, check, tick) -> dict[int, tuple[Path, dict, str]]:
    """Your files for the first shots, in your order. They begin again where nothing else was asked for.
    A video plays on from shot to shot, and from the start again when it is over."""
    out, reached, whole = {}, {}, {}
    author = config.settings()["creator_name"]
    for n, shot in enumerate(shots if files else []):
        if n >= len(files) and (cartoon or scenes[shot["scene"]].get("search")):
            continue
        check()
        tick(n, len(shots), "")
        o = files[n % len(files)]
        path = _folder() / o["file"]
        if not path.exists():
            raise Problem(f"Your file “{o['name']}” is not here any more. Choose your files again and start a new video.")
        rec = {"id": f"own:{o['file']}", "source": "You", "title": o["name"], "author": author, "licence": YOURS, "licence_url": "", "page": ""}
        if o["file"].endswith(".film"):
            need = (shot["end"] - shot["start"]) / FPS
            if path not in whole:
                whole[path] = probe(path)["duration"] or 1.0
            start = reached.get(path, 0.0)
            start = start if start + need <= whole[path] else 0.0
            reached[path] = start + need
            path = _piece(path, start, min(need + 0.3, whole[path] - start))
            rec |= {"id": f"{rec['id']}@{start:.1f}", "clip": True, "from": 0, "slow": round(max(1.0, need / max(0.1, probe(path)["duration"] or 0.1)), 3)}
        out[n] = (path, rec, file_digest(path))
    return out


def clean() -> int:
    """Delete own files that no video uses. The ones chosen today may still be waiting for their video."""
    used, freed = {o["file"] for s in list_jobs() for o in (s.get("options") or {}).get("own") or []}, 0
    for p in _folder().glob("*") if _folder().exists() else ():
        if p.name not in used and time.time() - p.stat().st_mtime > 86400:
            size = p.stat().st_size
            p.unlink(missing_ok=True)
            freed += size
    return freed
