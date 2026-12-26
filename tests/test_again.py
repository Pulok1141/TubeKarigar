"""A finished video once more: in the other shape, or in another language."""
import json

import pytest

import fakes
from test_video import WORDS, quick  # noqa: F401
from tubekarigar import languages, maker, own, util, writer
from tubekarigar.jobs import Job
from tubekarigar.server import create_app

H = {"X-TubeKarigar": "1"}
SCRIPT = {"title": "Rivers", "language": "en", "check_claims": [f"Claim {n}" for n in range(9)], "sources": [{"title": "River", "page": "https://en.wikipedia.org/wiki/River"}],
          "scenes": [{"say": f"This is sentence number {n}.", "key": "Rivers" if n == 0 else "", "search": ["river"] if n % 2 else [], "spare": ["River"]} for n in range(70)]}


class Desk:
    """Takes the job like the worker does, and makes it when the test asks for it."""
    def __init__(self):
        self.jobs = []

    def submit(self, job):
        self.jobs.append(job)

    def work(self):
        job = Job.load(self.jobs.pop().id)
        job.update(status="running")
        maker.make(job, lambda: None)
        job.update(status="review")
        return job


def first(show="photos", fmt="short", **b):
    job = maker.new_video(fmt, "en-US-AvaNeural", "words", {**maker.words_options({"text": WORDS["en"], "title": "River", **b}, "en"), **maker.look_options({"show": show}), "own": own.chosen(b.get("own"))})
    maker.make(job, lambda: None)
    job.update(status="review")
    return job


def test_the_other_shape_has_the_same_words_and_pictures(fake, quick):  # noqa: F811
    desk, a = Desk(), first()
    b = maker.version(desk, a, {"format": "long"})
    assert b.state["status"] == "queued" and b.state["options"]["of"] == a.id and b.state["title"] == a.state["title"]
    b = desk.work()
    old, new = (util.read_json(j.dir / "script.json") for j in (a, b))
    assert new["scenes"] == old["scenes"] and b.state["format"] == "long" and a.state["format"] == "short"
    assert all(c["ok"] for c in util.read_json(b.dir / "checks.json")) and util.probe(b.dir / "final.mp4")["video"]["width"] == 1920
    assert (a.dir / "final.mp4").exists()


def test_another_language_keeps_the_pictures(fake, quick):  # noqa: F811
    from tubekarigar import config
    config.save_keys("gemini", {"key": fakes.GOOD["gemini"]}, {"state": "works", "text": ""})
    desk, a = Desk(), first()
    maker.version(desk, a, {"voice": "es-MX-DaliaNeural"})
    b = desk.work()
    old, new = (util.read_json(j.dir / "script.json") for j in (a, b))
    hello = languages.get("es").hello
    assert [s["search"] for s in new["scenes"]] == [s["search"] for s in old["scenes"]] and all(hello in s["say"] for s in new["scenes"])
    assert (b.state["title"], b.state["language"], new["writer"]) == (hello[:60], "es", old["writer"] or new["writer"]) and new["writer"]
    assert all(c["ok"] for c in util.read_json(b.dir / "checks.json")) and util.read_json(b.dir / "voice.json")["language"] == "es"


def test_a_long_script_is_translated_part_by_part_and_never_twice(fake, tmp_path):
    from tubekarigar import config
    config.save_keys("gemini", {"key": fakes.GOOD["gemini"]}, {"state": "works", "text": ""})
    seen = []
    fake.answer = lambda prompt: (seen.append(prompt), fakes.written(prompt))[1]
    out = writer.translate(SCRIPT, "bn", True, keep=tmp_path)
    assert len(out["scenes"]) == 70 and len(seen) == 3 and [("exactly 30" in p, "exactly 10" in p) for p in seen] == [(True, False), (True, False), (False, True)]
    assert [s["search"] for s in out["scenes"][:3]] == [["harbour", "sail"], ["river"], ["harbour", "sail"]] and out["scenes"][0]["spare"] == ["River"] and out["sources"] == SCRIPT["sources"]
    assert out["scenes"][0]["key"] and not out["scenes"][1]["key"] and languages.get("bn").hello in seen[1]  # it knows what was said just before
    assert writer.translate(SCRIPT, "bn", True, keep=tmp_path) == out and len(seen) == 3
    assert not writer.translate(SCRIPT, "bn", False, keep=tmp_path)["scenes"][0]["search"]  # your own files fill these scenes


def test_a_translation_with_a_missing_part_is_never_used(fake):
    from tubekarigar import config
    config.save_keys("gemini", {"key": fakes.GOOD["gemini"]}, {"state": "works", "text": ""})
    fake.answer = lambda prompt: fakes.written(prompt.replace("exactly 30", "exactly 29"))
    with pytest.raises(util.Problem):
        writer.translate(SCRIPT, "es", True)


@pytest.fixture
def web(fake, monkeypatch):
    app = create_app()
    app.testing = False
    return app.test_client()


def post(web, path, code, **b):
    r = web.post(path, json=b, headers=H)
    assert r.status_code == code, r.get_json()
    return r.get_json()


def test_your_own_chat_can_translate_it(web, monkeypatch):
    desk = Desk()
    a = maker.new_video("short", "en-US-AvaNeural", "words", {**maker.words_options({"text": WORDS["en"], "title": "River"}, "en"), **maker.look_options({})})
    assert "not finished" in post(web, f"/api/jobs/{a.id}/translation", 400, voice="es-MX-DaliaNeural")["error"]
    assert "not finished" in post(web, f"/api/jobs/{a.id}/version", 400, format="long")["error"]
    util.write_json(a.dir / "script.json", {**maker.own_words(a.state["options"], "en", lambda: None), "language": "en"})
    a.update(status="review")
    request = post(web, f"/api/jobs/{a.id}/translation", 200, voice="es-MX-DaliaNeural")["request"]
    assert "Tell this narration again in Spanish." in request and "The boats leave at dawn." in request and "one code block" in request
    for answer, says in ((request, "request itself"), ("Of course!", "not the whole answer"), (fakes.written(request.replace("exactly 3", "exactly 2")), "not the whole answer"),
                         (fakes.written(request.replace("in Spanish.", "in Bangla.")), "not in Spanish"), ("", "free writing key")):
        assert says in post(web, f"/api/jobs/{a.id}/version", 400, voice="es-MX-DaliaNeural", answer=answer)["error"]
    assert "other shape or another language" in post(web, f"/api/jobs/{a.id}/version", 400, format="short")["error"]
    assert post(web, f"/api/jobs/{a.id}/version", 400, format="square")["error"] and post(web, f"/api/jobs/{a.id}/version", 400, voice="nobody")["error"]
    b = maker.version(desk, a, {"voice": "es-MX-DaliaNeural", "answer": fakes.written(request)})
    script = util.read_json(b.dir / "original.json")
    assert script["language"] == b.state["language"] == "es" and script["writer"] == "your own chat" and len(script["scenes"]) == 3
    assert "already being made" in post(web, f"/api/jobs/{a.id}/version", 400, format="long")["error"]


def test_a_very_long_video_is_too_much_for_a_chat():
    with pytest.raises(util.Problem, match="too long for one answer"):
        writer.translation_for_chat({**SCRIPT, "scenes": SCRIPT["scenes"] * 6}, "es")
    assert json.dumps(SCRIPT["scenes"][3]["say"]) in writer.translation_for_chat(SCRIPT, "es")
