"""Moving clips, AI pictures and the maker's own idea, with only the fake services."""
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
import requests

import fakes
from test_video import WORDS, quick  # noqa: F401
from tubekarigar import clips, config, maker, painter, pictures, services, util, voice, writer

ROOT = Path(__file__).resolve().parent.parent


def film(show, wanted="en-US-AvaNeural", fmt="short", **b):
    language = voice.VOICES[wanted]["language"]
    options = {**maker.words_options({"text": WORDS[language].replace("river, boat", "river boat"), "title": "River"}, language), **maker.look_options({"show": show, **b})}
    job = maker.new_video(fmt, wanted, "words", options)
    maker.make(job, lambda: None)
    return job, util.read_json(job.dir / "pictures.json")


@pytest.mark.parametrize("fmt", ["short", "long"])
def test_a_film_of_moving_clips_passes_its_own_check(fake, quick, fmt):  # noqa: F811
    job, pics = film("clips", fmt=fmt)
    assert all(c["ok"] for c in util.read_json(job.dir / "checks.json")), util.read_json(job.dir / "checks.json")
    found = [s for s in pics["shots"] if "clip" in s]
    assert pics["clips"] == len(found) >= 3
    pages = {s["picture"]["page"] for s in found}
    assert not pages & {f"https://example.org/clip{i}" for i in (3, 5, 6)}  # not free, somebody talking, a cartoon
    credits = (job.dir / "credits.txt").read_text("utf-8")
    assert "Filmer" in credits and "https://example.org/clip" in credits
    s = found[0]  # it really moves: two moments of one shot differ far more than a slow zoom over a photo
    at = [(s["start"] + k * (s["end"] - s["start"])) / 30 for k in (0.2, 0.8)]
    a, b = (np.frombuffer(util.run_ffmpeg(["-ss", f"{t:.2f}", "-i", job.dir / "final.mp4", "-frames:v", "1", "-vf", "scale=108:192", "-f", "rawvideo", "-pix_fmt", "gray", "-"]).stdout, np.uint8).astype(int) for t in at)
    assert np.abs(a - b).mean() > 6


def test_both_means_half_clips_and_half_photos(fake, quick):  # noqa: F811
    job, pics = film("mixed")
    n = len(pics["shots"])
    assert pics["clips"] == (n + 1) // 2 and "clip" in pics["shots"][0]
    assert "moving clip" in job.state["steps"]["pictures"]["note"] and "photo" in job.state["steps"]["pictures"]["note"]


def test_without_any_clip_there_are_photos(fake, quick, monkeypatch):  # noqa: F811
    monkeypatch.setattr(clips, "cut", lambda rec, need: (_ for _ in ()).throw(util.Problem("not today")))
    job, pics = film("clips")
    assert pics["clips"] == 0 and pics["drawn"] == 0
    assert all(c["ok"] for c in util.read_json(job.dir / "checks.json"))


def test_pixabay_clips_come_with_the_same_key(fake, monkeypatch):
    config.save_keys("pixabay", {"key": fakes.GOOD["pixabay"]}, {"state": "works", "text": ""})
    found = clips.pixabay("river boat", True)
    assert [r["page"] for r in found][0].startswith("https://pixabay.com/videos/") and all(pictures.allowed(r["licence"]) for r in found)
    out = clips.find([{"search": ["river boat"]}], [{"scene": 0, "start": 0, "end": 90}], False, "short", lambda: None, lambda *a: None)
    path, rec, _ = out[0]
    assert rec["source"] == "Pixabay" and util.probe(path)["duration"] > 3


def test_only_clips_about_the_subject():
    for q, title, fits in ABOUT:
        assert clips.about(title, q) == fits, (q, title)


