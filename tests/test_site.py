"""The website must follow the same rules as the Windows app, and its voice service must refuse nonsense."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tubekarigar import languages, text, writer
from tubekarigar.aloud import aloud, own_list
from tubekarigar.util import Problem

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "site" / "api")]
LATIN = "af sq az bs ca hr cs da nl en et fil fi fr gl de hu is id ga it jv lv lt ms mt nb pl pt ro sk sl so es su sw sv tr uz vi cy zu".split()
OWN = "Worcester = Wooster\nNew Delhi = Noo Dellee\nNASA = Nassa"
HARD = ["১৯৭১ সালে দাম ৳৩.৫ কোটি, ৫–১০ কিমি, −২০ °C & ১০%। NASA-র YouTube!", "In 1985, NASA's Dr. Lee (from Worcester) spent $2.5 million – why? He had 5 – 10 men & 3–1 odds.",
        "Am 6. Mai 1914–1918, −3 Grad, Tel. 017-4456. $20 mil, 7 km/h, 7 km.", "[old boat, river]\n# Heading\nFirst line. Second line!\n\nNew part 🎉 *bold*.", "2024-12-26 & A&B, 1,20,000 or 10.000–20.000, €20."]


def load_site():
    import importlib.util
    spec = importlib.util.spec_from_file_location("site_tool", ROOT / "tools" / "site.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_the_website_has_the_newest_rules():
    assert (ROOT / "site/make/rules.json").read_text("utf-8") == load_site().write(), "Run: python tools/site.py"
    for file, content in load_site().same_files().items():
        assert file.read_text("utf-8") == content, "Run: python tools/site.py"
    home, ours = ROOT / "site/make/art", load_site().art()
    assert {p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file()} == set(ours), "Run: python tools/site.py"
    for name, content in ours.items():
        assert (home / name).read_bytes().replace(b"\r\n", b"\n") == content.replace(b"\r\n", b"\n"), "Run: python tools/site.py"


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_pasted_words_choose_their_language():
    """English is chosen, somebody pastes another alphabet: the language must follow. Latin letters never change a Latin language."""
    ask = [[v.hello, "en", []] for v in languages.LANGUAGES.values()] + [[v.hello, k, []] for k, v in languages.LANGUAGES.items()]
    more = {"bn": ["Coffee smells better", "bn", ["fr"], "fr"], "mixed": ["আমার iPhone 15 Pro Max কেনা", "en", [], "bn"], "marks": ["# শিরোনাম\n[tea garden, boats, river]\nচায়ের দেশে", "en", [], "bn"],
            "kana": ["東京は大きい", "en", [], "ja"], "han": ["東京", "ja", [], "ja"], "short": ["12", "bn", [], "bn"], "home": ["नमस्ते", "en", ["mr"], "mr"], "stays": ["नमस्ते", "ne", ["hi"], "ne"]}
    code = "eval(require('fs').readFileSync(process.argv[1],'utf8').replace('\"use strict\";','')+';globalThis.f=languageOf');console.log(JSON.stringify(JSON.parse(require('fs').readFileSync(0,'utf8')).map(a=>f(...a))))"
    out = json.loads(subprocess.run(["node", "-e", code, str(ROOT / "tubekarigar/static/guess.js")], input=json.dumps(ask + [m[:3] for m in more.values()]).encode(), capture_output=True, check=True, timeout=60).stdout)
    n = len(languages.LANGUAGES)
    for (k, v), guess, kept in zip(languages.LANGUAGES.items(), out, out[n:]):
        assert guess == ("en" if k in LATIN else k), k
        assert kept == k
    assert out[2 * n:] == [m[3] for m in more.values()]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_the_website_follows_the_same_rules():
    jobs = [{"text": t, "language": c, "own": OWN} for c in languages.LANGUAGES for t in [f"{languages.get(c).hello} −20 °C, 5–10 km & 10% $20 €20.", *HARD]]
    for j in jobs:
        if not languages.get(j["language"]).spaces:  # Windows and the browser may cut Thai or Chinese words differently
            j["words"] = text.split_words(j["text"], j["language"])
    out = json.loads(subprocess.run(["node", str(ROOT / "tests/web_rules.mjs")], input=json.dumps(jobs).encode(), capture_output=True, check=True, timeout=60).stdout)
    for j, web in zip(jobs, out):
        words = j.get("words") or text.split_words(j["text"], j["language"])
        if "words" not in j:
            assert web["words"] == words
            assert web["scenes"] == [{"say": s["say"], "key": s["key"], "search": s["search"]} for s in text.parse_script(j["text"], j["language"])]
        assert [tuple(g) for g in web["aloud"]] == aloud(words, j["language"], own_list(OWN)), j
        assert web["sentences"] == text.split_sentences(j["text"]) and web["tidy"] == text.tidy(j["text"])
        assert web["ends"] == [text.ends_phrase(w) for w in words]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_your_own_chat_gets_the_same_request_and_is_read_the_same(monkeypatch):
    import fakes
    facts = [{"title": "River", "page": "https://en.wikipedia.org/wiki/River", "text": " ".join(("A river is a natural stream of fresh water. " * 4).split())}]
    monkeypatch.setattr(writer, "notes", lambda topic, language: facts if language == "en" else facts * 2)
    jobs = []
    for code, l in languages.LANGUAGES.items():
        ask = {"topic": "The “river”\\n", "language": code, "seconds": 90, "kind": "own", "wishes": "funny, for teenagers" if code != "en" else ""}
        other = fakes.written("Write one in " + ("English" if not l.hello.isascii() and code not in LATIN else "Bangla"))
        jobs.append({"ask": ask, "hello": l.hello, "turned": [fakes.written(f"Tell this narration again in {l.name}. exactly {n} parts") for n in (3, 2)],
                     "answers": [fakes.written(f"You are the {l.name} editor") if l.name.isalpha() else other, other, "REQUEST", "Here you are.", '{"title": "x"']})
    script = {"title": "Life on the “river”", "check_claims": ["A bridge came in 1997."], "scenes": [
        {"say": "The boats leave at dawn.", "key": "Life on the river", "search": ["river", "boat"], "spare": ["x"]}, {"say": "A \\ bridge.", "key": "", "search": []}, {"say": "Night.", "key": "", "search": ["night"]}]}
    pages = [{"title": f["title"], "fullurl": f["page"], "extract": f["text"], "index": 1} for f in facts]
    out = json.loads(subprocess.run(["node", str(ROOT / "tests/web_chat.mjs")], input=json.dumps({"jobs": jobs, "pages": pages, "script": {**script, "claims": script["check_claims"]}}).encode(), capture_output=True, check=True, timeout=60).stdout)
    for job, web in zip(jobs, out):
        code = job["ask"]["language"]
        ours = writer.chat_request(**job["ask"])
        assert web["text"] == ours["request"] and web["facts"] == ours["facts"] and web["own"] > 0.9, code
        for a, read in zip(job["answers"], web["read"]):
            try:
                d = writer.from_chat(ours["request"] if a == "REQUEST" else a, code, ours["facts"])
                assert read == {"title": d["title"], "scenes": d["scenes"], "claims": d["check_claims"], "sources": d["sources"]}, code
            except Problem as e:
                assert read == str(e), code
        request = writer.translation_for_chat(script, code)
        assert "".join(web["again"].split()) == "".join(request.split())  # only the blanks inside the JSON differ
        assert "exactly 3 parts" in request
        for i, a in enumerate([*job["turned"], request]):
            for more, read in zip((True, False), web["turned"][i * 2:]):
                try:
                    d = writer.translated_by_chat(a, script, code, more)
                    assert read == {"title": d["title"], "scenes": d["scenes"], "claims": d["check_claims"]} and i == 0, code
                    assert [s["search"] for s in d["scenes"]] == [["river", "boat"], ["harbour", "sail"] if more else [], ["night"]] and [bool(s["key"]) for s in d["scenes"]] == [True, False, False]
                except Problem as e:
                    assert read == str(e) and i > 0, code


@pytest.fixture
def api(monkeypatch):
    import voice as service
    monkeypatch.setattr(service.time, "sleep", lambda s: None)
    service._seen.clear()
    return service


def test_the_voice_service_answers_and_refuses(api, monkeypatch):
    async def said(text, voice, rate):
        assert rate == "+8%"
        return b"x" * 2000, [[0.1, 0.5, "Hello"]]
    monkeypatch.setattr(api, "speak", said)
    code, body = api.answer({"text": "Hello", "voice": "en-US-AvaNeural", "rate": 8})
    assert code == 200 and body["words"] and body["audio"]
    for bad in ({}, {"text": "", "voice": "en-US-AvaNeural"}, {"text": "Hi", "voice": "x' onload"}, {"text": "?!", "voice": "en-US-AvaNeural"}, {"text": 5, "voice": "en-US-AvaNeural"},
                {"text": "Hi", "voice": "en-US-AvaNeural", "rate": 900}, {"text": "Hi", "voice": "en-US-AvaNeural", "rate": "+5%"}):
        assert api.answer(bad)[0] == 400
    assert api.answer({"text": "a" * (api.MOST + 1), "voice": "en-US-AvaNeural"})[0] == 413


def test_a_silent_service_is_explained(api, monkeypatch):
    async def broken(*a):
        raise OSError("no line")
    monkeypatch.setattr(api, "speak", broken)
    code, body = api.answer({"text": "Hello", "voice": "en-US-AvaNeural"})
    assert code == 502 and "another voice" in body["error"]


def test_the_voice_library_accepts_every_voice(api):
    import edge_tts
    from tubekarigar import voice
    for name in languages.VOICES:  # Inuktitut was refused by its short name
        assert api.VOICE.fullmatch(name) and api.whole(name) == voice.whole(name)
        edge_tts.Communicate("x", api.whole(name))


def test_a_voice_that_has_gone_quiet_is_not_waited_for(api, monkeypatch):
    from edge_tts import exceptions
    from tubekarigar import util, voice
    calls = []

    async def quiet(text, name, rate):
        calls.append(name)
        raise exceptions.ConnectionClosedBeforeAudio("closed")
    monkeypatch.setattr(api, "speak", quiet)
    monkeypatch.setattr(api.time, "sleep", lambda s: None)
    code, said = api.answer({"text": "Hej", "voice": "da-DK-ChristelNeural", "rate": 0})
    assert code == 502 and said["silent"] and len(calls) == 2
    calls.clear()
    monkeypatch.setattr(voice, "_edge_one", quiet)
    monkeypatch.setattr(voice, "rest", lambda s: None)
    with pytest.raises(util.Problem, match="did not answer"):
        voice.edge("Hej", "da-DK-ChristelNeural", "da", "short")
    assert len(calls) == 2


def test_only_this_website_may_use_the_voice(api, monkeypatch):
    class Ask:
        def __init__(self, **h):
            self.headers = {k.replace("_", "-"): v for k, v in h.items()}
    monkeypatch.setattr(api, "FRIENDS", {"https://friend.example"})
    assert api._origin(Ask(origin="https://a.example", host="a.example")) and api._origin(Ask(origin="https://friend.example", host="a.example"))
    assert not api._origin(Ask(origin="https://evil.example", host="a.example")) and not api._origin(Ask(host="a.example"))


def test_one_visitor_cannot_use_it_all_up(api):
    assert not any(api.too_many("1.2.3.4") for _ in range(api.A_MINUTE)) and api.too_many("1.2.3.4") and not api.too_many("5.6.7.8")
