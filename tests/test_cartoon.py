"""Cartoon films, with only the fake services: every drawing is there, every film moves, and both editions make the same one."""
import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from test_clips import film
from test_video import quick  # noqa: F401
from tubekarigar import cartoon, languages, pictures, util
from tubekarigar.captions import FPS, SHAPE, plan_shots
from tubekarigar.cartoon import PLACES, code
from tubekarigar.text import split_words

ROOT = Path(__file__).resolve().parent.parent
STORIES = {
    "en": ("A robot in the rain", ["Once there was a small red robot who loved the rain. Every night it walked through the streets.", "One evening it found a lost kitten under a bench. They went home together.", "Soon there is a river, and boats carry people and rice.",
                                    "And so it goes, as nobody can say.", "Whales sing in the deep sea. Snow falls on the mountains, isn't it?"]),
    "bn": ("নদীর পাড়ের গ্রাম", ["ভোরে নদীতে নৌকা ছাড়ে। জেলেরা মাছ ধরে।", "গ্রামের কৃষকেরা মাঠে ধান কাটে, আর শিশুরা স্কুলে যায়।", "রাতে আকাশে চাঁদ ওঠে, আর সবাই ঘুমিয়ে পড়ে।"]),
    "de": ("Der Hund am Meer", ["Der Hund läuft durch den Wald, und die Sonne scheint auf die Berge.", "Abends fährt das Boot über das Meer."]),
    "ar": ("القارب", ["تغادر القوارب عند الفجر وتعود في الليل. القمر فوق البحر."]),
    "hi": ("गाँव की सुबह", ["किसान खेत में काम करता है और गाय दूध देती है।"]),
    "ja": ("海の船", ["朝、船が海に出ます。猫は家で寝ています。"]),
    "iu": ("Inuktitut", ["ᐅᓪᓛᒃᑯᑦ ᐅᒥᐊᖅ ᐊᐅᓪᓚᖅᐳᖅ."]),
}


def told(language, fmt="short", words=None, search=()):
    """A story with times for its words, as the voice step gives them."""
    title, parts = STORIES[language]
    at, scenes, spoken = 0.1, [], []
    for p in words or parts:
        ws = []
        for w in split_words(p, language):
            long = 0.18 + 0.045 * len(w)
            ws.append({"t": w, "s": round(at, 3), "e": round(at + long, 3)})
            at += long + 0.03
        spoken.append({"start": ws[0]["s"], "end": ws[-1]["e"], "words": ws})
        scenes.append({"say": p, "search": list(search)})
        at += 0.4
    voice = {"scenes": spoken, "duration": math.ceil((at + 0.2) * FPS) / FPS, "language": language}
    return title, scenes, voice, plan_shots(voice, fmt)


def show(words, language="en", fmt="long"):
    title, scenes, voice, shots = told(language, fmt, words)
    return cartoon.plan(scenes, voice, shots, language, title, fmt)


def test_every_drawing_and_every_piece_of_scenery_is_there():
    have = {p.stem for p in (cartoon.ART / "things").glob("*.webp")}
    assert len(have) > 900 and "host" in have
    assert not {g for g in cartoon.known_glyphs() if code(g) not in have}
    strips = {s[0] for p in PLACES.values() for s in [*p["strips"], *p.get("front", [])]} | {p["above"] for p in PLACES.values() if "above" in p}
    assert strips == {p.stem for p in (cartoon.ART / "scenery").glob("*.webp")}
    assert set(cartoon.PLACE_OF.values()) <= set(PLACES) and set(cartoon.SHORE.values()) <= set(PLACES)
    assert "Permission is hereby granted" in (cartoon.ART / "LICENCES.txt").read_text("utf-8") and "UNICODE" in (cartoon.ART / "LICENCES.txt").read_text("utf-8").upper()