ABOUT = [("Istanbul tram", "De Wand tram", False), ("Istanbul tram", "Nostalgic tram in Istanbul", True), ("espresso machine", "Capping machine in action", False), ("espresso machine", "Espresso being made", True),
         ("Mount Etna", "Etna eruption 2021", True), ("Mount Etna", "Mount Fuji sunrise", False), ("rain window", "Drones vs. Windows", False), ("rain window", "Heavy rain", True), ("busy cafe", "Cafe in Paris", True),
         ("bees", "Bee on a flower", True), ("Dhaka", "Street in Dhaka", True), ("Coffee beans", "Roasting coffee", True), ("old city", "City at night", False), ("নদী", "নদী ও নৌকা", True)]


NASA = [({"title": "ISS Views of Hurricane Dorian - September 2, 2019", "description": "Cameras outside the station"}, "hurricane", True),
        ({"title": "Earth from Space in 4K – Expedition 65 Edition"}, "Earth from space", True),
        ({"title": "Full Moon Rising Over Launch Pad 39B", "photographer": "NASA/Somebody"}, "moon", True),
        ({"title": "Moon views", "photographer": "Rocket Lab"}, "moon", False),                                   # another maker
        ({"title": "Moon views", "secondary_creator": "Somebody Else"}, "moon", False),
        ({"title": "Moon views", "description": "Footage courtesy of a film studio"}, "moon", False),              # somebody's copyright
        ({"title": "Moon views", "description": "Image credit: ESA"}, "moon", False),
        ({"title": "Moon views", "description": "Image credit: NASA"}, "moon", True),
        ({"title": "Rocket-Lovers Watch OSIRIS-REx Launch"}, "rocket launch", False),                              # a report with interviews
        ({"title": "Mars 2020 Perseverance Landing Coverage with Views"}, "Mars", False),
        ({"title": "How Astronauts Get Views of the Moon"}, "moon", False),
        ({"title": "Moon timelapse"}, "Jupiter", False)]


def test_a_film_by_nasa_is_found_and_cut(fake, data):
    found = clips.nasa("Earth from space", False)
    assert [(r["title"], r["author"], r["licence"], r["page"]) for r in found] == [("Earth Views from the Station", "NASA", "Public domain", "https://images.nasa.gov/details/film%200")]
    assert found[0]["url"].endswith("/film%200~large.mp4") and clips.fits(found[0], set()) and found[0]["height"] == 480
    path, _, have = clips.cut(found[0], 3)
    assert path.exists() and have >= 3
    asked = len(fake.hits)
    assert clips.nasa("coffee beans", False) == [] and len(fake.hits) == asked  # nothing to do with space: it is not even asked


def test_the_website_uses_the_same_rules_for_clips():
    spreads = [[5, 8], [40, 8], [9, 8], [8, 8]]
    scenes = [[{"say": "It walked home. Nobody saw it!", "search": [], "spare": ["Robot"]}, "A red robot"], [{"say": "x", "search": ["red robot", "a red robot at night"], "spare": []}, "A red robot"],
              [{"say": "একটি রোবট হাঁটে।", "search": [], "spare": ["Robot"]}, ""], [{"say": "Hi there.", "search": [], "spare": []}, "Hi there"]]
    mine = [[0, 2, ["river"]], [1, 2, ["river"]], [2, 2, ["river"]], [2, 2, []], [0, 0, []]]  # shot, own files, picture words of the scene
    out = json.loads(subprocess.run(["node", str(ROOT / "tests/web_clips.mjs")], input=json.dumps({"mine": mine, "titles": [[t, q] for q, t, _ in ABOUT], "spreads": spreads, "scenes": scenes, "nasa": [[d, q] for d, q, _ in NASA]}).encode(), capture_output=True, check=True, timeout=60).stdout)
    assert out["about"] == [fits for _, _, fits in ABOUT]
    assert out["nasa"] == [fits for _, _, fits in NASA] == [clips.nasa_view(d, q) for d, q, _ in NASA]
    assert out["mine"] == [True, True, False, True, False]
    assert out["spread"] == [painter.spread(*s) for s in spreads]
    assert out["simply"] == [painter._simply(s, about, "") for s, about in scenes]
    assert out["simply"][0] == ["A red robot: It walked home.", "A red robot: Nobody saw it!"] and out["simply"][2] == ["Robot"] and out["simply"][3] == ["Hi there."]


