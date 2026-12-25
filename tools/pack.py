"""Puts everything the one-click Windows app needs into build/app. Runs on GitHub; tools/setup.iss turns the folder into one file.

    python tools/pack.py        needs Python 3.12 on Windows, the same version as the one that is packed"""
from __future__ import annotations

import hashlib
import io
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "build" / "app"
PYTHON = "3.12.10"
URL = f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip"
SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"


def main() -> None:
    assert sys.platform == "win32" and sys.version_info[:2] == (3, 12), "Use Python 3.12 on Windows."
    shutil.rmtree(APP.parent, ignore_errors=True)
    runtime = APP / "runtime"
    data = urllib.request.urlopen(URL, timeout=120).read()
    got = hashlib.sha256(data).hexdigest()
    assert got == SHA256, f"This is not the Python that was expected: {got}"
    zipfile.ZipFile(io.BytesIO(data)).extractall(runtime)
    (runtime / "python312._pth").write_text("python312.zip\n.\nLib\\site-packages\n..\n", "utf-8")
    subprocess.run([sys.executable, "-m", "pip", "install", "--no-compile", "--disable-pip-version-check", "--target", str(runtime / "Lib" / "site-packages"),
                    "-r", str(ROOT / "requirements.txt")], check=True)
    for name in ("msvcp140.dll", "msvcp140_1.dll"):  # Microsoft lets programs bring these along
        dll = Path("C:/Windows/System32") / name
        if dll.exists() and not (runtime / name).exists():
            shutil.copy2(dll, runtime)
    for name in ("tubekarigar", "assets", "docs"):
        shutil.copytree(ROOT / name, APP / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("LICENSE", "THIRD-PARTY.md", "README.md"):
        shutil.copy2(ROOT / name, APP)
    subprocess.run([str(runtime / "python.exe"), "-X", "utf8", "-c", "import tubekarigar.server, sherpa_onnx, edge_tts, imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"], check=True, cwd=APP)
    print(f"{sum(f.stat().st_size for f in APP.rglob('*') if f.is_file()) / 1e6:.0f} MB in {APP}")


if __name__ == "__main__":
    main()