def test_almost_every_language_has_a_word_list_and_every_word_a_drawing():
    have = {p.stem for p in (cartoon.ART / "things").glob("*.webp")}
    without = [code_ for code_ in languages.LANGUAGES if not cartoon.words_of(code_)]
    assert without == ["iu", "su"]  # here the robot tells the story
    for lang in languages.LANGUAGES:
        assert {d for v in cartoon.words_of(lang).values() for d in v.split()} <= have, lang


@pytest.mark.parametrize("language, words, glyphs", [
    ("en", "The farmers' boats", "🧑‍🌾 ⛵"), ("en", "A black hole", "🌌"), ("en", "Nothing here is important", ""), ("bn", "কৃষকেরা নৌকায় মাছ ধরে", "🧑‍🌾 ⛵ 🐟"), ("es", "el barco y el corazón", "⛵ ❤️"),
    ("de", "Der Hund und die Berge", "🐕 ⛰️"), ("ar", "القمر", "🌕"), ("hi", "किसान और गाय", "🧑‍🌾 🐄"), ("ja", "猫 船", "🐈 ⛵"), ("fr", "la pluie, la maison", "🌧️ 🏠"), ("iu", "ᐅᒥᐊᖅ", "")])
def test_words_find_their_drawing_in_many_languages(language, words, glyphs):
    assert [d for _, d in cartoon.drawings(words.split(), language)] == [code(g) for g in glyphs.split()]


def test_the_place_follows_the_words():
    assert [s["place"] for s in show(["A whale swims past a fish."])] == ["deep"]
    assert show(["The boat leaves the farm."])[0]["place"] in cartoon.WATER  # no boat on the grass
    night = show(["At night the moon is up. A dog walks home."])
    assert all(s["place"].endswith("night") for s in night)
    rain = show(["The robot stands in the rain."])[0]
    assert rain["weather"] == "rain" and rain["place"] not in cartoon.INSIDE


def test_never_two_moons_or_two_suns():
    sky = lambda s: [c for c in cartoon.frame(s, 40, 0, 90, "long") if c[0] == "img" and c[1] in ("1f315", "1f319")]
    s = {"place": "night", "weather": "", "cast": [[0, "1f319", "float"]], "host": False, "since": 1, "talk": []}
    assert len(sky(s)) == 1 and len(sky({**s, "cast": [[0, "1f989", "fly"]]})) == 1


def test_a_drawing_comes_with_its_word():
    title, scenes, voice, shots = told("en", "long", ["Nobody would ever have thought of an elephant."])
    s = cartoon.plan(scenes, voice, shots, "en", "", "long")[-1]
    word = next(w for w in voice["scenes"][0]["words"] if "elephant" in w["t"])
    at = next(c[0] for c in s["cast"] if c[1] == code("🐘"))
    assert abs(shots[-1]["start"] + at - word["s"] * FPS) <= 4


@pytest.mark.parametrize("fmt", ["short", "long"])
def test_every_place_fills_the_whole_picture_and_moves(fmt):
    b, (w, h) = cartoon.board(fmt), SHAPE[fmt]
    for n, place in enumerate(PLACES):
        s = {"place": place, "weather": ("", "rain", "snow")[n % 3], "cast": [[0, code("🐘"), "hop"]], "host": False, "since": 1, "talk": []}
        looks = []
        for f in (30, 42):
            b.draw(cartoon.frame(s, f, 0, 90, fmt))
            looks.append(np.frombuffer(b.surface.makeImageSnapshot().tobytes(), np.uint8).reshape(h, w, 4)[..., :3].astype(int))
        assert np.abs(looks[0] - looks[1]).mean() > 0.3, place
        low = looks[0][-3:].reshape(-1, 3)  # the ground reaches the lower edge: no bar of sky below it
        sky = [int(PLACES[place]["sky"][-1][i:i + 2], 16) for i in (5, 3, 1)]
        assert (np.abs(low - sky).max(axis=1) < 3).mean() < 0.5, place


