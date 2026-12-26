"""The web edition uses the same rules as the Windows app. This writes them to site/make, and can show the site here.

    python tools/site.py            write rules.json, guess.js, pick.js, chat.js, again.js and the cartoon drawings
    python tools/site.py serve      also open the site on http://127.0.0.1:8770, with its voice service
"""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SITE = ROOT / "site"


def prompts() -> dict:
    """The writer's own instructions, with gaps like {{topic}} for the browser to fill in."""
    from unittest import mock

    from tubekarigar import languages, writer
    gap = replace(languages.get("en"), name="{{language}}")
    facts = [{"title": "{{facts}}", "text": ""}]
    with mock.patch.object(writer, "get", lambda code: gap), mock.patch.object(writer, "_amount", lambda s, code: "{{amount}}"), \
            mock.patch.dict(writer.KINDS, {"gap": ("", "{{how}}")}):
        wished = writer.wished("{{wishes}}")
        with mock.patch.object(writer, "wished", lambda w: "{{wishes}}"):
            paint = writer._paint_words([{"say": "{{numbered}}"}], "{{title}}", "{{look}}", "x")
            review = writer._review("{{script}}", "en", facts, "x")
        out = {"brief": writer._brief("{{topic}}", "en", "{{seconds}}", "gap", facts, "{{extra}}"), "review": review, "paint": paint, "wished": wished,
               "outline": writer._outline("{{topic}}", "en", "{{chapters}}", "gap", facts, "{{extra}}"),
               "chapter": writer._place(1, 3, "{{title}}", "{{chapter}}", ["{{others}}"], "{{before}}", "en"),
               "places": list(writer.PLACES), "chat": writer.for_chat("en"), "shape": writer.SHAPE, "translation": writer._translation("{{script}}", "{{many}}", "{{before}}", "en"), "words": writer._picture_words([{"say": "{{numbered}}"}], "{{title}}")}
    return {k: v.replace("### {{facts}}\n", "{{facts}}") if isinstance(v, str) else v for k, v in out.items()}


def rules() -> dict:
    from tubekarigar import aloud, captions, clips, maker, painter, pictures, text, voice, writer
    from tubekarigar.languages import ALSO, EDITION, LANGUAGES, VOICES
    return {
        "languages": [[k, v.name, v.native, v.hello, v.right_to_left, v.spaces] for k, v in LANGUAGES.items()],
        "voices": [[k, v["name"], v["label"], v["language"]] for k, v in VOICES.items()],
        "also": ALSO, "shows": [[k, v] for k, v in maker.SHOWS.items()], "looks": [[k, *v] for k, v in painter.LOOKS.items()], "keyless": painter.KEYLESS, "madeWithAi": pictures.MADE_WITH_AI, "talk": sorted(clips._TALK), "land": sorted(clips._LAND), "fine": sorted(clips._FINE),
        "space": sorted(clips._SPACE), "view": clips._VIEW.pattern, "chat": sorted(clips._CHAT), "others": clips._OTHERS.pattern,
        "kinds": [[k, name, how] for k, (name, how) in writer.KINDS.items()], "lengths": writer.LENGTHS, "chapter": writer.CHAPTER, "chatMost": writer.CHAT_MOST, "chatLetters": writer.CHAT_LETTERS, "atOnce": writer.AT_ONCE, "edition": EDITION,
        "prompts": prompts(), "free": pictures.FREE.pattern, "stops": text._STOPS, "pauses": text._PAUSES, "closes": text._CLOSES, "short": sorted(text._SHORT),
        "notPhoto": sorted(pictures._NOT_A_PHOTO), "heavy": sorted(pictures._HEAVY), "events": sorted(pictures._EVENTS), "places": sorted(pictures._PLACES),
        "general": sorted(pictures._GENERAL), "filler": sorted(pictures._FILLER), "apart": pictures.APART,
        "signs": aloud.SIGNS, "sizes": aloud.SIZES, "km": aloud.KM, "bn": [list(text.BN_NUMBERS), text._WORDS], "pace": voice.PACE, "rest": voice.REST, "noRest": voice.NO_REST,
        "gap": voice.GAP, "breath": voice.BREATH, "style": captions.STYLE, "shape": captions.SHAPE, "shot": captions.SHOT,
    }


def write() -> str:
    return json.dumps(rules(), ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"


def same_files() -> dict[Path, str]:
    """Files that both editions use unchanged."""
    return {SITE / "make" / name: (ROOT / "tubekarigar" / "static" / name).read_text("utf-8") for name in ("guess.js", "pick.js", "chat.js", "again.js")}


def art() -> dict[str, bytes]:
    """The drawings, the scenery, the word lists and the rules of the cartoon films."""
    from tubekarigar import cartoon
    files = {p.relative_to(cartoon.ART).as_posix(): p.read_bytes() for p in cartoon.ART.rglob("*") if p.is_file()}
    return {**files, "cartoon.json": (json.dumps(cartoon.rules(), ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n").encode()}


def write_art() -> None:
    home, wanted = SITE / "make" / "art", art()
    for name, content in wanted.items():
        file = home / name
        if not file.exists() or file.read_bytes() != content:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content)
    for old in home.rglob("*"):
        if old.is_file() and old.relative_to(home).as_posix() not in wanted:
            old.unlink()


def serve(port: int = 8770) -> None:
    sys.path.insert(0, str(SITE / "api"))
    import voice
    headers = json.loads((SITE / "vercel.json").read_text("utf-8"))["headers"][0]["headers"]

    class Here(SimpleHTTPRequestHandler):
        extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".mjs": "text/javascript", ".webmanifest": "application/manifest+json"}

        def __init__(self, *a):
            super().__init__(*a, directory=str(SITE))

        def end_headers(self):
            for h in headers:
                self.send_header(h["key"], h["value"])
            self.send_header("cache-control", "no-store")
            super().end_headers()

        def do_POST(self):
            voice.handler.do_POST(self) if self.path == "/api/voice" else self.send_error(404)

        def do_OPTIONS(self):
            voice.handler.do_OPTIONS(self)

        def log_message(self, *a):
            pass
    print(f"http://127.0.0.1:{port}/make/", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Here).serve_forever()


if __name__ == "__main__":
    for file, text in {SITE / "make" / "rules.json": write(), **same_files()}.items():
        file.write_text(text, "utf-8", newline="\n")
    write_art()
    if sys.argv[1:] == ["serve"]:
        serve()
