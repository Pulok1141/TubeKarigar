"""Your own photos and videos in a film: kept on this PC, in your order, and never credited to anybody else."""
import io
import os
import time

import pytest

import fakes
from test_video import WORDS, quick  # noqa: F401
from tubekarigar import maker, own, pictures, util
from tubekarigar.server import create_app

H = {"X-TubeKarigar": "1"}
FPS = 30


@pytest.fixture
def web(data):
    return create_app().test_client()


def send(web, body, name="holiday.jpg", film=0, code=200):
    r = web.post(f"/api/own?name={name}&film={film}", data=body, headers=H, content_type="application/octet-stream")
    assert r.status_code == code, r.get_json()
    return r.get_json()


def film(show="photos", own_files=(), marks=True, fmt="short", **b):
    text = WORDS["en"] if marks else "\n\n".join(l for l in WORDS["en"].splitlines() if l and l[0] not in "[#")
    options = {**maker.words_options({"text": text, "title": "River", **b}, "en"), **maker.look_options({"show": show}), "own": own.chosen(list(own_files))}
    job = maker.new_video(fmt, "en-US-AvaNeural", "words", options)
    maker.make(job, lambda: None)
    return job, util.read_json(job.dir / "pictures.json")["shots"]


def test_files_are_kept_and_checked(web):
    photo = fakes.picture(1)
    a = send(web, photo, "my dog.jpg")
    assert a["name"] == "my dog.jpg" and not a["film"] and a == send(web, photo, "my dog.jpg")  # the same file is kept once
    assert (util.DATA / "own" / a["file"]).read_bytes() == photo
    b = send(web, fakes.moving(2), "trip.mp4", 1)
    assert b["film"] and b["file"].endswith(".film") and len(list((util.DATA / "own").iterdir())) == 2


@pytest.mark.parametrize("body, film, says", [
    (b"hello", 0, "not a photo"), (b"#EXTM3U\n#EXTINF:1,\nfile:///C:/secret.mp4\n", 1, "not a video"), (b"ffconcat version 1.0\nfile C:/secret.mp4", 1, "not a video"),
    (b"\xff\xd8\xffbroken", 0, "could not be opened"), (b"\0\0\0\x18ftypmp42broken", 1, "could not be opened"), (b"", 0, "not a photo"), (b"\x89PNG\r\n", 0, "not a photo")])
def test_anything_else_is_refused_and_leaves_nothing_behind(web, body, film, says):
    assert says in send(web, body, "x", film, 400)["error"]
    assert not list((util.DATA / "own").iterdir())


def test_a_file_that_is_too_large_is_refused(web, monkeypatch):
    monkeypatch.setattr(own, "PHOTO", 1000)
    assert "too large" in send(web, io.BytesIO(fakes.picture(1)), "big.jpg", 0, 400)["error"] and not list((util.DATA / "own").iterdir())


@pytest.mark.parametrize("sent", [[{"file": "../config.json"}], [{"file": "a" * 24 + ".jpg"}], [{}], [{"file": None}]])
def test_only_files_that_were_kept_can_be_used(web, sent):
    r = web.post("/api/videos", json={"mode": "words", "format": "short", "voice": "en-US-AvaNeural", "text": "Hello there.", "own": sent}, headers=H)
    assert r.status_code == 400 and "choose them again" in r.get_json()["error"]


def test_own_files_come_first_and_free_photos_follow(fake, web, quick):  # noqa: F811
    files = [send(web, fakes.picture(1), "one.jpg"), send(web, fakes.moving(2), "two.mp4", 1)]
    job, shots = film(own_files=files)
    assert [s["picture"]["title"] for s in shots[:2]] == ["one.jpg", "two.mp4"] and all(s["picture"]["licence"] != pictures.YOURS for s in shots[2:]) and len(shots) > 2
    assert "clip" in shots[1] and "clip" not in shots[0]
    credits = (job.dir / "credits.txt").read_text("utf-8")
    assert "one.jpg" not in credits and "two.mp4" not in credits
    assert all(c["ok"] for c in util.read_json(job.dir / "checks.json"))
    assert job.state["steps"]["pictures"]["note"].startswith("2 own pictures")


def test_without_marks_the_own_files_fill_the_film(fake, web, quick):  # noqa: F811
    files = [send(web, fakes.picture(1), "one.jpg"), send(web, fakes.moving(2, seconds=9), "two.mp4", 1)]
    job, shots = film(own_files=files, marks=False)
    assert [s["picture"]["title"] for s in shots] == [("one.jpg", "two.mp4")[n % 2] for n in range(len(shots))]
    assert all(c["ok"] for c in util.read_json(job.dir / "checks.json"))  # shown again and again, because that was chosen
    assert (job.dir / "credits.txt").read_text("utf-8").strip() == "" and not [h for h in fake.hits if h[0] in ("commons", "openverse")]


def test_an_own_video_plays_on_from_shot_to_shot(web, tmp_path):
    f = send(web, fakes.moving(2, seconds=9), "two.mp4", 1)
    shots = [{"scene": 0, "start": n * 4 * FPS, "end": (n + 1) * 4 * FPS} for n in range(4)]
    out = own.place([f], [{"search": []}], shots, False, lambda: None, lambda *a: None)
    assert [out[n][1]["id"].rpartition("@")[2] for n in range(4)] == ["0.0", "4.0", "0.0", "4.0"]
    assert all(out[n][1]["slow"] == 1 for n in range(4)) and out[0][0] == out[2][0] != out[1][0]


def test_own_files_in_a_cartoon(fake, web, quick):  # noqa: F811
    f = send(web, fakes.picture(1), "one.jpg")
    job, shots = film("cartoon", [f])
    assert shots[0]["picture"]["title"] == "one.jpg" and all("cartoon" in s for s in shots[1:]) and "cartoon" not in shots[0]
    assert all(c["ok"] for c in util.read_json(job.dir / "checks.json"))


def test_cleaning_keeps_what_a_video_uses(web):
    a, b, new = (send(web, fakes.picture(n), f"{n}.jpg") for n in (1, 2, 3))
    maker.new_video("short", "en-US-AvaNeural", "words", {**maker.words_options({"text": "Hello there."}, "en"), "own": own.chosen([a])})
    for o in (a, b):
        os.utime(util.DATA / "own" / o["file"], (time.time() - 90000,) * 2)
    assert own.clean() > 0 and {p.name for p in (util.DATA / "own").iterdir()} == {a["file"], new["file"]}
