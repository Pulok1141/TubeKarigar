"""Connecting a channel and uploading to it, against a small Google on this computer."""
import json
import os
import time
from datetime import datetime, timedelta, timezone

import pytest
import requests

import fake_google
import fakes
from tubekarigar import config, services, util, youtube
from tubekarigar.jobs import Job
from tubekarigar.server import create_app
from tubekarigar.util import Problem

H = {"X-TubeKarigar": "1"}
PIECE = 256 * 1024
ANSWERS = {"title": "A river", "description": "Water.", "tags": "river, old boat", "category": "27", "kids": False, "synthetic": False, "privacy": "private", "captions": True, "thumbnail": True}


@pytest.fixture
def google(fake, monkeypatch):
    g = fake_google.Google()
    g.install(services.BASE)
    monkeypatch.setattr(youtube, "rest", lambda s: None)
    monkeypatch.setattr(youtube, "CHUNK", PIECE)
    youtube._token.update({"for": "", "value": "", "until": 0.0})
    youtube.sign_in.state = {"status": "idle", "error": "", "url": ""}
    config.save_keys("youtube", {"client_id": fakes.GOOD["client_id"], "client_secret": fakes.GOOD["client_secret"]}, {"state": "works"})
    yield g
    youtube.sign_in.turn += 1
    g.close()


@pytest.fixture
def web(google):
    app = create_app()
    app.testing = False
    client = app.test_client()
    client.publisher = app.extensions["publisher"]
    yield client
    client.publisher.stop()


def film(fmt="long", language="en", size=3 * PIECE + 1000, pieces=6, seconds=15) -> Job:
    """A finished video, without making one."""
    job = Job.create("The river & its <boats>", language, fmt, "words", {"text": "x", "show": "photos", "look": "photo"})
    d = job.dir
    (d / "pictures").mkdir()
    (d / "pictures" / "a.jpg").write_bytes(fakes.picture(3, 900, 600))
    (d / "final.mp4").write_bytes(os.urandom(size))
    (d / "captions.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nনদী River\n", "utf-8")
    (d / "credits.txt").write_text("Pictures:\n“Boat” by Ann (CC BY 4.0) https://example.org/1\n", "utf-8")
    shot = {"file": "pictures/a.jpg", "small": "pictures/a_s.jpg", "medium": "pictures/a_m.jpg", "start": 0, "end": 90, "size": [900, 600],
            "picture": {"id": "c:1", "title": "Boat", "author": "Ann", "licence": "CC BY 4.0", "licence_url": "", "page": "https://example.org/1", "source": "x"}}
    util.write_json(d / "script.json", {"title": "The river", "scenes": [{"say": f"This is part {i}.", "key": f"Part {i}", "search": ["old boat", f"thing {i}"]} for i in range(pieces)]})
    util.write_json(d / "voice.json", {"duration": pieces * seconds, "scenes": [{"start": i * float(seconds), "words": []} for i in range(pieces)]})
    util.write_json(d / "pictures.json", {"shots": [shot], "drawn": 0, "ai": 0, "trouble": {}})
    util.write_json(d / "checks.json", [])
    job.update(status="review", finished=1.0)
    return job


def connect(web) -> requests.Response:
    url = web.post("/api/youtube/connect", json={}, headers=H).json["url"]
    return requests.get(url, timeout=10)


