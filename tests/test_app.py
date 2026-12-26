import json
import logging
import re
import time

import pytest

import fakes
from tubekarigar import config, jobs, net, protect, services, util, voice
from tubekarigar.server import create_app

H = {"X-TubeKarigar": "1"}
OK = {"gemini": {"key": fakes.GOOD["gemini"]}, "groq": {"key": fakes.GOOD["groq"]}, "openrouter": {"key": fakes.GOOD["openrouter"]},
      "cloudflare": {"account_id": fakes.GOOD["account"], "token": fakes.GOOD["cloudflare"]}, "pixabay": {"key": fakes.GOOD["pixabay"]}, "pexels": {"key": fakes.GOOD["pexels"]},
      "telegram": {"token": fakes.GOOD["telegram"]}, "youtube": {"client_file": json.dumps({"installed": {"client_id": fakes.GOOD["client_id"], "client_secret": fakes.GOOD["client_secret"]}})}}
WRONG = {k: {f: (json.dumps({"installed": {"client_id": "x.apps", "client_secret": "wrong-secret"}}) if f == "client_file" else fakes.GOOD["account"] if f == "account_id" else
             "987654321:wrong-telegram-token-000000" if k == "telegram" else "wrong-key-000000") for f in v} for k, v in OK.items()}


@pytest.fixture
def web(fake):
    app = create_app()
    app.testing = False
    return app.test_client()


# ---------------------------------------------------------------- keys

@pytest.mark.parametrize("sid", list(OK))
def test_a_good_key_is_tested_saved_and_encrypted(web, data, sid):
    r = web.post(f"/api/keys/{sid}", json=OK[sid], headers=H)
    assert r.json["saved"] and r.json["state"] == "works", r.json
    stored = (data / "config.json").read_text("utf-8")
    secrets = [v for k, v in config.keys(sid).items()]
    assert secrets and not any(s in stored for s in secrets)
    assert not any(s in web.get("/api/state").text for s in secrets)


@pytest.mark.parametrize("sid", list(OK))
def test_a_wrong_key_is_refused_and_never_replaces_a_good_one(web, sid):
    web.post(f"/api/keys/{sid}", json=OK[sid], headers=H)
    before = config.keys(sid)
    r = web.post(f"/api/keys/{sid}", json=WRONG[sid], headers=H)
    assert not r.json["saved"] and r.json["state"] == "bad_key", r.json
    assert config.keys(sid) == before


@pytest.mark.parametrize("sid", list(OK))
@pytest.mark.parametrize("mode, state", [(429, "limit"), (503, "unknown"), ("html", "unknown")])
def test_trouble_at_a_service_is_not_called_a_bad_key(web, fake, sid, mode, state):
    fake.mode["google_oauth" if sid == "youtube" else sid] = mode
    r = web.post(f"/api/keys/{sid}", json=OK[sid], headers=H)
    assert r.json["state"] == state and r.json["saved"], r.json


def test_no_internet_keeps_the_key_and_says_so(web, monkeypatch):
    monkeypatch.setitem(services.BASE, "groq", "http://127.0.0.1:9")
    r = web.post("/api/keys/groq", json=OK["groq"], headers=H)
    assert r.json["saved"] and r.json["state"] == "offline"


@pytest.mark.parametrize("bad", [{}, {"key": ""}, {"key": "two words"}, {"key": "a" * 501}, {"key": "কী-১২৩৪৫৬"}, {"key": None}, {"key": "abc\ndef"}])
def test_a_key_that_cannot_be_right_is_explained(web, fake, bad):
    r = web.post("/api/keys/gemini", json=bad, headers=H)
    assert r.status_code == 400 and r.json["error"] and not fake.hits


@pytest.mark.parametrize("text, says", [("not json", "not the file"), ('{"web":{"client_id":"a","client_secret":"b"}}', "Desktop app"), ("[]", "no desktop"), ('{"installed":{}}', "no desktop")])
def test_the_wrong_google_file_is_explained(web, text, says):
    r = web.post("/api/keys/youtube", json={"client_file": text}, headers=H)
    assert r.status_code == 400 and says in r.json["error"]


def test_a_key_can_be_tested_again_and_removed(web):
    web.post("/api/keys/groq", json=OK["groq"], headers=H)
    assert web.post("/api/keys/groq/test", json={}, headers=H).json["state"] == "works"
    assert web.delete("/api/keys/groq", headers=H).json["ok"] and not config.keys("groq")
    assert web.post("/api/keys/groq/test", json={}, headers=H).status_code == 400


