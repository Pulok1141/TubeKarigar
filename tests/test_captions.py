import random
import re

import pytest

from tubekarigar import captions as c
from tubekarigar.pictures import allowed
from tubekarigar.render import layout, motion


def talk(seed: int, scenes: int = 6) -> dict:
    r, t, out = random.Random(seed), 0.1, []
    for _ in range(scenes):
        words, start = [], t
        for k in range(r.randint(1, 16)):
            d = r.uniform(0.08, 0.95)
            words.append({"t": "ক" * r.randint(1, 13) + ("।" if r.random() < .1 else ""), "s": round(t, 3), "e": round(t + d, 3)})
            t += d + r.choice([0, 0.02, 0.5])
        out.append({"start": round(start, 3), "end": round(t, 3), "words": words})
        t += 0.25
    return {"duration": round(t + .3, 3), "scenes": out}


@pytest.mark.parametrize("fmt", ["short", "long"])
@pytest.mark.parametrize("seed", range(60))
def test_shots_cover_the_whole_video_and_cut_on_words(fmt, seed):
    v = talk(seed)
    shots = c.plan_shots(v, fmt)
    assert shots[0]["start"] == 0 and shots[-1]["end"] == round(v["duration"] * 30)
    assert all(a["end"] == b["start"] for a, b in zip(shots, shots[1:]))
    assert all(s["end"] > s["start"] for s in shots)
    starts = {round(w["s"] * 30) for s in v["scenes"] for w in s["words"]}
    assert all(s["start"] in starts for s in shots[1:])


@pytest.mark.parametrize("seed", range(40))
def test_a_short_changes_within_its_limits(seed):
    for s in c.plan_shots(talk(seed), "short"):
        assert (s["end"] - s["start"]) / 30 <= 4.0


@pytest.mark.parametrize("fmt, most", [("short", 4), ("long", 7)])
@pytest.mark.parametrize("seed", range(40))
def test_every_word_is_shown_once_in_small_groups(fmt, most, seed):
    for sc in talk(seed)["scenes"]:
        groups = c.chunks(sc["words"], fmt)
        assert [w for g in groups for w in g] == sc["words"] and all(1 <= len(g) <= most for g in groups)


def test_captions_never_overlap():
    for seed in range(40):
        caps = [e for e in c.events(talk(seed), [""] * 6, "short") if e["kind"] == "cap"]
        assert all(a["e"] <= b["s"] + 1e-6 for a, b in zip(caps, caps[1:]))


def test_text_cannot_become_a_caption_command():
    v = {"duration": 2, "scenes": [{"start": 0, "end": 2, "words": [{"t": "{\\fs500}x", "s": 0, "e": 1}]}]}
    line = c.ass_for_shot(c.events(v, ["{\\pos(0,0)}key\nDialogue: x"], "short"), 0, 2, "short")
    assert "\\fs500" not in line and "\\pos(0,0)" not in line and len(re.findall(r"^Dialogue", line, re.M)) == 2


def test_subtitles_are_in_order_and_readable():
    out = c.srt(talk(3))
    times = [int(h) * 3600 + int(m) * 60 + int(s) + int(x) / 1000 for h, m, s, x in re.findall(r"(\d+):(\d+):(\d+),(\d+)", out)]
    assert times == sorted(times) and out.startswith("1\n00:00:00,100 --> ")


@pytest.mark.parametrize("licence, ok", [("CC0", True), ("CC0 1.0", True), ("Public domain", True), ("CC BY 4.0", True), ("CC BY 3.0 de", True), ("CC BY-SA 4.0", False), ("CC BY-NC 2.0", False),
                                         ("CC BY-ND 2.0", False), ("CC BY-NC-SA 4.0", False), ("GFDL", False), ("All rights reserved", False), ("", False), (None, False), ("CC BY 4.0 or All rights reserved", False)])
def test_only_free_licences_pass(licence, ok):
    assert allowed(licence) is ok


@pytest.mark.parametrize("fmt", ["short", "long"])
@pytest.mark.parametrize("size", [(400, 400), (500, 2000), (1024, 683), (3000, 420), (3840, 2560), (683, 1024), (1920, 1440)])
def test_every_picture_shape_gets_a_layout_inside_the_frame(fmt, size):
    w, h = c.SHAPE[fmt]
    lay = layout(size, fmt)
    assert lay["w"] % 2 == 0 and lay["h"] % 2 == 0 and lay["w"] <= w and lay["h"] <= h
    if lay["kind"] == "card":
        assert lay["x"] >= 0 and lay["y"] >= 0 and lay["y"] + lay["h"] <= h
    for n in range(6):
        m = motion(n, size, (lay["w"], lay["h"]), 80)
        assert m["z"] != (1.0, 1.0) or m["x"][0] != m["x"][1] or m["y"][0] != m["y"][1]  # never standing still


@pytest.mark.parametrize("minutes, longest", [(2, 5.0), (15, 7.0), (60, 10.0)])
def test_a_long_video_has_calmer_shots(minutes, longest):
    words = [{"t": "word", "s": i * 0.4, "e": i * 0.4 + 0.35} for i in range(minutes * 150)]
    scenes = [{"start": words[i]["s"], "end": words[min(i + 29, len(words) - 1)]["e"], "words": words[i:i + 30]} for i in range(0, len(words), 30)]
    shots = c.plan_shots({"duration": minutes * 60, "scenes": scenes}, "long")
    assert shots[0]["start"] == 0 and shots[-1]["end"] == minutes * 1800 and all(a["end"] == b["start"] for a, b in zip(shots, shots[1:]))
    lengths = [(s["end"] - s["start"]) / 30 for s in shots]
    assert max(lengths) <= longest * 1.2 and min(lengths) >= 1.2

