"""Small fake versions of every outside service, on this computer. No test ever touches the internet."""
from __future__ import annotations

import base64
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

GOOD = {"gemini": "good-gemini-key-000", "groq": "good-groq-key-000", "openrouter": "good-openrouter-key-000",
        "cloudflare": "good-cloudflare-token-000", "account": "0123456789abcdef0123456789abcdef", "pixabay": "good-pixabay-key-000",
        "pexels": "good-pexels-key-000", "telegram": "123456789:good-telegram-token-00000000", "client_id": "good.apps.example", "client_secret": "good-client-secret",
        "anthropic": "sk-ant-good-key-000000", "openai": "sk-good-openai-key-000000"}


def picture(seed: int, w: int = 900, h: int = 1200) -> bytes:
    """A real JPEG, different for every seed."""
    from tubekarigar.util import run_ffmpeg
    rng = np.random.default_rng(seed)
    small = rng.integers(40, 230, (h // 100, w // 100, 3), dtype=np.uint8)
    img = np.kron(small, np.ones((100, 100, 1), dtype=np.uint8))
    grain = np.kron(rng.integers(-14, 15, (h // 10, w // 10, 3)), np.ones((10, 10, 1), dtype=np.int16))  # photos are never perfectly even
    img = np.clip(img + grain, 0, 255).astype(np.uint8)
    ppm = b"P6\n%d %d\n255\n" % (img.shape[1], img.shape[0]) + img.tobytes()
    return run_ffmpeg(["-f", "ppm_pipe", "-i", "pipe:0", "-c:v", "mjpeg", "-q:v", "3", "-pix_fmt", "yuvj420p", "-f", "mjpeg", "pipe:1"], stdin=ppm).stdout


def moving(seed: int, vf: str = "", seconds: int = 7) -> bytes:
    """A real clip: the camera travels over a grainy picture."""
    import tempfile
    from tubekarigar.util import run_ffmpeg
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "a.jpg").write_bytes(picture(seed, 1600, 800))
        run_ffmpeg(["-loop", "1", "-framerate", "15", "-i", "a.jpg", "-t", str(seconds), "-vf", f"crop=854:480:x=t*40:y=100{vf}", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "a.mp4"], cwd=d)
        return (Path(d) / "a.mp4").read_bytes()


def written(prompt: str) -> str:
    """What a writing service answers: a small script in the language that was asked for."""
    from tubekarigar.languages import LANGUAGES
    if "An AI painter" in prompt:
        return json.dumps({"parts": [["A small red robot in the rain, wide view", "The same street, close"]] * len(re.findall(r"^\d+\. ", prompt, re.M))})
    if m := re.search(r"Tell this narration again in ([^.]+)\.", prompt):  # a translation: every part, in the other language
        hello, many = next(l.hello for l in LANGUAGES.values() if l.name == m[1]), int(re.search(r"exactly (\d+) parts", prompt)[1])
        return "```json\n" + json.dumps({"title": hello[:60], "parts": [{"say": f"{hello} {hello}", "screen": hello[:20], "pictures": ["harbour", "sail"]}] * many, "check": [hello], "used": []}, ensure_ascii=False) + "\n```"
    if "photo searches" in prompt:
        return json.dumps({"parts": [["river boat", "market"]] * len(re.findall(r"^\d+\. ", prompt, re.M))})
    if "Plan one in exactly" in prompt:
        many = int(re.search(r"in exactly (\d+) chapters", prompt)[1])
        return json.dumps({"title": "Rivers", "chapters": [{"name": f"Part {i + 1}", "about": f"Tells thing {i + 1}.", "look": "river"} for i in range(many)]})
    name = re.search(r"Write one in (\w+)|You are the (\w+) editor", prompt)
    hello = next(l.hello for l in LANGUAGES.values() if l.name == (name[1] or name[2]))
    script = {"title": hello[:60], "parts": [{"say": f"{hello} {hello}", "screen": hello[:20], "pictures": ["river boat", "market"]} for _ in range(4)], "check": [hello], "used": ["River"]}
    return "Here it is:\n```json\n" + json.dumps(script, ensure_ascii=False) + "\n```"


class Fake:
    def __init__(self):
        self.prompts: list[str] = []
        self.busy, self.albums, self.empty = False, [], ""     # Wikimedia's search is often too busy; its albums still answer
        self.answer = written                  # replaced in tests to answer badly
        self.mode: dict[str, int | str] = {}   # service -> an error code to answer with, or "html"
        self.hits: list[tuple[str, str]] = []
        self.pictures: dict[int, bytes] = {}
        self.clips: dict[int, bytes] = {}
        self.painted = 0
        self.asked: list[tuple[str, str]] = []  # which paid model was asked
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def send(self, code, body, kind="application/json", extra=()):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("content-type", kind)
                self.send_header("content-length", str(len(data)))
                for k, v in extra:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                n = int(self.headers.get("content-length") or 0)
                raw = self.rfile.read(n).decode()
                self.answer("POST", json.loads(raw) if "json" in self.headers.get("content-type", "") else parse_qs(raw))

            def do_GET(self):
                self.answer("GET", {})

            def answer(self, method, form):
                u = urlparse(self.path)
                name, _, path = u.path.lstrip("/").partition("/")
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                outer.hits.append((name, self.path))
                if name in outer.mode:
                    m = outer.mode[name]
                    if isinstance(m, tuple):
                        return self.send(*m)
                    return self.send(200, b"<html>login</html>", "text/html") if m == "html" else self.send(m, {"error": "forced"})
                auth = self.headers.get("authorization", "")
                bearer = auth.removeprefix("Bearer ")
                if name == "gemini":
                    if self.headers.get("x-goog-api-key") == GOOD["gemini"] and method == "POST":
                        prompt = form["contents"][0]["parts"][0]["text"]
                        outer.prompts.append(prompt)
                        return self.send(200, {"candidates": [{"content": {"parts": [{"text": "hmm", "thought": True}, {"text": outer.answer(prompt)}]}}]})
                    if self.headers.get("x-goog-api-key") == GOOD["gemini"]:
                        return self.send(200, {"models": [{"name": f"models/{m}", "supportedGenerationMethods": ["embedContent" if "embed" in m else "generateContent"]} for m in
                            ("gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash", "gemini-3-flash-preview", "gemini-3.1-pro-preview", "gemini-embed")]})
                    return self.send(400, {"error": {"code": 400, "message": "API key not valid.", "details": [{"reason": "API_KEY_INVALID"}]}})
                if name == "anthropic":  # as platform.claude.com describes it: a wrong field or an old version is refused
                    if self.headers.get("x-api-key") != GOOD["anthropic"]:
                        return self.send(401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}})
                    if self.headers.get("anthropic-version") != "2026-10-21":
                        return self.send(400, {"type": "error", "error": {"type": "invalid_request_error", "message": "anthropic-version"}})
                    if method == "GET":
                        return self.send(200, {"data": [{"type": "model", "id": "claude-opus-5-6"}, {"type": "model", "id": "claude-haiku-5-5"}], "has_more": False})
                    if path != "v1/messages" or set(form) - {"model", "max_tokens", "messages"} or not form.get("max_tokens"):
                        return self.send(400, {"type": "error", "error": {"type": "invalid_request_error", "message": "field"}})
                    prompt = form["messages"][0]["content"]
                    outer.prompts.append(prompt)
                    outer.asked.append((name, form["model"]))
                    if outer.answer is None:
                        return self.send(200, {"type": "message", "content": [], "stop_reason": "refusal", "stop_details": {"type": "refusal", "category": None}})
                    return self.send(200, {"type": "message", "content": [{"type": "thinking", "thinking": "", "signature": "x"}, {"type": "text", "text": outer.answer(prompt)}], "stop_reason": "end_turn"})
                if name == "openai":  # as developers.openai.com describes the Responses API
                    if bearer != GOOD["openai"]:
                        return self.send(401, {"error": {"message": "Incorrect API key provided", "type": "invalid_request_error", "code": "invalid_api_key"}})
                    if method == "GET":
                        return self.send(200, {"object": "list", "data": [{"id": "gpt-6.3-astra"}, {"id": "gpt-6-luna"}]})
                    if path != "v1/responses" or set(form) - {"model", "input", "max_output_tokens", "store"}:
                        return self.send(400, {"error": {"message": "field", "type": "invalid_request_error"}})
                    outer.prompts.append(form["input"])
                    outer.asked.append((name, form["model"]))
                    return self.send(200, {"status": "completed", "output": [{"type": "reasoning", "summary": []}, {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": outer.answer(form["input"])}]}]})
                if method == "POST" and name == "cloudflare" and "/ai/run/" in path and bearer == GOOD[name]:
                    outer.painted += 1
                    return self.send(200, {"success": True, "result": {"image": base64.b64encode(picture(500 + outer.painted, 800, 800)).decode()}})
                if name == "pollinations":
                    outer.painted += 1
                    return self.send(200, picture(600 + outer.painted, 800, 800), "image/jpeg")
                if method == "POST" and name in ("groq", "openrouter", "cloudflare") and bearer == GOOD[name]:
                    prompt = form["messages"][0]["content"]
                    outer.prompts.append(prompt)
                    return self.send(200, {"choices": [{"message": {"content": outer.answer(prompt)}}]})
                if name in ("groq", "openrouter"):
                    return self.send(200, {"data": [{"id": "openai/gpt-oss-120b"}, {"id": "other"}]}) if bearer == GOOD[name] else self.send(401, {"error": {"message": "no"}})
                if name == "cloudflare":
                    ok = bearer == GOOD["cloudflare"] and GOOD["account"] in path
                    return self.send(200, {"success": True, "result": []}) if ok else self.send(400, {"success": False, "errors": [{"code": 9106}]})
                if name == "pixabay" and path == "api/videos/" and q.get("key") == GOOD["pixabay"]:
                    return self.send(200, {"hits": [{"id": i, "pageURL": f"https://pixabay.com/videos/id-{i}/", "tags": f"boat, clip {i}", "user": "Pixa", "duration": 7,
                                                     "videos": {"medium": {"url": f"{outer.url}/clip/{i}.mp4", "width": 1920, "height": 1080, "size": 1000}}} for i in range(70, 73)]})
                if name == "pixabay":
                    return self.send(200, {"total": 1, "hits": [outer.pixabay_hit(i) for i in range(40, 44)]}) if q.get("key") == GOOD["pixabay"] else self.send(400, b"[ERROR 400] Invalid or missing API key", "text/plain")
                if name == "pexels":
                    return self.send(200, {"photos": [outer.pexels_photo(i) for i in range(50, 53)]}) if auth == GOOD["pexels"] else self.send(401, {"code": "Unauthorized"})
                if name == "telegram":
                    return self.send(200, {"ok": True, "result": {"username": "tubekarigar_test_bot"}}) if GOOD["telegram"] in path else self.send(401, {"ok": False})
                if name == "google_oauth":
                    ok = form.get("client_id") == [GOOD["client_id"]] and form.get("client_secret") == [GOOD["client_secret"]]
                    return self.send(400, {"error": "invalid_grant"}) if ok else self.send(401, {"error": "invalid_client"})
                if name == "wikipedia" and "extracts" in q.get("prop", ""):
                    return self.send(200, {"query": {"pages": [{"title": "River", "index": 1, "fullurl": "https://en.wikipedia.org/wiki/River", "extract": "A river is a natural stream of fresh water. " * 4},
                                                               {"title": "Unrelated", "index": 2, "fullurl": "https://en.wikipedia.org/wiki/Unrelated", "extract": "Something else entirely, and quite long. " * 4}]}})
                if name == "wikipedia" and "langlinks" in q.get("prop", "") and q["gsrsearch"].isascii():
                    return self.send(200, {"query": {"pages": [{"title": "River", "index": 1}, {"title": "Something else", "index": 2}]}})
                if name == "wikipedia" and "langlinks" in q.get("prop", ""):
                    return self.send(200, {"query": {"pages": [{"title": "ভোরের নদী", "index": 1, "langlinks": [{"lang": "en", "title": "River (water)"}]}, {"title": "অন্য কিছু", "index": 2, "langlinks": [{"lang": "en", "title": "Wrong"}]}]}})
                if name == "commons" and "titles" in q:
                    asked = q["titles"].split("|")
                    return self.send(200, {"query": {"redirects": [{"from": "Category:Ship", "to": "Category:Ships"}],
                                                     "pages": [{"title": t, "categoryinfo": {"files": 40}} if t in ("Category:River boats", "Category:Ships")
                                                               else {"title": t, "categoryinfo": {"files": 0, "subcats": 0}, "templates": [{}], "links": [{"title": "Category:Panthera leo"}]} if t == "Category:Lions"
                                                               else {"title": t, "categoryinfo": {"files": 9}} if t == "Category:Videos of river boats"
                                                               else {"title": t, "missing": True} for t in {*asked, "Category:Ships"}]}})
                if name == "commons" and "videoinfo" in q.get("prop", ""):
                    if q["generator"] == "search":
                        return self.send(200, {"error": {"code": "cirrussearch-too-busy-error"}})
                    return self.send(200, {"query": {"pages": [outer.clip_page(i) for i in range(1, 9)]}})
                if name == "wikipedia" and q.get("generator") == "images":
                    outer.albums.append("article " + q["titles"])
                    return self.send(200, {"query": {"pages": [outer.commons_page(i) for i in range(1, 9)]}})
                if name == "commons" and q.get("gcmtype") == "subcat":
                    return self.send(200, {"query": {"pages": [{"title": t, "categoryinfo": {"files": n}} for t, n in (("Category:Panthera leo in art", 900), ("Category:Panthera leo resting", 30), ("Category:Dead lions", 50), ("Category:Tiny", 2))]}})
                if name == "commons" and q.get("generator") == "categorymembers":
                    outer.albums.append(q["gcmtitle"])
                    if q["gcmtitle"] == outer.empty:
                        return self.send(200, {"query": {"pages": [outer.commons_page(3)]}})
                    return self.send(200, {"query": {"pages": [outer.commons_page(i) for i in range(1, 9)]}})
                if name == "commons" and outer.busy:
                    return self.send(200, {"error": {"code": "cirrussearch-too-busy-error"}})
                if name == "commons":
                    return self.send(200, {"query": {"pages": [outer.commons_page(i) for i in range(1, 9)]}})
                if name == "openverse":
                    return self.send(200, {"results": [outer.openverse_item(i) for i in range(20, 30)]}, extra=[("x-ratelimit-limit-anon_search", "10/day"), ("x-ratelimit-available-anon_search", "7")])
                if name == "nasa":  # its own film, one by another maker, one with somebody's copyright, and a briefing
                    films = [("Earth Views from the Station", None, ""), ("Earth Views from a Rocket", "Rocket Company", ""), ("Earth Views at Night", None, "Courtesy of a studio"), ("Earth Views Briefing", None, "")]
                    return self.send(200, {"collection": {"items": [{"href": f"https://images-assets.nasa.gov/video/film {n}/collection.json", "data": [{"nasa_id": f"film {n}", "title": t, "photographer": who, "description": about, "center": "JSC"}]}
                                                                    for n, (t, who, about) in enumerate(films)]}})
                if name == "nasa_files" and path.endswith("collection.json"):
                    return self.send(200, [f"http://images-assets.nasa.gov/video/film 0/film 0~{size}.{kind}" for size, kind in (("orig", "mov"), ("large", "mp4"), ("small", "mp4"), ("thumb", "jpg"))])
                if name == "clip" or name == "nasa_files":
                    path = path if name == "clip" else "9"
                    i = int(re.search(r"\d+", path)[0])
                    if i not in outer.clips:
                        outer.clips[i] = moving(200 + i)
                    return self.send(200, outer.clips[i], "video/mp4")
                if name == "img":
                    i = int(re.search(r"\d+", path)[0])
                    if i not in outer.pictures:
                        outer.pictures[i] = picture(i)
                    return self.send(200, outer.pictures[i], "image/jpeg")
                self.send(404, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    # page 3 has a licence that is not allowed, page 4 is the same photo as page 1
    def commons_page(self, i: int) -> dict:
        lic = "CC BY-SA 4.0" if i == 3 else "CC BY 4.0"
        return {"pageid": i, "index": i, "title": f"File:Photo {i}.jpg", "imageinfo": [{
            "url": f"{self.url}/img/{1 if i == 4 else i}.jpg", "width": 900, "height": 1200, "mime": "image/jpeg", "descriptionurl": f"https://example.org/{i}",
            "extmetadata": {"LicenseShortName": {"value": lic}, "Artist": {"value": f"<a href='x'>Author &amp; {i}</a>"}, "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0"}}}]}

    # clip 3 has a licence that is not allowed, clip 5 is somebody talking, clip 6 is a cartoon
    def clip_page(self, i: int) -> dict:
        return {"pageid": 100 + i, "index": i, "title": f"File:{'Interview' if i == 5 else 'Boat'} {'abcdefgh'[i - 1] * 4}.webm", "categories": [{"title": "Category:Animations of boats" if i == 6 else "Category:Boats"}], "videoinfo": [{
            "url": f"{self.url}/clip/{i}.mp4", "width": 854, "height": 480, "duration": 7, "size": 400_000, "mime": "video/webm", "descriptionurl": f"https://example.org/clip{i}", "derivatives": [],
            "extmetadata": {"LicenseShortName": {"value": "CC BY-SA 4.0" if i == 3 else "CC BY 4.0"}, "Artist": {"value": f"Filmer {i}"}, "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0"}}}]}

    def pixabay_hit(self, i: int) -> dict:
        return {"id": i, "pageURL": f"https://pixabay.com/photos/{i}/", "tags": f"boat, {i}", "user": "Pixa", "largeImageURL": f"{self.url}/img/{i}.jpg", "imageWidth": 3000, "imageHeight": 4000}

    def pexels_photo(self, i: int) -> dict:
        return {"id": i, "url": f"https://www.pexels.com/photo/{i}/", "alt": f"Photo {i}", "photographer": "Pex", "width": 3000, "height": 4000, "src": {"large2x": f"{self.url}/img/{i}.jpg"}}

    def openverse_item(self, i: int) -> dict:
        return {"id": f"ov{i}", "title": f"Item {i}", "creator": "Someone", "license": "by-nc" if i == 21 else "by", "license_version": "2.0", "license_url": "https://x", "source": "flickr",
                "foreign_landing_url": f"https://example.org/ov{i}", "url": f"{self.url}/img/{i}.jpg", "width": 900, "height": 1200}

    def install(self, base: dict) -> None:
        for k in base:
            base[k] = f"{self.url}/{k}"

    def close(self) -> None:
        self.server.shutdown()


def fake_edge(fail: bool = False):
    """Stands in for the online voice: a tone for every word, with exact word times."""
    from tubekarigar.util import run_ffmpeg

    async def one(text: str, voice: str, rate: str):
        if fail:
            raise ConnectionError("no internet")
        events, at, sound = [], 0.12, [np.zeros(int(24000 * 0.12))]
        from tubekarigar.text import split_words
        for w in split_words(text, voice.split("-")[0]):
            d = 0.14 + 0.05 * len(w)
            t = np.arange(int(24000 * d)) / 24000
            sound += [0.3 * np.sin(2 * np.pi * (180 + 20 * (len(w) % 5)) * t) * np.minimum(1, np.minimum(t, d - t) * 60), np.zeros(int(24000 * 0.04))]
            bare = re.sub(r"[।,?!.،。，、？！។။።۔]", "", w).strip()
            events.append((at, at + d, bare))
            at += len(t) / 24000 + 0.04
        pcm = (np.concatenate([*sound, np.zeros(9600)]) * 32767).astype("<i2").tobytes()
        mp3 = run_ffmpeg(["-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "pipe:0", "-f", "mp3", "-b:a", "48k", "pipe:1"], stdin=pcm).stdout
        return mp3, events
    return one


if __name__ == "__main__":  # python tests/fakes.py [port] [data folder]: the real dashboard, with only fake services behind it
    import os
    import tempfile
    os.environ["TUBEKARIGAR_DATA"] = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("TUBEKARIGAR_DATA") or tempfile.mkdtemp(prefix="tubekarigar-fake-")
    from tubekarigar import services, voice
    from tubekarigar.server import create_app
    fake = Fake()
    fake.install(services.BASE)
    voice._edge_one = fake_edge(fail=os.environ.get("FAKE_NO_VOICE") == "1")
    from fake_google import Google
    Google().install(services.BASE)
    from fake_telegram import Telegram
    phone = Telegram()
    phone.install(services.BASE)
    if len(sys.argv) > 3:  # what the phone says and presses comes from this file, and what it sees goes into another one
        def driven():
            import time
            script, seen = Path(sys.argv[3]), Path(sys.argv[3] + ".seen.json")
            while True:
                if script.exists():
                    lines = script.read_text("utf-8").splitlines()
                    script.unlink()
                    for line in lines:
                        phone.tap(line[4:]) if line.startswith("tap ") else phone.write(line)
                        time.sleep(1.5)
                seen.write_text(json.dumps({n: {k: v if isinstance(v, (str, list)) else f"{len(v):,} bytes" for k, v in m.items()} for n, m in phone.chats.get(7, {}).items()}, ensure_ascii=False, indent=1), "utf-8")
                time.sleep(0.5)
        threading.Thread(target=driven, daemon=True).start()
    app = create_app()
    app.extensions["worker"].start()
    app.extensions["publisher"].start()
    app.extensions["bot"].start()
    print("fake services at", fake.url, flush=True)
    app.run("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8766, threaded=True)