def test_keys_never_reach_the_log(web, fake, data, monkeypatch):
    out = []

    class Keep(logging.Handler):
        def emit(self, record):
            out.append(self.format(record))
    h = Keep()
    h.setFormatter(util.RedactingFormatter("%(message)s"))
    util.log.addHandler(h)
    util.log.setLevel(logging.DEBUG)
    try:
        monkeypatch.setitem(services.BASE, "pixabay", "http://127.0.0.1:9")
        monkeypatch.setitem(services.BASE, "telegram", "http://127.0.0.1:9")
        for s in ("pixabay", "telegram"):
            assert fakes.GOOD[s] not in web.post(f"/api/keys/{s}", json=OK[s], headers=H).text
        try:
            services.call("GET", f"http://127.0.0.1:9/bot{fakes.GOOD['telegram']}/x?key={fakes.GOOD['pixabay']}")
        except Exception:
            util.log.exception("failed")
    finally:
        util.log.removeHandler(h)
    text = "\n".join(out)
    assert "failed" in text and fakes.GOOD["telegram"] not in text and fakes.GOOD["pixabay"] not in text


def test_a_config_from_another_pc_asks_for_the_key_again(web, data, monkeypatch):
    web.post("/api/keys/groq", json=OK["groq"], headers=H)
    monkeypatch.setattr(config, "unprotect", lambda v: None)
    assert config.keys("groq") == {} and config.load()["tests"] == {}
    assert protect.unprotect("dpapi:%%%") is None


# ---------------------------------------------------------------- safety of the page

@pytest.mark.parametrize("host, code", [("127.0.0.1:8765", 200), ("localhost:8765", 200), ("evil.example", 403), ("127.0.0.1.evil.example:8765", 403), ("192.168.1.5:8765", 403)])
def test_only_this_computer_is_answered(web, host, code):
    assert web.get("/api/state", headers={"Host": host}).status_code == code


CHANGES = ["/api/keys/groq", "/api/keys/groq/test", "/api/settings", "/api/videos", "/api/jobs/20260101-000000-aaaa/retry", "/api/jobs/20260101-000000-aaaa/stop",
           "/api/jobs/20260101-000000-aaaa/folder", "/api/voices/offline", "/api/clean", "/api/script", "/api/own", "/api/chat/request", "/api/chat/answer", "/api/voices/en-US-AvaNeural/sample",
           "/api/youtube", "/api/youtube/connect", "/api/jobs/20260101-000000-aaaa/upload", "/api/jobs/20260101-000000-aaaa/upload/stop", "/api/jobs/20260101-000000-aaaa/thumbnail", "/api/telegram", "/api/telegram/pair",
           "/api/jobs/20260101-000000-aaaa/version", "/api/jobs/20260101-000000-aaaa/translation"]


@pytest.mark.parametrize("path", CHANGES)
def test_changes_need_the_custom_header_and_the_right_origin(web, path):
    assert web.post(path, json={}).status_code == 403
    assert web.post(path, json={}, headers={**H, "Origin": "http://evil.example"}).status_code == 403


def test_every_changing_address_is_covered_above(web):
    rules = {r.rule for r in web.application.url_map.iter_rules() if r.methods & {"POST", "DELETE", "PUT", "PATCH"}}
    assert len(rules) == len(CHANGES)


@pytest.mark.parametrize("path", ["/media/../../config.json", "/media/20260101-000000-aaaa/job.json", "/media/20260101-000000-aaaa/..%2f..%2fconfig.json", "/media/x/final.mp4",
                                  "/fonts/..%2f..%2frequirements.txt", "/media/20260101-000000-aaaa/pictures/..%2f..%2fx_s.jpg", "/api/jobs/..%2fx", "/nothing"])
def test_other_files_cannot_be_read(web, data, path):
    config.update_settings({"theme": "dark"})
    assert web.get(path).status_code in (403, 404)


def test_settings_accept_only_sensible_values(web):
    assert web.post("/api/settings", json={"creator_name": "  A   B "}, headers=H).json["settings"]["creator_name"] == "A B"
    for bad in ({"creator_name": " "}, {"auto_videos_per_day": 4}, {"auto_videos_per_day": True}, {"voices": {"bn": "x"}}, {"voices": {"bn": "en-US-AvaNeural"}}, {"voices": []}, {"video_language": "xx"}, {"made_with": "yes"}, {"creator_name": ["a"]}, {"keys": {}}, {"theme": "pink"}):
        assert web.post("/api/settings", json=bad, headers=H).status_code == 400


# ---------------------------------------------------------------- jobs and staying strong

def wait(worker, jid, *states, limit=20):
    end = time.time() + limit
    while time.time() < end:
        s = jobs.Job.load(jid).state["status"]
        if s in states:
            return s
        time.sleep(0.02)
    raise AssertionError(f"still {s}")


