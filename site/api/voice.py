"""The voice of the web edition: text goes in, sound and the time of every word come out. Nothing is stored."""
import asyncio
import base64
import contextvars
import json
import os
import re
import threading
import time
from collections import defaultdict, deque
from functools import lru_cache
from http.server import BaseHTTPRequestHandler

VOICE = re.compile(r"[a-z]{2,3}(-[A-Za-z0-9]{2,9}){1,3}-[A-Za-z]{2,40}Neural")
MOST = 900          # letters in one request. The page sends one scene at a time
A_MINUTE = 150      # requests from one visitor
LAG = 0.05          # the MP3 decoder delays the sound slightly
FRIENDS = {o for o in os.environ.get("TUBEKARIGAR_SITES", "https://tubekarigar.onrender.com").split(",") if o}  # other addresses of this same site
_seen: dict = defaultdict(deque)
_lock = threading.Lock()


def too_many(who: str) -> bool:
    now = time.monotonic()
    with _lock:
        if len(_seen) > 5000:
            _seen.clear()
        q = _seen[who]
        while q and now - q[0] > 60:
            q.popleft()
        q.append(now)
        return len(q) > A_MINUTE


_finer = contextvars.ContextVar("finer", default=False)


@lru_cache(maxsize=1)
def twice_the_quality() -> None:
    """The service also sends its sound with twice the data. The library always asks for the small one."""
    from aiohttp import ClientWebSocketResponse as Line
    send = Line.send_str

    async def better(self, data, *a, **k):
        return await send(self, data.replace("24khz-48kbitrate", "24khz-96kbitrate") if _finer.get() else data, *a, **k)
    Line.send_str = better


def whole(voice: str) -> str:
    """The voice's full name. The library refuses the short names of some languages, such as Inuktitut."""
    place, name = voice.rsplit("-", 1)
    return f"Microsoft Server Speech Text to Speech Voice ({place}, {name})"


async def speak(text: str, voice: str, rate: str) -> tuple[bytes, list]:
    import edge_tts
    audio, words = bytearray(), []
    async for part in edge_tts.Communicate(text, whole(voice), rate=rate, boundary="WordBoundary").stream():
        if part["type"] == "audio":
            audio += part["data"]
        elif part["type"] == "WordBoundary":
            s = part["offset"] / 1e7 + LAG
            words.append([round(s, 3), round(s + part["duration"] / 1e7, 3), part["text"]])
    return bytes(audio), words


def answer(b: dict) -> tuple[int, dict]:
    text, voice, rate = b.get("text"), b.get("voice"), b.get("rate", 0)
    if type(rate) is not int or abs(rate) > 25 or not isinstance(text, str) or not isinstance(voice, str) or not VOICE.fullmatch(voice) or not any(c.isalnum() for c in text):
        return 400, {"error": "Send some words and the name of a voice."}
    if len(text) > MOST:
        return 413, {"error": f"At most {MOST} letters at a time."}
    twice_the_quality()
    silent = 0
    for tries in range(3):
        try:
            _finer.set(tries < 2)  # the last try asks for exactly what the library knows
            audio, words = asyncio.run(asyncio.wait_for(speak(text, voice, f"{rate:+d}%"), 16))
            if len(audio) > 1000 and words:
                return 200, {"audio": base64.b64encode(audio).decode(), "words": words}
        except Exception as e:  # the library raises many different network errors
            print("voice:", type(e).__name__, str(e)[:120])
            silent += type(e).__name__ == "ConnectionClosedBeforeAudio"
            if silent == 2:  # this voice has gone quiet, sometimes for days. The page takes another one at once
                return 502, {"error": "This voice is not answering at the moment. Choose another voice.", "silent": True}
        time.sleep(0.6 * (tries + 1))
    return 502, {"error": "The voice service did not answer. Try again in a moment, or choose another voice."}


def _origin(h) -> str | None:
    """The page that asks must be this site itself, or a friend of it."""
    origin = h.headers.get("origin", "")
    mine = {h.headers.get("host", ""), h.headers.get("x-forwarded-host", "")} - {""}
    return origin if origin and (origin.partition("://")[2] in mine or origin in FRIENDS) else None


def _send(h, code: int, body: dict | None, origin: str | None) -> None:
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else b""
    h.send_response(code)
    if origin:
        h.send_header("access-control-allow-origin", origin)
        h.send_header("access-control-allow-headers", "content-type")
        h.send_header("access-control-allow-methods", "POST")
        h.send_header("access-control-max-age", "86400")
    h.send_header("vary", "origin")
    if data:
        h.send_header("content-type", "application/json; charset=utf-8")
    h.send_header("content-length", str(len(data)))
    h.end_headers()
    h.wfile.write(data)


class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        _send(self, 204, None, _origin(self))

    def do_POST(self):
        size = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(min(size, 16384))
        origin = _origin(self)
        if not origin:
            return _send(self, 403, {"error": "This voice belongs to the TubeKarigar website."}, None)
        if size > 16384 or "json" not in self.headers.get("content-type", ""):
            return _send(self, 400, {"error": "Send JSON."}, origin)
        if too_many((self.headers.get("x-forwarded-for") or self.client_address[0]).split(",")[0].strip()):
            return _send(self, 429, {"error": "That was a lot at once. Wait a minute, then continue."}, origin)
        try:
            b = json.loads(raw)
        except ValueError:
            b = None
        if not isinstance(b, dict):
            return _send(self, 400, {"error": "Send JSON."}, origin)
        _send(self, *answer(b), origin)
