"""Makes real videos with FFmpeg, using only the fake services."""
import json
import re

import pytest

import fakes
from tubekarigar import captions, config, maker, net, pictures, render, util, voice
from tubekarigar.jobs import Job, clean_work_files


WORDS = {"bn": "[river, boat]\n# নদীর জীবন\nভোরে নৌকা ছাড়ে। ১৯৯৭ সালে এখানে সেতু হয়।\n\nরাতে সবাই ফিরে আসে।\n\nনদী সব মনে রাখে।",
         "en": "[river, boat]\n# Life on the river\nThe boats leave at dawn. A bridge came in 1997.\n\nAt night everyone comes home.\n\nThe river remembers it all.",
         "ja": "[river]\n広さは約1万平方キロメートルです。1997年に登録されました。\n\n川はすべてを覚えています。",
         "ar": "[river]\n# حياة النهر\nتغادر القوارب عند الفجر. وصل الجسر عام 1997.\n\nوفي الليل يعود الجميع.",
         "th": "[river]\nเรือออกจากฝั่งตอนเช้ามืด และกลับมาตอนกลางคืน\n\nแม่น้ำจำทุกอย่างได้"}


@pytest.fixture
def quick(monkeypatch):
    """Software encoder, fastest setting: the same on every PC."""
    monkeypatch.setattr(render, "pick_encoder", lambda: ("libx264", ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-g", "60"]))


def start(fmt="short", wanted="bn-BD-NabanitaNeural", **b):
    language = voice.VOICES[wanted]["language"]
    return maker.new_video(fmt, wanted, "words", maker.words_options({"text": WORDS[language], "title": "River", **b}, language))


class Enough(Exception):
    pass


def only_pictures(monkeypatch, *a, **b):
    """Everything up to the pictures, for tests that are not about the finished video."""
    def stop(*a, **k):
        raise Enough
    monkeypatch.setattr(render, "render", stop)
    job = start(*a, **b)
    with pytest.raises(Enough):
        maker.make(job, lambda: None)
    return job


def build(fmt="short", wanted="bn-BD-NabanitaNeural", **b):
    job = start(fmt, wanted, **b)
    maker.make(job, lambda: None)
    return job


@pytest.mark.parametrize("fmt, wanted", [("short", "bn-BD-NabanitaNeural"), ("long", "bn-BD-PradeepNeural"), ("short", "en-US-AvaNeural"), ("long", "en-US-AndrewNeural"),
                                          ("short", "ja-JP-NanamiNeural"), ("short", "ar-EG-SalmaNeural"), ("short", "th-TH-PremwadeeNeural")])
def test_a_whole_video_passes_its_own_check(fake, quick, fmt, wanted):
    job = build(fmt, wanted)
    assert job.state["language"] == wanted[:2]
    checks = util.read_json(job.dir / "checks.json")
    assert all(c["ok"] for c in checks), checks
    shots = util.read_json(job.dir / "pictures.json")["shots"]
    ids = [s["picture"]["id"] for s in shots]
    assert "commons:3" not in ids and "openverse:ov21" not in ids      # licences that are not allowed
    assert not {"commons:1", "commons:4"} <= set(ids)                  # the same photo under two names
    assert "Author & " in (job.dir / "credits.txt").read_text("utf-8")
    assert (job.dir / "captions.srt").read_text("utf-8").count("-->") >= 2
    assert abs(util.probe(job.dir / "audio.mp3")["duration"] - util.probe(job.dir / "final.mp4")["duration"]) < 0.3


def test_changing_one_picture_renders_only_that_shot(fake, quick):
    job = build()
    before = {p.name: p.stat().st_mtime_ns for p in (job.dir / "shots").glob("*.mp4")}
    data = util.read_json(job.dir / "pictures.json")
    path, rec = pictures.drawn(3, "short")
    h = util.file_digest(path)
    (job.dir / "pictures" / f"{h}.jpg").write_bytes(path.read_bytes())
    v = util.probe(path)["video"]
    data["shots"][1].update(file=f"pictures/{h}.jpg", hash=h, size=[v["width"], v["height"]], picture={**data["shots"][1]["picture"], "id": rec["id"], "licence": "Own work"})
    util.write_json(job.dir / "pictures.json", data)
    maker.make(job, lambda: None)
    after = {p.name: p.stat().st_mtime_ns for p in (job.dir / "shots").glob("*.mp4")}
    assert len(set(after) - set(before)) == 1 and len(set(before) - set(after)) == 1
    assert all(before[n] == after[n] for n in set(before) & set(after))
    assert all(c["ok"] for c in util.read_json(job.dir / "checks.json"))


def test_a_stopped_video_continues_where_it_was(fake, quick):
    class Stop(Exception):
        pass
    job = start()

    def check():
        if len(list((job.dir / "shots").glob("*.mp4"))) >= 2 if (job.dir / "shots").exists() else False:
            raise Stop
    with pytest.raises(Stop):
        maker.make(job, check)
    kept = {p.name: p.stat().st_mtime_ns for p in (job.dir / "shots").glob("*.mp4") if "part" not in p.name}
    spoken = (job.dir / "voice.wav").stat().st_mtime_ns
    hits = len(fake.hits)
    again = Job.load(job.id)
    maker.make(again, lambda: None)
    assert len(fake.hits) == hits and (job.dir / "voice.wav").stat().st_mtime_ns == spoken
    assert all((job.dir / "shots" / n).stat().st_mtime_ns == t for n, t in kept.items()) and kept


def test_no_pictures_anywhere_still_makes_a_video(fake, quick):
    fake.mode.update(commons=503, openverse=503)
    job = build()
    d = util.read_json(job.dir / "pictures.json")
    assert d["drawn"] == len(d["shots"]) and d["trouble"]
    assert all(c["ok"] for c in util.read_json(job.dir / "checks.json"))


def test_a_broken_voice_is_replaced_for_the_whole_video(fake, quick, monkeypatch):
    good = fakes.fake_edge()
    calls = []

    async def flaky(text, name, rate):
        calls.append(name)
        if name == "bn-BD-NabanitaNeural" and len(calls) > 2:
            raise ConnectionError("gone")
        return await good(text, name, rate)
    monkeypatch.setattr(voice, "_edge_one", flaky)
    job = build()
    v = util.read_json(job.dir / "voice.json")
    assert v["name"] == "Tanishaa" and v["tried"][0]["voice"] == "Nabanita"  # the next woman's voice of the language


def test_a_hesitating_voice_gets_a_second_chance(fake, quick, monkeypatch):
    from edge_tts import exceptions
    good, asked = fakes.fake_edge(), {}

    async def moody(text, name, rate):
        asked[name, text] = asked.get((name, text), 0) + 1
        if name != "bn-BD-PradeepNeural" or asked[name, text] < 6:  # one voice answers late, the others never
            raise exceptions.ConnectionClosedBeforeAudio("closed")
        return await good(text, name, rate)
    monkeypatch.setattr(voice, "_edge_one", moody)
    monkeypatch.setattr(voice, "rest", lambda s: None)
    monkeypatch.setattr(voice, "order", lambda language, wanted: ["bn-BD-NabanitaNeural", "bn-BD-PradeepNeural"])
    v = util.read_json(build().dir / "voice.json")
    assert v["name"] == "Pradeep" and [t["voice"] for t in v["tried"]] == ["Nabanita"]


def test_no_voice_at_all_says_what_to_do(fake, quick, monkeypatch):
    monkeypatch.setattr(voice, "_edge_one", fakes.fake_edge(fail=True))
    with pytest.raises(util.Problem, match="offline voice is not installed"):
        build()


def test_cleaning_up_keeps_the_video(fake, quick):
    job = build()
    job.update(status="review")
    assert clean_work_files(set()) > 0
    assert (job.dir / "final.mp4").exists() and (job.dir / "credits.txt").exists() and not (job.dir / "shots").exists()


def test_the_final_check_notices_a_bad_video(fake, quick):
    job = build()
    v, shots = util.read_json(job.dir / "voice.json"), util.read_json(job.dir / "pictures.json")["shots"]
    util.run_ffmpeg(["-i", "final.mp4", "-vf", "drawbox=t=fill:c=black:enable='between(t,1,2)'", "-af", "volume=enable='between(t,3,6)':volume=0,volume=0.3", "-c:v", "libx264", "-preset", "ultrafast", "bad.mp4"], cwd=job.dir)
    (job.dir / "bad.mp4").replace(job.dir / "final.mp4")
    shots[0]["picture"]["licence"] = "CC BY-SA 4.0"
    failed = {c["name"] for c in render.inspect(job.dir, v, shots, "short") if not c["ok"]}
    assert {"No black frames", "No long silence", "Loudness", "Licences"} <= failed


def test_music_sits_well_under_the_voice(fake, quick, data):
    (data / "music").mkdir(parents=True)
    util.run_ffmpeg(["-f", "lavfi", "-i", "sine=f=880:d=5", data / "music" / "tune.wav"])
    job = build()
    assert all(c["ok"] for c in util.read_json(job.dir / "checks.json"))

    def level(start, seconds):  # how loud the 880 Hz tune is
        p = util.run_ffmpeg(["-ss", start, "-t", seconds, "-i", job.dir / "final.mp4", "-af", "bandpass=f=880:w=30,volumedetect", "-f", "null", "-"], loglevel="info")
        return float(re.search(r"mean_volume: (-?[\d.]+)", p.stderr.decode())[1])
    assert -50 < level(1, 5) < -26


def test_word_times_match_the_sound(fake, quick):
    """The highlighted word must be the word being said: the tone starts within 60 ms of its time."""
    import wave

    import numpy as np
    job = build()
    with wave.open(str(job.dir / "voice.wav")) as w:
        x = np.abs(np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(float))
    loud = np.convolve(x, np.ones(240) / 240, "same") > 900
    rises = np.flatnonzero(np.diff(loud.astype(int)) == 1) / 48000
    for s in util.read_json(job.dir / "voice.json")["scenes"]:
        for word in s["words"]:
            assert np.min(np.abs(rises - word["s"])) < 0.06, word


def test_the_shot_plan_and_the_file_agree_to_the_frame(fake, quick):
    job = build("long")
    v = util.read_json(job.dir / "voice.json")
    assert captions.plan_shots(v, "long")[-1]["end"] == round(v["duration"] * 30)
    assert [c for c in util.read_json(job.dir / "checks.json") if c["name"] == "Length"][0]["ok"]


# ---------------------------------------------------------------- when things go wrong

def test_a_throttled_picture_site_gets_a_second_calm_try(fake, monkeypatch):
    real, seen = fake.server.RequestHandlerClass.answer, {}

    def answer(self, method, form):
        if "/img/" in self.path:
            seen[self.path] = seen.get(self.path, 0) + 1
            if seen[self.path] <= 2:  # the first visit and its retry are refused
                return self.send(429, {})
        return real(self, method, form)
    fake.server.RequestHandlerClass.answer = answer
    job = only_pictures(monkeypatch)
    assert util.read_json(job.dir / "pictures.json")["drawn"] == 0


def test_a_failing_encoder_is_replaced_for_this_video_only(fake, monkeypatch, data):
    monkeypatch.setattr(render, "pick_encoder", lambda: ("h264_qsv", ["-c:v", "no_such_encoder"]))
    monkeypatch.setattr(render, "SOFTWARE", ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-g", "60"])
    util.write_json(data / "cache" / "encoder.json", {"name": "h264_qsv"})
    job = build()
    assert all(c["ok"] for c in util.read_json(job.dir / "checks.json"))
    assert not (data / "cache" / "encoder.json").exists()  # measured again for the next video, not switched off for good


def test_similar_photos_and_logos_come_last():
    r = [{"title": t, "width": 3000, "height": 2000, "url": "x.jpg"} for t in ("Dacun Ginchan Coffee Bean's Roasting House gate closed", "Coffee logo bw", "Roasted coffee beans", "Steam coach 1906")]
    assert pictures.ranked("roasted coffee beans", r)[0]["title"] == "Roasted coffee beans" and pictures.ranked("roasted coffee beans", r)[-1]["title"] == "Coffee logo bw"
    assert pictures.alike("Photo 1") == pictures.alike("IMG 2034") == ""  # says nothing, so nothing is alike
    assert pictures.alike("Coffee house 4") == pictures.alike("Coffee house 5") != pictures.alike("Tea house 5")


@pytest.mark.parametrize("sid, source, licence", [("pixabay", "Pixabay", "Pixabay Content License"), ("pexels", "Pexels", "Pexels License")])
def test_picture_keys_are_really_used(fake, monkeypatch, sid, source, licence):
    from tubekarigar import config
    config.save_keys(sid, {"key": fakes.GOOD[sid]}, {"state": "works"})
    shots = util.read_json(only_pictures(monkeypatch).dir / "pictures.json")["shots"]
    mine = [s["picture"] for s in shots if s["picture"]["source"] == source]
    assert mine and all(p["licence"] == licence and p["page"].startswith("https://") for p in mine)
    assert len({s["picture"]["source"] for s in shots}) > 1  # mixed with the other sources


def test_a_busy_search_opens_the_right_album_instead(fake, monkeypatch):
    fake.busy = True
    job = only_pictures(monkeypatch, text="[river boat]\nBoats leave at dawn.\n\n[old ship]\nShips come back.", wanted="en-US-AvaNeural")
    d = util.read_json(job.dir / "pictures.json")
    assert d["drawn"] == 0 and not d["trouble"] and set(fake.albums) == {"Category:River boats", "Category:Ships"}
    assert all(pictures.allowed(s["picture"]["licence"]) for s in d["shots"])


@pytest.mark.parametrize("phrase, other", [("espresso cup", "espresso cups"), ("cities", "city"), ("city", "cities"), ("church", "churches"), ("boats", "boat"), ("glass", "glasses"), ("toy", "toys")])
def test_albums_are_found_in_both_numbers(phrase, other):
    assert pictures._forms(phrase)[:2] == [other.capitalize(), phrase.capitalize()]


def test_a_title_in_any_language_becomes_english_picture_words(fake):
    from tubekarigar import maker as m
    assert pictures.articles("নদী কেন সুন্দর", "bn") == ["River"]  # “Wrong” shares no word with it
    d = m.own_words({"text": "ভোরে নৌকা ছাড়ে।", "title": "নদী কেন সুন্দর", "pictures": "নদী, old boat"}, "bn", lambda: None)
    assert d["scenes"][0]["search"] == ["River", "old boat"]


def test_an_album_without_usable_photos_is_not_the_end(fake):
    fake.busy, fake.empty = True, "Category:River boats"  # every photo there has a licence this app does not use
    assert pictures.commons("river boat", True)
    assert fake.albums == ["Category:River boats", "Category:Panthera leo resting"]  # a smaller album about the living thing, not the art or the dead


def test_an_album_that_only_points_to_another_is_followed(fake):
    fake.busy = True
    assert pictures.commons("lions", True) and fake.albums == ["Category:Panthera leo"]


def test_without_an_album_the_photos_of_the_article_are_used(fake):
    fake.busy = True
    assert pictures.commons("wide river", True) and fake.albums == ["article River"]
    assert pictures.commons("Wide Sahara", True) == []  # no article shares a word with it: better none than a wrong one


@pytest.mark.parametrize("make, kind", [("color=white:s=900x900,drawbox=300:300:200:200:red:fill", "graphic"), ("color=gray:s=900x900,drawbox=300:300:200:200:green:fill", "graphic"),
                                           ("color=black:s=900x900,drawbox=300:300:200:200:white:fill", ""), ("testsrc2=s=900x900,noise=alls=30:allf=t", ""),
                                        ("color=0x0a0a0c:s=900x900,noise=alls=6:allf=t,drawbox=300:300:90:90:white:fill", "dark")])
def test_charts_logos_and_black_photos_are_told_from_the_others(data, make, kind):
    data.mkdir(parents=True, exist_ok=True)
    util.run_ffmpeg(["-f", "lavfi", "-i", make, "-frames:v", "1", "-update", "1", data / "x.jpg"])
    assert pictures.judged(data / "x.jpg") == kind


def test_a_photo_that_is_almost_black_is_never_shown(fake, monkeypatch):
    dark = set()

    def judged(path):
        h = util.file_digest(path)
        if int(h[0], 16) % 2:
            dark.add(h)
        return "dark" if h in dark else ""
    monkeypatch.setattr(pictures, "judged", judged)
    job = only_pictures(monkeypatch)
    shots = util.read_json(job.dir / "pictures.json")["shots"]
    assert dark and shots and not {s["hash"] for s in shots} & dark


def test_warships_and_soldiers_come_after_the_place_itself():
    def photo(title):
        return {"title": title, "url": "https://x/a.jpg", "width": 3000, "height": 2000}
    navy, plain = photo("A Navy squadron flies past Mount Fuji"), photo("Snow on Mount Fuji")
    assert pictures.ranked("Mount Fuji", [navy, plain]) == [plain, navy]
    assert pictures.ranked("navy squadron", [navy, plain])[0] is navy  # unless the film is about them


def test_general_words_are_never_searched_alone():
    assert pictures._phrases("coffee ceremony") == ["coffee ceremony", "coffee"]  # “ceremony” alone brings military parades
    assert pictures._phrases("brave fox")[:2] == ["brave fox", "fox"] and pictures._phrases("happy people") == ["happy people"]
    assert pictures._phrases("barista pouring coffee") == ["barista pouring coffee", "pouring coffee", "coffee", "barista"]
    assert pictures._phrases("Padma Bridge") == ["Padma Bridge"]  # a name is never taken apart
    assert pictures._phrases("Why coffee smells better than it tastes") == ["Why coffee smells better than it"]
    assert pictures._phrases("river") == ["river"] and pictures._phrases("🎉") == []


def test_political_events_and_charts_come_last():
    r = [{"title": t, "width": 3000, "height": 2000, "url": "x.jpg"} for t in ("Prime Minister visits Padma Bridge", "Padma Bridge levels graph", "Padma Bridge at dusk from the river side")]
    assert [x["title"][:8] for x in pictures.ranked("Padma Bridge", r)] == ["Padma Br", "Prime Mi", "Padma Br"]


def test_heavy_subjects_are_never_picked_unasked(monkeypatch, data):
    pages = [{"title": t, "index": i} for i, t in enumerate(("Padma Bridge", "Padma Bridge graft scandal", "Padma River", "Jamuna Bridge"))]
    monkeypatch.setattr(net, "wikimedia", lambda *a, **k: {"query": {"pages": pages}})
    assert pictures.articles("Padma Bridge", "en") == ["Padma Bridge", "Padma River", "Jamuna Bridge"]
    assert "Padma Bridge graft scandal" in pictures.articles("Padma Bridge scandal", "en")
    asked = []
    monkeypatch.setattr(net, "wikimedia", lambda *a, **k: asked.append(k.get("titles")) or {"query": {"pages": pages}})
    pictures._from_articles("Padma Bridge")
    assert asked[-1] == "Padma Bridge|Padma River"  # another bridge would be wrong


def test_a_shop_named_after_the_thing_comes_after_the_thing():
    found = [{"id": str(i), "title": t, "url": "x.jpg", "width": 2000, "height": 3000, "album": True} for i, t in enumerate(("Beta Tea house", "Hands at work in the hills", "Tea leaves"))]
    assert [r["title"] for r in pictures.ranked("tea plucking", found, True)] == ["Tea leaves", "Hands at work in the hills", "Beta Tea house"]
    assert pictures.ranked("tea house", found, True)[0]["title"] == "Beta Tea house"  # asked for, so it is right


def test_the_first_words_of_a_search_are_tried_before_single_words():
    assert pictures._phrases("mobile phone charging") == ["mobile phone charging", "phone charging", "mobile phone", "phone", "mobile"]


def test_a_long_video_shows_a_photo_again_before_it_draws_one(fake, data):
    config.save_keys("pixabay", {"key": fakes.GOOD["pixabay"]}, {"state": "works"})
    folder = data / "jobs" / "long"
    folder.mkdir(parents=True)
    shots = [{"scene": 0, "start": i * 90, "end": i * 90 + 90} for i in range(75)]
    r = pictures.choose(folder, [{"say": "x", "search": ["river boat"], "spare": []}], shots, "long", lambda: None, lambda *a: None)
    ids = [s["picture"]["id"] for s in r]
    assert not any(x in ids[max(0, i - pictures.APART):i] for i, x in enumerate(ids) if not x.startswith("drawn"))
    assert len(set(ids)) < len(ids) and r[-1]["picture"]["licence"] != "Own work"