def test_the_robot_speaks_when_there_is_nothing_to_draw():
    s = {"place": "stage", "weather": "", "cast": [], "host": True, "since": -30, "talk": [[10, 40]]}
    mouth = lambda f: cartoon.frame(s, f, 0, 90, "short")[-1][4]
    assert max(mouth(f) for f in range(10, 40)) > 2 * mouth(60)
    assert cartoon.plan([{"search": []}], {"scenes": [{"words": [{"t": "Hm", "s": 0.1, "e": 0.4}]}]}, [{"scene": 0, "start": 0, "end": 40}], "en", "", "short")[0]["host"]


@pytest.mark.parametrize("wanted, fmt", [("en-US-AvaNeural", "short"), ("bn-BD-NabanitaNeural", "long")])
def test_a_cartoon_film_passes_its_own_check(fake, quick, wanted, fmt):  # noqa: F811
    job, pics = film("cartoon", wanted, fmt)
    checks = util.read_json(job.dir / "checks.json")
    assert all(c["ok"] for c in checks), checks
    assert all(s["cartoon"] and s["picture"]["licence"] == pictures.CARTOON for s in pics["shots"])
    assert "cartoon scene" in job.state["steps"]["pictures"]["note"]
    credits = (job.dir / "credits.txt").read_text("utf-8")
    assert "Microsoft Fluent Emoji (MIT licence)" in credits and "photo" not in credits.lower()
    for name in ("file", "small", "medium"):
        assert (job.dir / pics["shots"][0][name]).stat().st_size > 2000
    first = np.frombuffer(util.run_ffmpeg(["-i", job.dir / "final.mp4", "-frames:v", "1", "-vf", "scale=96:96", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]).stdout, np.uint8)
    assert first.std() > 15  # the preview picture is not empty


def test_a_stopped_feed_ends_ffmpeg_and_says_why(tmp_path):
    def broken():
        yield bytes(16 * 16 * 4)
        raise util.Problem("Stopped.")
    with pytest.raises(util.Problem, match="Stopped"):
        util.run_ffmpeg(["-f", "rawvideo", "-pix_fmt", "bgra", "-s", "16x16", "-r", "30", "-i", "pipe:0", tmp_path / "x.mp4"], feed=broken())
    with pytest.raises(util.Problem):
        util.run_ffmpeg(["-f", "rawvideo", "-pix_fmt", "nonsense", "-s", "16x16", "-r", "30", "-i", "pipe:0", tmp_path / "x.mp4"], feed=(bytes(1024) for _ in range(5000)))


def same(a, b, where=""):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        assert math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-6), where
    elif isinstance(a, (list, tuple)):
        assert len(a) == len(b), where
        for i, (x, y) in enumerate(zip(a, b)):
            same(x, y, f"{where}[{i}]")
    elif isinstance(a, dict):
        assert a.keys() == b.keys(), where
        for k in a:
            same(a[k], b[k], f"{where}.{k}")
    else:
        assert a == b, where


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_the_website_makes_exactly_the_same_film():
    jobs, ours = [], []
    for n, language in enumerate(STORIES):
        for fmt in ("short", "long"):
            title, scenes, voice, shots = told(language, fmt, search=["river boat", "city street"] if n % 2 else [])
            made = cartoon.plan(scenes, voice, shots, language, title, fmt)
            at = [[k, f] for k, s in enumerate(shots) for f in (0, 7, 31, s["end"] - s["start"] - 1)]
            jobs.append({"language": language, "format": fmt, "title": title, "scenes": scenes, "spoken": voice["scenes"], "shots": shots, "at": at})
            ours.append({"words": [cartoon.drawings([w["t"] for w in s["words"]], language) for s in voice["scenes"]], "plan": made,
                         "frames": [cartoon.frame(made[k], f, shots[k]["start"], shots[k]["end"] - shots[k]["start"], fmt) for k, f in at]})
    theirs = json.loads(subprocess.run(["node", str(ROOT / "tests/web_cartoon.mjs")], input=json.dumps(jobs).encode(), capture_output=True, check=True, timeout=90).stdout)
    for job, a, b in zip(jobs, ours, theirs):
        same(a, b, f"{job['language']} {job['format']}")
