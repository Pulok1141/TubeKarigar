"""Small shared helpers: safe files, hashing, secrets, FFmpeg, keep-awake."""
from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, quote_plus

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
DATA = Path(os.environ.get("TUBEKARIGAR_DATA") or ROOT / "data")
MODELS = Path(os.environ.get("TUBEKARIGAR_MODELS") or ROOT / "models")

log = logging.getLogger("tubekarigar")


class Problem(Exception):
    """An error with a message that is safe and useful to show to the user."""


def side_by_side(work: list, at_once: int, check=lambda: None, done=lambda n: None, patient: bool = True) -> list:
    """Run independent pieces of work next to each other and return their results in order.
    “check” is asked several times a second, so Stop works quickly. The first failure cancels what has not started.
    patient=False: after a stop, do not wait for answers from the internet that nobody needs any more."""
    results: list = [None] * len(work)
    pool = ThreadPoolExecutor(max(1, at_once))
    try:
        waiting = {pool.submit(w): i for i, w in enumerate(work)}
        left, n = set(waiting), 0
        while left:
            check()
            ready, left = wait(left, timeout=0.25, return_when=FIRST_COMPLETED)
            for f in ready:
                results[waiting[f]] = f.result()
                n += 1
                done(n)
        return results
    finally:
        pool.shutdown(wait=patient, cancel_futures=True)


# ---------------------------------------------------------------- secrets

_secrets: set[str] = set()
_secrets_lock = threading.Lock()


def register_secret(value: str) -> None:
    """Remember a secret so it can never appear in a log line or an error."""
    value = (value or "").strip()
    if len(value) >= 6:
        with _secrets_lock:
            _secrets.update({value, quote(value, safe=""), quote_plus(value)})


def redact(text) -> str:
    text = str(text)
    with _secrets_lock:
        known = sorted(_secrets, key=len, reverse=True)
    for s in known:
        text = text.replace(s, "[hidden]")
    text = re.sub(r"(?i)([?&](?:key|token|api_key|client_secret)=)[^&\s'\"]+", r"\1[hidden]", text)
    return re.sub(r"/bot\d+:[\w-]+", "/bot[hidden]", text)


class RedactingFormatter(logging.Formatter):
    def format(self, record):  # covers the message, its arguments and the traceback
        return redact(super().format(record))


# ---------------------------------------------------------------- files