def until(test, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if x := test():
            return x
        time.sleep(0.02)
    raise AssertionError("that took too long")


def sent(web, job, **answers) -> dict:
    """Approve, and wait for the end."""
    r = web.post(f"/api/jobs/{job.id}/upload", json={**ANSWERS, **answers}, headers=H)
    assert r.status_code == 200, r.json
    return finish(web, job)


def finish(web, job) -> dict:
    if not web.publisher.thread.is_alive():
        web.publisher.start()
    until(lambda: youtube.state(job.dir)["status"] not in youtube.ACTIVE and not web.publisher.busy(job.id))
    return youtube.state(job.dir)


# ---------------------------------------------------------------- the sign-in

def test_the_channel_is_connected_and_its_secret_never_shows(web, google, data):
    page = connect(web)
    assert page.status_code == 200 and "River Stories is connected" in page.text
    s = web.get("/api/state")
    assert s.json["channel"]["name"] == "River Stories" and not s.json["channel"]["again"]
    key = config.keys("youtube_account")["refresh"]
    assert key.startswith("secret-refresh-key") and key not in (data / "config.json").read_text("utf-8") and key not in s.text and "pass-for" not in s.text
    assert util.redact(f"it was {key}") == "it was [hidden]"


@pytest.mark.parametrize("how, says", [("no", "did not give permission"), ("scope", "not ticked"), ("nobody", "no YouTube channel"), ("off", "not turned on"), ("closed", "suspended")])
def test_a_sign_in_that_goes_wrong_says_why_and_connects_nothing(web, google, how, says):
    if how == "no":
        google.say_no = True
    elif how == "scope":
        google.scope = "openid"
    elif how == "nobody":
        google.channel = ""
    else:
        google.refuse["channels"] = (403, {"off": "accessNotConfigured", "closed": "channelSuspended"}[how])
    page = connect(web)
    assert says in page.text and youtube.account() is None and not config.keys("youtube_account")
    assert says in web.get("/api/state").json["sign_in"]["error"]


def test_only_the_answer_to_this_very_question_counts(web, google):
    url = web.post("/api/youtube/connect", json={}, headers=H).json["url"]
    back = requests.utils.unquote(url.split("redirect_uri=")[1].split("&")[0])
    for bad in ("", "?code=x", "?code=x&state=guess", "favicon.ico"):
        assert requests.get(f"{back}/{bad}", timeout=5).status_code == 404
    assert youtube.sign_in.state["status"] == "waiting" and youtube.account() is None
    assert "connected" in requests.get(url, timeout=10).text


def test_the_day_the_sign_in_ends_is_known_when_google_tells_it(web, google):
    google.lifetime = 604799
    connect(web)
    assert abs(youtube.account()["ends"] - time.time() - 604799) < 20


def test_disconnecting_tells_google_and_forgets_everything(web, google):
    connect(web)
    key = config.keys("youtube_account")["refresh"]
    assert web.delete("/api/youtube", headers=H).status_code == 200
    assert google.revoked == [key] and youtube.account() is None and not config.keys("youtube_account")


def test_another_google_file_disconnects_the_channel_of_the_old_one(web, google, monkeypatch):
    connect(web)
    monkeypatch.setitem(fakes.GOOD, "client_secret", "good-client-secret")
    file = json.dumps({"installed": {"client_id": "another.apps", "client_secret": "good-client-secret"}})
    web.post("/api/keys/youtube", json={"client_file": file}, headers=H)
    assert youtube.account() is None


# ---------------------------------------------------------------- the upload

def test_a_whole_upload(web, google):
    connect(web)
    job = film()
    s = sent(web, job, title="Rivers <3", tags="river, old boat, river,  ")
    v = google.videos[s["video"]]
    assert s["status"] == "done" and v["file"] == (job.dir / "final.mp4").read_bytes()
    assert v["meta"]["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False}
    assert v["meta"]["snippet"] == {"title": "Rivers ‹3", "description": "Water.", "tags": ["river", "old boat"], "categoryId": "27", "defaultLanguage": "en", "defaultAudioLanguage": "en"}
    assert "নদী River" in google.captions[s["video"]][1] and google.captions[s["video"]][0]["language"] == "en" and s["video"] in google.thumbnails
    assert s["seen"]["upload"] == "processed" and s["seen"]["privacy"] == "private" and s["extras"] == {"captions": "done", "thumbnail": "done"}
    assert [p[0].split("/")[0] for p in google.pieces] == ["bytes 0-262143", "bytes 262144-524287", "bytes 524288-786431", "bytes 786432-787431"]
    page = web.get(f"/api/jobs/{job.id}").json["upload"]
    assert page["url"] == f"https://youtu.be/{s['video']}" and "session" not in page


@pytest.mark.parametrize("trouble", [["503"], ["", "drop before"], ["", "drop"], ["half"], ["", "", "500", "503", "drop"], ["signed out"], ["429", "", "half", "drop before"], ["", "", "", "drop"], ["", "expire"]])
def test_every_kind_of_break_still_gives_one_whole_video(web, google, trouble):
    connect(web)
    google.trouble = list(trouble)
    job = film()
    s = sent(web, job)
    assert s["status"] == "done", s
    assert len(google.videos) == 1 and google.videos[s["video"]]["file"] == (job.dir / "final.mp4").read_bytes()


def test_an_answer_lost_for_good_is_never_guessed(web, google):
    """The last piece arrived, the answer did not, and the session is gone: only the owner can look."""
    connect(web)
    google.trouble = ["", "", "", "drop and expire"]
    job = film()
    s = sent(web, job)
    assert s["status"] == "failed" and s["unsure"] and "Look in YouTube Studio" in s["error"] and len(google.videos) == 1
    for path, body in (("", ANSWERS), ("/continue", {})):
        r = web.post(f"/api/jobs/{job.id}/upload{path}", json=body, headers=H)
        assert r.status_code == 400 and "Look in YouTube Studio" in r.json["error"]
    assert sent(web, job, sure=True)["status"] == "done" and len(google.videos) == 2


def test_closing_the_app_only_pauses_an_upload(web, google, monkeypatch):
    connect(web)
    job, first = film(size=6 * PIECE), web.publisher
    put = youtube._put
    monkeypatch.setattr(youtube, "_put", lambda *a: (setattr(first, "_end", len(google.pieces) >= 2), put(*a))[1])
    web.post(f"/api/jobs/{job.id}/upload", json=ANSWERS, headers=H)
    first.start()
    first.thread.join(10)
    s = youtube.state(job.dir)
    assert s["status"] == "sending" and 0 < s["sent"] < s["total"] and google.url not in json.dumps(s)  # the address of the session is encrypted
    monkeypatch.setattr(youtube, "_put", put)
    second = youtube.Publisher()
    second.start()
    until(lambda: youtube.state(job.dir)["status"] == "done")
    second.stop()
    assert len(google.sessions) == 1 and len(google.videos) == 1
    assert google.pieces[3][0] == f"bytes */{6 * PIECE}" and google.pieces[4][0].startswith(f"bytes {3 * PIECE}-")


def test_stop_and_continue_goes_on_where_it_stopped(web, google, monkeypatch):
    connect(web)
    job, put = film(size=6 * PIECE), youtube._put
    monkeypatch.setattr(youtube, "_put", lambda *a: (web.publisher.cancel(job.id) if len(google.pieces) == 1 else None, put(*a))[1])
    s = sent(web, job)
    assert s["status"] == "stopped" and s["sent"] == 2 * PIECE and not google.videos
    monkeypatch.setattr(youtube, "_put", put)
    web.post(f"/api/jobs/{job.id}/upload/continue", json={}, headers=H)
    assert finish(web, job)["status"] == "done" and len(google.sessions) == 1


def test_a_sign_in_that_ran_out_is_explained_and_the_upload_goes_on_after_it(web, google):
    connect(web)
    job = film()
    google.keys.clear()
    google.trouble = ["", "signed out"]
    s = sent(web, job)
    assert s["status"] == "failed" and "sign in again" in s["error"] and youtube.account()["again"]
    connect(web)  # and nothing else: what you approved goes on by itself
    until(lambda: youtube.state(job.dir)["status"] == "done")
    assert not youtube.account()["again"] and len(google.sessions) == 1 and len(google.videos) == 1


def test_an_upload_never_moves_to_another_channel_by_itself(web, google):
    connect(web)
    job = film()
    google.keys.clear()
    google.trouble = ["", "signed out"]
    assert sent(web, job)["signin"]
    google.channel, google.channel_id = "My other channel", "UC456"
    connect(web)
    s = until(lambda: (x := youtube.state(job.dir)) and not x["signin"] and x)
    assert s["status"] == "failed" and "approved this for the channel “River Stories”" in s["error"] and "My other channel" in s["error"]
    r = web.post(f"/api/jobs/{job.id}/upload/continue", json={}, headers=H)
    assert r.status_code == 400 and "River Stories" in r.json["error"] and not google.videos
    s = sent(web, job)  # approved again, now for the other one, from the first byte
    assert s["status"] == "done" and s["channel"] == "My other channel" and len(google.sessions) == 2 and len(google.videos) == 1


def test_a_waiting_upload_stops_when_the_channel_changes(web, google):
    connect(web)
    job = film()
    web.post(f"/api/jobs/{job.id}/upload", json=ANSWERS, headers=H)  # approved, and the app closes
    google.channel, google.channel_id = "My other channel", "UC456"
    connect(web)
    s = finish(web, job)
    assert s["status"] == "failed" and "River Stories" in s["error"] and not google.videos


def test_new_pictures_need_new_credits_and_a_new_approval(web, google):
    connect(web)
    job = film()
    google.refuse["videos"] = (403, "quotaExceeded")
    assert sent(web, job, title="My own title", description="Mine. “Boat” by Ann")["status"] == "failed"
    google.refuse.clear()
    web.application.extensions["worker"].submit = lambda job: None  # the film itself is made elsewhere
    assert web.post(f"/api/jobs/{job.id}/retry", json={"again": "pictures"}, headers=H).status_code == 200
    (job.dir / "credits.txt").write_text("Pictures:\n“Lake” by Bob (CC BY 4.0) https://example.org/2\n", "utf-8")
    job.update(status="review", finished=2.0)
    r = web.post(f"/api/jobs/{job.id}/upload/continue", json={}, headers=H)
    assert r.status_code == 400 and "nothing to continue" in r.json["error"]
    a = web.get(f"/api/jobs/{job.id}/upload").json["answers"]
    assert "by Bob" in a["description"] and "by Ann" not in a["description"] and a["title"] == "My own title"
    s = sent(web, job, **{k: a[k] for k in ("title", "description")})
    assert s["status"] == "done" and "by Bob" in google.videos[s["video"]]["meta"]["snippet"]["description"]


@pytest.mark.parametrize("why, says", [("quotaExceeded", "daily limit"), ("uploadLimitExceeded", "tomorrow")])
def test_limits_are_named_and_the_upload_can_go_on_later(web, google, why, says):
    connect(web)
    job = film()
    google.trouble = ["", why]
    s = sent(web, job)
    assert s["status"] == "failed" and says in s["error"]
    web.post(f"/api/jobs/{job.id}/upload/continue", json={}, headers=H)
    assert finish(web, job)["status"] == "done" and len(google.videos) == 1


@pytest.mark.parametrize("why, says", [("invalidTitle", "title"), ("invalidDescription", "description"), ("youtubeSignupRequired", "no YouTube channel"), ("accessNotConfigured", "not turned on"), ("somethingNew", "somethingNew")])
def test_a_refusal_before_the_upload_is_explained(web, google, why, says):
    connect(web)
    google.refuse["videos"] = (400, why)
    s = sent(web, film())
    assert s["status"] == "failed" and says in s["error"] and not google.videos


def test_no_internet_ends_with_a_clear_word(web, google, monkeypatch):
    connect(web)
    monkeypatch.setitem(services.BASE, "youtube_upload", "http://127.0.0.1:9")
    s = sent(web, film())
    assert s["status"] == "failed" and "internet" in s["error"]


def test_a_language_youtube_does_not_know_does_not_stop_the_video(web, google):
    connect(web)
    s = sent(web, film(language="iu"))
    assert s["status"] == "done" and "defaultLanguage" in google.metas[0]["snippet"] and "defaultLanguage" not in google.metas[1]["snippet"]


def test_a_thumbnail_that_is_refused_does_not_spoil_the_upload(web, google):
    connect(web)
    google.refuse["thumbnails"], google.refuse["captions"] = (403, "forbidden"), (400, "invalidMetadata")
    job = film()
    s = sent(web, job)
    assert s["status"] == "done" and "phone number" in s["extras"]["thumbnail"] and "by hand" in s["extras"]["captions"]
    google.refuse.clear()
    web.post(f"/api/jobs/{job.id}/upload/continue", json={}, headers=H)
    s = finish(web, job)
    assert s["extras"] == {"captions": "done", "thumbnail": "done"} and len(google.videos) == 1


def test_a_video_over_15_minutes_says_beforehand_what_youtube_asks_for(web, google):
    connect(web)
    for minutes, warned in ((14, False), (15, True), (40, True)):
        job = film(pieces=minutes, seconds=60)
        assert ("youtube.com/verify" in web.get(f"/api/jobs/{job.id}/upload").json["long"]) == warned
    google.uploaded, google.rejected = "rejected", "length"
    s = sent(web, job)
    assert s["seen"]["upload"] == "rejected" and "over 15 minutes" in s["seen"]["why"] and "youtube.com/verify" in s["seen"]["why"]


def test_a_reason_the_app_does_not_know_is_shown_as_youtube_says_it(web, google):
    connect(web)
    google.uploaded, google.rejected = "rejected", "trademark"
    assert sent(web, film())["seen"]["why"] == "trademark"


def test_a_short_gets_its_thumbnail_too(web, google):
    connect(web)
    s = sent(web, film("short"))
    assert s["extras"]["thumbnail"] == "done" and util.probe(film("short").dir / "pictures/a.jpg")["video"]["width"] == 900


def test_the_same_video_is_never_sent_twice(web, google):
    connect(web)
    job = film()
    sent(web, job)
    r = web.post(f"/api/jobs/{job.id}/upload", json=ANSWERS, headers=H)
    assert r.status_code == 400 and "already on YouTube" in r.json["error"]
    r = web.post(f"/api/jobs/{job.id}/retry", json={"again": "pictures"}, headers=H)
    assert r.status_code == 400 and "on YouTube already" in r.json["error"]
    web.post(f"/api/jobs/{job.id}/upload/continue", json={}, headers=H)
    finish(web, job)
    assert len(google.videos) == 1


def test_made_public_afterwards_keeps_the_other_answers(web, google):
    connect(web)
    job = film()
    s = sent(web, job, kids=True, synthetic=True)
    r = web.post(f"/api/jobs/{job.id}/upload/privacy", json={"privacy": "public"}, headers=H).json["upload"]
    assert r["seen"]["privacy"] == "public" and google.videos[s["video"]]["meta"]["status"] == {"privacyStatus": "public", "selfDeclaredMadeForKids": True, "containsSyntheticMedia": True}
    google.videos.clear()
    assert web.post(f"/api/jobs/{job.id}/upload/look", json={}, headers=H).json["upload"]["seen"]["upload"] == "gone"


def test_nothing_goes_up_without_a_channel_or_an_approval(web, google):
    job = film()
    r = web.post(f"/api/jobs/{job.id}/upload", json=ANSWERS, headers=H)
    assert r.status_code == 400 and "Connect" in r.json["error"]
    connect(web)
    web.publisher.start()
    time.sleep(0.2)
    assert not youtube.state(job.dir) and not google.metas
    job.update(status="running")
    assert web.post(f"/api/jobs/{job.id}/upload", json=ANSWERS, headers=H).status_code == 400
    assert web.post(f"/api/jobs/{job.id}/upload", json=ANSWERS).status_code == 403


# ---------------------------------------------------------------- the answers of the form

@pytest.mark.parametrize("wrong, says", [({"kids": None}, "made for children"), ({"title": " "}, "title"), ({"title": "x" * 101}, "100"), ({"description": "x" * 5001}, "5,000"),
                                          ({"tags": ", ".join(f"tag number {i}" for i in range(60))}, "500"), ({"category": "99"}, "category"), ({"privacy": "everyone"}, "who may watch"),
                                          ({"privacy": "later", "publish_at": "soon"}, "day and time"), ({"privacy": "later", "publish_at": "2020-01-01T00:00:00Z"}, "15 minutes")])
def test_answers_are_checked_before_anything_is_sent(wrong, says):
    with pytest.raises(Problem, match=says):
        youtube.checked({**ANSWERS, **wrong})


def test_a_publishing_time_stays_private_until_then():
    at = datetime.now(timezone(timedelta(hours=6))) + timedelta(days=1)
    d = youtube.checked({**ANSWERS, "privacy": "later", "publish_at": at.isoformat()})
    s = youtube._resource(d, "bn")["status"]
    assert s["privacyStatus"] == "private" and s["publishAt"] == at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_the_form_starts_with_everything_filled_in_but_the_two_answers_only_you_can_give(web, google):
    job = film()
    d = web.get(f"/api/jobs/{job.id}/upload").json
    a = d["answers"]
    assert a["title"] == "The river & its ‹boats›" and a["privacy"] == "private" and a["kids"] is None and a["tags"][0] == "old boat"
    assert "This is part 0." in a["description"] and "0:00 Part 0\n0:15 Part 1" in a["description"] and "by Ann (CC BY 4.0) https://example.org/1" in a["description"]
    assert web.get(f"/media/{job.id}/thumbnail.jpg").status_code == 200


@pytest.mark.parametrize("pieces, seconds, fmt, want", [(6, 15, "long", 6), (6, 15, "short", 0), (2, 40, "long", 0), (8, 5, "long", 4)])
def test_chapters_follow_youtubes_rules(data, pieces, seconds, fmt, want):
    d = film(fmt, pieces=pieces, seconds=seconds).dir
    lines = youtube.chapters(util.read_json(d / "script.json"), util.read_json(d / "voice.json"), fmt).splitlines()
    assert len(lines) == want and (not lines or lines[0].startswith("0:00 "))


def test_hundreds_of_photos_still_fit_into_the_description(data):
    job = film()
    p = util.read_json(job.dir / "pictures.json")
    one = p["shots"][0]
    for many, cut in ((40, False), (90, False), (900, True)):
        shots = [{**one, "picture": {**one["picture"], "title": f"A long name for picture number {i} of the river", "author": f"Author {i % 9}", "page": f"https://example.org/{i}"}} for i in range(many)]
        util.write_json(job.dir / "pictures.json", {**p, "shots": shots})
        from tubekarigar.pictures import credits
        (job.dir / "credits.txt").write_text(credits(shots), "utf-8")
        a = youtube.suggested(job)
        assert len(a["description"]) <= 5000 and a["cut"] == cut and "Author 0 (CC BY 4.0)" in a["description"].replace("by ", "")
        assert cut or a["description"].count("https://example.org/") == many


def test_ai_pictures_that_look_real_preset_the_answer_about_altered_content(data):
    job = film()
    util.write_json(job.dir / "pictures.json", {**util.read_json(job.dir / "pictures.json"), "ai": 3})
    assert youtube.suggested(job)["synthetic"]
    job.update(options={"look": "film"})
    assert youtube.suggested(job)["synthetic"]
    job.update(options={"look": "anime"})
    assert not youtube.suggested(job)["synthetic"]


# ---------------------------------------------------------------- the thumbnail

@pytest.mark.parametrize("language, title", [("en", "How rivers shape the land"), ("bn", "নদীর পাড়ের গ্রাম"), ("ar", "كيف تشكل الأنهار الأرض"), ("ja", "川はどうやって生まれるのか"), ("th", "แม่น้ำเกิดขึ้นได้อย่างไร"), ("en", "x" * 100), ("en", "word " * 20)])
@pytest.mark.parametrize("fmt", ["long", "short"])
def test_words_on_a_thumbnail_always_fit(data, language, title, fmt):
    from tubekarigar import thumb
    from tubekarigar.captions import Look
    from tubekarigar.text import split_words
    look = Look(language, title)
    lines, em = thumb.fit(split_words(title, language), look, fmt)
    assert max(look.wide(x, em) for x in lines) <= thumb.SIZE[fmt][0] * 0.87 and em >= (20 if " " in title or language != "en" else 17)
    assert "".join("".join(x) for x in lines).replace(" ", "") == title.replace(" ", "")


def test_a_thumbnail_can_be_changed(web, google):
    job = film()
    for style in ("bold", "band", "clean"):
        r = web.post(f"/api/jobs/{job.id}/thumbnail", json={"text": "Look at this", "shot": 0, "style": style}, headers=H)
        assert r.json["thumbnail"]["style"] == style and util.probe(job.dir / "thumbnail.jpg")["video"]["width"] == 1280
    assert web.post(f"/api/jobs/{job.id}/thumbnail", json={"text": "x", "shot": 7}, headers=H).status_code == 400
    assert web.post(f"/api/jobs/{job.id}/thumbnail", json={"text": "x", "shot": 0, "style": "../x"}, headers=H).status_code == 400