def test_a_step_runs_again_only_when_its_input_changes(data):
    job, runs = jobs.Job.create("t", "bn", "short", "story"), []

    def work():
        runs.append(1)
        (job.dir / "a").write_text("x")
    assert job.step("voice", [1], ["a"], work) and not job.step("voice", [1], ["a"], work)
    assert job.step("voice", [2], ["a"], work)
    (job.dir / "a").unlink()
    assert job.step("voice", [2], ["a"], work) and len(runs) == 3


def test_a_restart_continues_the_video(data):
    job = jobs.Job.create("t", "bn", "short", "story")
    job.update(status="running")
    made = []
    w = jobs.Worker(lambda j, check: made.append(j.id))
    w.start()
    assert wait(w, job.id, "review") and made == [job.id]
    w.stop()


def test_one_at_a_time_stop_and_failure(data):
    log = []

    def make(job, check):
        log.append(("start", job.id))
        for _ in range(200):
            check()
            time.sleep(0.01)
        log.append(("end", job.id))
    w = jobs.Worker(make)
    w.start()
    a, b = (jobs.Job.create(x, "bn", "short", "story") for x in "ab")
    w.submit(a)
    w.submit(b)
    wait(w, a.id, "running")
    assert jobs.Job.load(b.id).state["status"] == "queued"
    w.cancel(b.id)
    w.cancel(a.id)
    assert wait(w, a.id, "stopped") and wait(w, b.id, "stopped") and log == [("start", a.id)]

    def broken(job, check):
        raise util.Problem("The key good-groq-key-000 failed")
    util.register_secret("good-groq-key-000")
    w.make = broken
    w.submit(a)
    wait(w, a.id, "failed")
    assert jobs.Job.load(a.id).state["error"] == "The key [hidden] failed"
    w.stop()


def test_requests_retry_then_rest_the_service(fake, monkeypatch):
    fake.mode["commons"] = 503
    url = services.BASE["commons"]
    for _ in range(3):
        with pytest.raises(util.Problem):
            net.get("Commons", url)
    assert len(fake.hits) == 9
    with pytest.raises(util.Problem, match="resting"):
        net.get("Commons", url)
    assert len(fake.hits) == 9
    fake.mode["groq"] = 404  # a clear refusal is not repeated
    with pytest.raises(util.Problem, match="refused"):
        net.get("Groq", services.BASE["groq"])
    assert len(fake.hits) == 10


def test_files_are_written_whole(data):
    util.write_json(data / "x.json", {"ক": 1})
    assert util.read_json(data / "x.json") == {"ক": 1} and [p.name for p in data.iterdir()] == ["x.json"]


def test_a_frozen_program_is_stopped():
    t = time.time()
    with pytest.raises(util.Problem, match="longer than"):
        util.run_ffmpeg(["-re", "-f", "lavfi", "-i", "testsrc2=d=30", "-f", "null", "-"], timeout=1)
    assert time.time() - t < 8


def test_no_voice_for_the_language_is_explained():
    with pytest.raises(util.Problem):
        voice.order("xx", "")


def test_side_by_side_keeps_order_and_stops_early():
    ran = []

    def work(i):
        def go():
            ran.append(i)
            time.sleep(0.02 * (5 - i % 5))
            if i == 7:
                raise util.Problem("seven")
            return i
        return go
    assert util.side_by_side([work(i) for i in range(6)], 3) == list(range(6))
    ran.clear()
    with pytest.raises(util.Problem, match="seven"):
        util.side_by_side([work(i) for i in range(5, 60)], 2)
    assert len(ran) < 15
    ran.clear()

    def stop():
        if len(ran) >= 4:
            raise InterruptedError
    with pytest.raises(InterruptedError):
        util.side_by_side([work(i) for i in range(10, 90)], 2, stop)
    assert len(ran) < 15


def test_no_rule_takes_the_red_from_the_main_button(web):
    """White words need their red: a plain “.how .button { background }” once made them white on white."""
    css = web.get("/static/style.css").get_data(as_text=True)
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        for one in re.split(r",(?![^(]*\))", selector):
            if one.strip() == ".reel button":  # the pictures of the film strip: never a main button
                continue
            if " " in one.strip() and re.search(r"(^|\s)(\.button|button)$", one.strip()) and "background" in body:
                raise AssertionError(f"{one.strip()} also paints the main button")


def test_the_word_demo_is_not_shown_anywhere(web):
    from pathlib import Path
    root = Path(util.__file__).parent
    for f in [*root.glob("*.py"), *root.glob("static/*.js"), *root.glob("templates/*.html"), *root.glob("*.json")]:
        assert "demo" not in f.read_text("utf-8").lower(), f.name