def write_atomic(path: Path, data: bytes | str) -> None:
    """Write to a temporary file, then swap it in, so a crash never leaves half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        replace_retry(tmp, path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def replace_retry(src: Path, dst: Path) -> None:
    """os.replace, retried: Windows antivirus and readers can hold a file for a moment."""
    for attempt in range(12):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 11:
                raise
            time.sleep(0.03 * (attempt + 1))


def write_json(path: Path, obj) -> None:
    write_atomic(path, json.dumps(obj, ensure_ascii=False, indent=1))


def read_json(path: Path, default=None):
    for attempt in range(5):
        try:
            return json.loads(Path(path).read_text("utf-8"))
        except FileNotFoundError:
            return default
        except PermissionError:
            time.sleep(0.03 * (attempt + 1))
        except ValueError:  # damaged, for example by a power cut: keep it aside and carry on without it
            log.error("%s is damaged and was set aside", path)
            with contextlib.suppress(OSError):
                os.replace(path, f"{path}.damaged")
            return default
    return default


def digest(*parts) -> str:
    h = hashlib.sha256()
    for p in parts:
        if isinstance(p, bytes):
            h.update(p)
        else:
            h.update(json.dumps(p, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8"))
        h.update(b"\x1f")
    return h.hexdigest()[:20]


def file_digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()[:20]


def folder_size(path: Path) -> int:
    total = 0
    if path.exists():
        for base, _, files in os.walk(path):
            for f in files:
                with contextlib.suppress(OSError):
                    total += os.path.getsize(os.path.join(base, f))
    return total


# ---------------------------------------------------------------- ffmpeg

@lru_cache(maxsize=1)
def ffmpeg_exe() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
_BELOW_NORMAL = 0x00004000 if sys.platform == "win32" else 0


def _fed(cmd: list, cwd: Path | None, feed, timeout: float) -> subprocess.CompletedProcess:
    p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=_NO_WINDOW | _BELOW_NORMAL)
    said: list[bytes] = []
    ear = threading.Thread(target=lambda: said.append(p.stderr.read()), daemon=True)
    ear.start()
    until = time.monotonic() + timeout
    try:
        with contextlib.suppress(OSError):  # it has stopped listening: its own message says why
            for piece in feed:
                p.stdin.write(piece)
                if time.monotonic() > until:
                    raise subprocess.TimeoutExpired(cmd, timeout)
        with contextlib.suppress(OSError):
            p.stdin.close()
        p.wait(max(1, until - time.monotonic()))
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
        ear.join(5)
    return subprocess.CompletedProcess(cmd, p.returncode, b"", b"".join(said))


def run_ffmpeg(args: list[str], cwd: Path | None = None, timeout: float = 600,
               stdin: bytes | None = None, loglevel: str = "error",
               quiet: bool = False, feed=None) -> subprocess.CompletedProcess:
    """Run FFmpeg without a shell. Raises Problem with the last error line if it fails. feed: pieces for its input, made one by one."""
    cmd = [ffmpeg_exe(), "-hide_banner", "-nostdin" if stdin is None and feed is None else "-y", "-y", "-v", loglevel, *map(str, args)]
    try:
        p = _fed(cmd, cwd, feed, timeout) if feed is not None else subprocess.run(cmd, cwd=cwd, input=stdin, capture_output=True, timeout=timeout,
                           stdin=subprocess.DEVNULL if stdin is None else None,
                           creationflags=_NO_WINDOW | _BELOW_NORMAL)
    except subprocess.TimeoutExpired:
        raise Problem(f"FFmpeg took longer than {int(timeout)} seconds and was stopped.") from None
    if p.returncode:
        err = p.stderr.decode("utf-8", "replace").strip()
        log.log(logging.DEBUG if quiet else logging.ERROR, "ffmpeg failed (%s): %s\n%s",
                p.returncode, " ".join(map(str, args))[:1500], err[-3000:])
        last = next((x for x in reversed(err.splitlines()) if x.strip()), "unknown error")
        raise Problem(f"FFmpeg could not finish: {last[:200]}")
    return p


def probe(path: Path) -> dict:
    """Width, height, duration and stream facts, read by FFmpeg itself (no ffprobe in the bundle)."""
    p = subprocess.run([ffmpeg_exe(), "-hide_banner", "-nostdin", "-i", str(path)],
                       capture_output=True, timeout=60, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    text = p.stderr.decode("utf-8", "replace")
    out: dict = {"video": None, "audio": None, "duration": None}
    if m := re.search(r"Duration: (\d+):(\d+):(\d+\.?\d*)", text):
        out["duration"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    if m := re.search(r"Stream #\S+.*?Video: (\w+).*?, (\d{2,5})x(\d{2,5})(.*)", text):
        fps = re.search(r"([\d.]+) fps", m[4])
        out["video"] = {"codec": m[1], "width": int(m[2]), "height": int(m[3]),
                        "fps": float(fps[1]) if fps else None}
    if m := re.search(r"Stream #\S+.*?Audio: (\w+).*?, (\d+) Hz", text):
        out["audio"] = {"codec": m[1], "rate": int(m[2])}
    return out


# ---------------------------------------------------------------- windows

@contextlib.contextmanager
def keep_awake():
    """Stop Windows from sleeping while a video is being made."""
    if sys.platform != "win32":
        yield
        return
    import ctypes
    fn = ctypes.windll.kernel32.SetThreadExecutionState
    fn(0x80000000 | 0x00000001)  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
    try:
        yield
    finally:
        fn(0x80000000)
