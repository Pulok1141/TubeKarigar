"""python -m tubekarigar: start the dashboard and open it in the browser."""
from __future__ import annotations

import argparse
import socket
import sys
import threading
import time
import webbrowser

import requests

from . import APP_NAME, __version__
from .util import DATA, read_json, write_json

PORT = 8765


def already_running(port: int) -> bool:
    try:
        return requests.get(f"http://127.0.0.1:{port}/api/ping", timeout=1.5).json().get("app") == APP_NAME
    except (requests.RequestException, ValueError, AttributeError):
        return False


def only_copy():
    """Two copies must never work on the same videos. Returns the held lock, or None when another copy has it."""
    f = open(DATA / "app.lock", "a+b")
    try:
        if sys.platform == "win32":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None


def free_port(first: int) -> int:
    for port in range(first, first + 20):
        with socket.socket() as s:
            if sys.platform == "win32":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit("No free port was found. Close other programs and try again.")


def main() -> None:
    a = argparse.ArgumentParser(prog="tubekarigar")
    a.add_argument("--port", type=int, default=PORT)
    a.add_argument("--no-browser", action="store_true")
    args = a.parse_args()
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        lock = only_copy()
    except OSError:
        raise SystemExit(f"\n  {APP_NAME} cannot write to this folder:\n  {DATA}\n  Move the whole TubeKarigar folder to a normal place, such as Documents, and start it again.\n") from None
    if not lock:
        known = read_json(DATA / "port.json", {}).get("port", args.port)
        for _ in range(20):  # it may be starting up at this very moment
            if already_running(known):
                break
            time.sleep(0.5)
        print(f"{APP_NAME} is already open at http://127.0.0.1:{known}")
        if not args.no_browser:
            webbrowser.open(f"http://127.0.0.1:{known}")
        return
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetConsoleTitleW(f"{APP_NAME}: close this window to stop it")
    from werkzeug.serving import make_server
    from .server import create_app, log_to_file
    log_to_file()
    app = create_app()
    port = free_port(args.port)
    server = make_server("127.0.0.1", port, app, threaded=True)
    write_json(DATA / "port.json", {"port": port})
    app.extensions["worker"].start()
    app.extensions["publisher"].start()
    app.extensions["bot"].start()
    from .render import pick_encoder
    threading.Thread(target=pick_encoder, name="encoder-test", daemon=True).start()  # ready before the first video needs it
    url = f"http://127.0.0.1:{port}"
    print(f"\n  {APP_NAME} {__version__} is running at {url}\n  Keep this window open while you use it. Close it to stop.\n", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.extensions["worker"].stop()
        app.extensions["publisher"].stop()
        app.extensions["bot"].stop()
        lock.close()


if __name__ == "__main__":
    main()