def made(data, name, *args):
    data.mkdir(parents=True, exist_ok=True)
    util.run_ffmpeg([*args, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", data / name])
    return data / name


def test_the_calm_part_of_a_clip_is_used(data):
    data.mkdir(parents=True, exist_ok=True)
    (data / "a.mp4").write_bytes(fakes.moving(1, seconds=2))
    (data / "b.mp4").write_bytes(fakes.moving(2, seconds=5))
    two = made(data, "two.mp4", "-i", data / "a.mp4", "-i", data / "b.mp4", "-filter_complex", "[0:v][1:v]concat=n=2")
    begin, have, black = clips.steady(two, 3)
    assert 1.9 < begin < 2.5 and have > 4 and black is None
    with pytest.raises(util.Problem, match="too quickly"):
        clips.steady(two, 9)


def test_dark_still_and_empty_clips_are_refused(data):
    data.mkdir(parents=True, exist_ok=True)
    (data / "a.jpg").write_bytes(fakes.picture(3))
    still = made(data, "still.mp4", "-loop", "1", "-framerate", "15", "-i", data / "a.jpg", "-t", "5")
    dark = made(data, "dark.mp4", "-f", "lavfi", "-i", "color=c=black:s=640x480:r=15:d=5")
    for path, why in ((still, "Nothing moves"), (dark, "dark")):
        with pytest.raises(util.Problem, match=why):
            clips.steady(path, 3)


def test_black_edges_are_cut_away(fake):
    fake.clips[1] = fakes.moving(9, ",pad=854:640:0:80")
    rec = {**clips._commons_records({"query": {"pages": [fake.clip_page(1)]}}, "boat", True)[0], "spot": 0}
    path, _, _ = clips.cut(rec, 3)
    v = util.probe(path)["video"]
    assert v["width"] == 854 and 440 <= v["height"] <= 480


def test_a_clip_address_can_never_open_a_file_of_this_computer(fake, data, tmp_path):
    secret = tmp_path / "secret.mp4"
    secret.write_bytes(fakes.moving(4))
    fake.clips[1] = f"#EXTM3U\n#EXT-X-TARGETDURATION:7\n#EXTINF:7,\n{secret.as_uri()}\n#EXT-X-ENDLIST\n".encode()
    base = clips._commons_records({"query": {"pages": [fake.clip_page(1)]}}, "boat", True)[0]
    for whole in (True, False):
        with pytest.raises(util.Problem):
            clips.cut({**base, "whole": whole, "spot": 0}, 3)


def test_ai_pictures_without_a_key(fake, quick, monkeypatch):  # noqa: F811
    monkeypatch.setattr(painter, "KEYLESS", 2)
    job, pics = film("ai", look="paint")
    ai = [s for s in pics["shots"] if s["picture"]["licence"] == pictures.MADE_WITH_AI]
    assert pics["ai"] == len(ai) == 2 == fake.painted and pics["shots"][0] in ai
    asked = [p for n, p in fake.hits if n == "pollinations"]
    assert "watercolour" in asked[0] and "river" in asked[0]
    assert "Some pictures were made with AI: Pollinations" in (job.dir / "credits.txt").read_text("utf-8")
    assert all(c["ok"] for c in util.read_json(job.dir / "checks.json"))


def test_ai_pictures_for_every_shot_with_a_key(fake, quick):  # noqa: F811
    config.save_keys("cloudflare", {"account_id": fakes.GOOD["account"], "token": fakes.GOOD["cloudflare"]}, {"state": "works", "text": ""})
    _, pics = film("ai", look="cartoon", wishes="the hero is a red robot")
    assert pics["ai"] == len(pics["shots"]) and not any(n == "pollinations" for n, _ in fake.hits)
    prompt = next(p for p in fake.prompts if "An AI painter" in p)
    assert "the hero is a red robot" in prompt and "Cartoon" in prompt


def test_when_the_free_pictures_are_used_up_the_film_goes_on(fake, quick, monkeypatch):  # noqa: F811
    config.save_keys("cloudflare", {"account_id": fakes.GOOD["account"], "token": fakes.GOOD["cloudflare"]}, {"state": "works", "text": ""})
    fake.mode.update(cloudflare=429, pollinations=500)
    job, pics = film("ai")
    assert pics["ai"] == 0 and pics["trouble"]["AI pictures"] and job.state["status"] != "failed"
    assert all(c["ok"] for c in util.read_json(job.dir / "checks.json"))


def test_a_connection_that_breaks_costs_one_picture_and_not_the_film(fake, monkeypatch, tmp_path):
    config.save_keys("cloudflare", {"account_id": fakes.GOOD["account"], "token": fakes.GOOD["cloudflare"]}, {"state": "works", "text": ""})

    def silent(*a, **k):
        raise requests.ReadTimeout("slow")
    monkeypatch.setattr(painter, "call", silent)
    with pytest.raises(util.Problem, match="did not answer"):
        painter._cloudflare("a river", 1, False, lambda: None)

    class Broken:
        headers = {"content-type": "video/mp4"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def iter_content(self, size):
            yield b"x" * 10
            raise requests.exceptions.ChunkedEncodingError("cut")
    for module in (clips, pictures):
        monkeypatch.setattr(module, "get", lambda *a, **k: Broken())
    with pytest.raises(util.Problem, match="broke in the middle"):
        clips._whole_file({"source": "Pixabay", "url": "https://example.org/a.mp4"}, tmp_path / "x.part")
    Broken.headers = {"content-type": "image/jpeg"}
    with pytest.raises(util.Problem, match="broke in the middle"):
        pictures.download({"url": "https://example.org/a.jpg"})


def test_the_makers_own_idea_reaches_the_writer(fake):
    config.save_keys("gemini", {"key": fakes.GOOD["gemini"]}, {"state": "works", "text": ""})
    writer.write("The river", "en", 45, "own", wishes="a grandmother tells it, funny")
    assert len(fake.prompts) == 2 and all("a grandmother tells it, funny" in p for p in fake.prompts)
    fake.prompts.clear()
    writer.write("The river", "en", 600, "own", wishes="for sailors")
    assert len(fake.prompts) >= 5 and all("for sailors" in p for p in fake.prompts)
    fake.prompts.clear()
    writer.write("The river", "en", 45, "explain")
    assert not any("WISHES" in p for p in fake.prompts)


def test_unknown_choices_are_refused():
    assert maker.look_options({}) == {"show": "photos", "look": "photo", "wishes": ""}
    for bad in ({"show": "films"}, {"look": "gold"}):
        with pytest.raises(util.Problem):
            maker.look_options(bad)
    assert len(maker.look_options({"wishes": "x" * 5000})["wishes"]) == 600


def test_every_painter_and_look_is_complete():
    assert set(painter.PAINTERS) == {"cloudflare", "pollinations"} and "pollinations" in services.BASE
    for _, facts in painter.PAINTERS.values():
        assert facts["page"].startswith("https://") and facts["licence_url"].startswith("https://") and facts["author"].startswith("AI (")
    assert all(name and style for name, style in painter.LOOKS.values())


def test_a_bird_in_a_plain_sky_is_not_a_title_card():
    y, x = np.mgrid[0:160, 0:160]
    sky = np.repeat((190 + (x + y) // 3 % 2)[..., None], 3, 2).astype(np.int16)
    sky[70:80, 60:100] = 60
    card = np.full((160, 160, 3), 120, np.int16)
    card[60:90, 40:120] = 255
    assert pictures.flat(sky) and not clips._card(sky)
    assert pictures.flat(card) and clips._card(card)
