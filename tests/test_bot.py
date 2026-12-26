"""The Telegram bot, driven like a phone, against a small Telegram and a small Google on this computer."""
import json
import os
import shutil
import time

import pytest

import fake_telegram
import fakes
from test_youtube import H, PIECE, connect, film, google, until  # noqa: F401
from tubekarigar import bot as bots
from tubekarigar import config, services, util, writer, youtube
from tubekarigar.jobs import Job, Worker, list_jobs
from tubekarigar.server import create_app
from tubekarigar.util import Problem


@pytest.fixture
def phone(google, monkeypatch):
    t = fake_telegram.Telegram()
    t.install(services.BASE)
    monkeypatch.setattr(bots, "HOLD", 1)
    yield t
    t.close()
    assert not t.wrong, t.wrong


class Making:
    """Stands in for the work of a video: it waits until the test lets it go on."""

    def __init__(self):
        self.go, self.fail, self.size = True, "", 20_000

    def __call__(self, job, check):
        for i, step in enumerate(("script", "voice", "pictures", "render")):
            job.state["steps"][step] = {"status": "running"}
            job.progress(step, i + 1, 9)
            while not self.go:
                check()
                time.sleep(0.01)
            check()
            if self.fail:
                raise Problem(self.fail)
            job.state["steps"][step] = {"status": "done"}
        done = film(size=self.size)
        for f in done.dir.iterdir():
            if f.name != "job.json":
                shutil.move(f, job.dir / f.name)
        shutil.rmtree(done.dir)
        (job.dir / "poster.jpg").write_bytes(fakes.picture(1, 900, 600))
        util.write_json(job.dir / "script.json", {**util.read_json(job.dir / "script.json"), "check_claims": ["Bees <never> sleep & rest"]})


@pytest.fixture
def app(phone):
    making = Making()
    a = create_app(Worker(making))
    c = a.test_client()
    c.making, c.bot, c.worker, c.publisher = making, a.extensions["bot"], a.extensions["worker"], a.extensions["publisher"]
    c.bot.pause = 0.03
    yield c
    making.go = True
    c.bot.stop(), c.publisher.stop(), c.worker.stop()
    for t in (*c.bot.threads, c.worker._thread):
        if t.is_alive():
            t.join(5)


def started(app, token=True, writing=True, channel=True):
    if writing:
        config.save_keys("gemini", {"key": fakes.GOOD["gemini"]}, {"state": "works"})
    if token:
        assert app.post("/api/keys/telegram", json={"token": fakes.GOOD["telegram"]}, headers=H).json["state"] == "works"
    if channel:
        connect(app)
    app.worker.start(), app.publisher.start(), app.bot.start()


def paired(app, phone, **how):
    started(app, **how)
    r = app.post("/api/telegram/pair", json={}, headers=H).json["bot"]["pairing"]
    phone.write("/start " + r["link"].partition("?start=")[2])
    until(lambda: "paired" in phone.last()[1]["text"])


def text(phone):
    return phone.last()[1]["text"]


def labels(m):
    return [k["text"].removeprefix("● ") for k in m["keys"]]


def quiet(phone):
    """Everything that was said to the bot has been heard."""
    until(lambda: not [u for u in phone.updates if u["update_id"] > phone.confirmed] and phone.asked.count("getUpdates"))
    n = phone.asked.count("getUpdates")
    phone.write("·", who=999)
    until(lambda: phone.asked.count("getUpdates") >= n + 2, 6)


# ---------------------------------------------------------------- pairing

def test_a_phone_is_paired_with_a_code_that_works_once(app, phone):
    started(app)
    assert app.get("/api/state").json["bot"]["status"] == "off"
    r = app.post("/api/telegram/pair", json={}, headers=H).json["bot"]
    link = r["pairing"]["link"]
    assert link.startswith("https://t.me/tubekarigar_test_bot?start=") and len(link.partition("=")[2]) <= 64 and r["pairing"]["qr"].startswith("data:image/svg+xml") and not r["name"]
    phone.write("/start " + link.partition("=")[2])
    until(lambda: "paired" in text(phone))
    b = until(lambda: (s := app.get("/api/state").json["bot"])["status"] == "on" and s)
    assert b["name"] == "Mahmudul" and b["pairing"] is None and [c["command"] for c in phone.commands] == ["new", "videos", "status", "stop", "help"]
    phone.write("/start " + link.partition("=")[2], who=8, name="Thief")  # the same code again, from another phone
    quiet(phone)
    assert 8 not in phone.chats and app.get("/api/state").json["bot"]["name"] == "Mahmudul"


def test_wrong_and_old_codes_do_nothing(app, phone):
    started(app)
    good = app.post("/api/telegram/pair", json={}, headers=H).json["bot"]["pairing"]["link"].partition("=")[2]
    for i in range(5):
        phone.write(f"/start wrong{i}", who=8)
    until(lambda: app.get("/api/state").json["bot"]["pairing"] is None)  # five guesses are the end of that code
    app.post("/api/telegram/pair", json={}, headers=H)
    until(lambda: app.bot.state["status"] == "on" and phone.asked[-1] == "getUpdates")
    phone.write("/start " + good, who=8)
    quiet(phone)
    assert not app.get("/api/state").json["bot"]["name"] and "Pair my phone" in text_of(phone, 8)
    app.bot.code["until"] = 0
    phone.write("/start " + app.bot.code["code"])
    time.sleep(0.2)
    assert not app.get("/api/state").json["bot"]["name"]


def text_of(phone, who):
    return phone.last(who)[1]["text"]


def test_strangers_and_groups_get_no_answer_and_change_nothing(app, phone):
    paired(app, phone)
    job = film(size=20_000)
    phone.write("How bees make honey", who=8)
    phone.write("/videos", who=8)
    phone.write("How bees make honey", who=7, chat=-100, kind="supergroup")
    n = phone.last()[0]
    phone.tap("", who=8, message=n, data=f"ok:{job.id}:0", chat=7)
    phone.tap("", who=8, message=n, data=f"ok:{job.id}:0")
    quiet(phone)
    assert set(phone.chats) == {7} and phone.last()[0] == n and not phone.answers and youtube.state(job.dir) == {} and len(list_jobs()) == 1


def test_another_phone_takes_over_and_unpairing_ends_it(app, phone):
    paired(app, phone)
    code = app.post("/api/telegram/pair", json={}, headers=H).json["bot"]["pairing"]["link"].partition("=")[2]
    phone.write("/start " + code, who=9, name="Tablet")
    until(lambda: "paired" in text_of(phone, 9))
    assert "another phone" in text(phone)
    n = phone.last()[0]
    phone.write("/videos")
    quiet(phone)
    assert phone.last()[0] == n
    assert app.delete("/api/telegram", headers=H).status_code == 200
    phone.write("/videos", who=9)
    time.sleep(0.3)
    assert "paired" in text_of(phone, 9) and config.account("telegram") is None


def test_another_bot_or_a_removed_token_needs_pairing_again(app, phone):
    paired(app, phone)
    config.save_keys("telegram", {"token": "555555555:another-telegram-token-000000"}, {"state": "works"})
    assert app.bot.owner() is None
    config.save_keys("telegram", {"token": fakes.GOOD["telegram"]}, {"state": "works"})
    assert app.bot.owner()
    app.delete("/api/keys/telegram", headers=H)
    assert app.bot.owner() is None and config.account("telegram") is None


def test_without_a_token_or_internet_the_page_gets_plain_words(app, phone):
    r = app.post("/api/telegram/pair", json={}, headers=H)
    assert r.status_code == 400 and "token" in r.json["error"]
    config.save_keys("telegram", {"token": "555555555:another-telegram-token-000000"}, {"state": "works"})
    assert "BotFather" in app.post("/api/telegram/pair", json={}, headers=H).json["error"]
    services.BASE["telegram"] = "http://127.0.0.1:9"
    assert "internet" in app.post("/api/telegram/pair", json={}, headers=H).json["error"]


def test_the_token_and_the_chat_never_show(app, phone, data):
    paired(app, phone)
    s = app.get("/api/state").text
    assert fakes.GOOD["telegram"] not in s and '"chat"' not in s
    assert fakes.GOOD["telegram"] not in (data / "config.json").read_text("utf-8")


# ---------------------------------------------------------------- ordering

def test_a_topic_becomes_a_film_and_then_an_upload(app, phone, google):
    """The whole journey, with nothing but the phone."""
    paired(app, phone)
    phone.write("How bees make honey <3 & more")
    until(lambda: "New video" in text(phone))
    card = phone.last()[1]
    assert "How bees make honey <3 & more" in card["text"] and "Kind: Explain it" in card["text"] and "Make the video" in labels(card)
    app.making.go = False
    phone.tap("Make the video")
    until(lambda: "Making" in text(phone) and "1 of 9" in text(phone))
    job = Job.load(list_jobs()[-1]["id"])
    assert job.state["options"]["topic"] == "How bees make honey <3 & more" and job.state["kind"] == "topic" and job.state["language"] == "en"
    app.making.go = True
    n, m = until(lambda: (x := phone.last())[1].get("film") and x)
    assert m["text"].startswith("How bees make honey <3 & more") and "Bees <never> sleep & rest" in m["text"] and labels(m) == ["Upload to YouTube", "Not this one"]
    assert m["film"] == (job.dir / "final.mp4").read_bytes()
    until(lambda: "is ready" in phone.chats[7][n - 1]["text"] and not phone.chats[7][n - 1]["keys"])
    phone.tap("Upload to YouTube")
    until(lambda: "Before it goes up" in text(phone))
    m = phone.last()[1]
    assert "River Stories" in m["text"] and "Only you" not in m["text"] and "only you" in m["text"] and "“Boat” by Ann" in m["text"] and not google.videos and not youtube.state(job.dir)
    phone.tap("No, not for children: upload")
    until(lambda: "is on River Stories. Only you can see it." in text(phone))
    assert len(google.videos) == 1 and youtube.state(job.dir)["details"]["kids"] is False and youtube.state(job.dir)["details"]["privacy"] == "private"
    phone.tap("Make it public")
    until(lambda: "watched it to the end" in text(phone))
    assert google.videos[youtube.state(job.dir)["video"]]["meta"]["status"]["privacyStatus"] == "private"  # one tap is not enough
    phone.tap("Yes, make it public")
    until(lambda: "Everyone can see it." in text(phone))
    assert google.videos[youtube.state(job.dir)["video"]]["meta"]["status"]["privacyStatus"] == "public"
    phone.tap("Make it private")
    until(lambda: "Only you can see it." in text(phone))


def test_an_upload_starts_only_with_an_answer_about_children(app, phone, google):
    paired(app, phone)
    job = film(size=20_000)
    for data in (f"ok:{job.id}", f"ok:{job.id}:", f"ok:{job.id}:2", f"ok:{job.id}:yes", "ok:20260101-000000-aaaa:0", "ok:../../x:0", "zz", ":", "c:", "c:go", "c:s:99999", f"set:{job.id}:public", f"set:{job.id}:x"):
        phone.tap("", message=phone.last()[0], data=data)
    quiet(phone)
    assert not google.videos and youtube.state(job.dir) == {} and len(phone.answers) == 13 and not app.publisher.busy(job.id)
    phone.write("/videos")
    until(lambda: "latest videos" in text(phone))
    (job.dir / "poster.jpg").write_bytes(fakes.picture(1, 900, 600))
    phone.tap("Show 1")
    until(lambda: phone.last()[1].get("film"))
    phone.tap("Not this one")
    until(lambda: not phone.last()[1]["keys"])
    assert not google.videos


def test_everything_can_be_chosen_with_buttons(app, phone):
    paired(app, phone)
    phone.write("Rivers of the world")
    until(lambda: "New video" in text(phone))
    phone.tap("Normal video")
    until(lambda: "wide" in text(phone) and "Length: about 4 minutes" in text(phone))
    phone.tap("Length")
    until(lambda: "2 hours" in labels(phone.last()[1]) or "More ›" in labels(phone.last()[1]))
    phone.tap("10 minutes")
    until(lambda: "about 10 minutes" in text(phone))
    phone.tap("Kind")
    until(lambda: "Top list" in labels(phone.last()[1]) and "My own idea" not in labels(phone.last()[1]))
    phone.tap("Top list")
    until(lambda: "Kind: Top list" in text(phone))
    phone.tap("Language")
    until(lambda: "More ›" in labels(phone.last()[1]))
    first = labels(phone.last()[1])
    phone.tap("More ›")
    until(lambda: "‹ Back a page" in labels(phone.last()[1]))
    assert not set(first[:8]) & set(labels(phone.last()[1])[:8])
    phone.write("bang")  # typed instead of pressed
    until(lambda: "Language: Bangla" in text(phone) and "Voice: Nabanita" in text(phone))
    phone.tap("Voice")
    until(lambda: any("Pradeep" in x for x in labels(phone.last()[1])))
    phone.tap(next(x for x in labels(phone.last()[1]) if "Pradeep" in x))
    until(lambda: "Voice: Pradeep" in text(phone))
    phone.tap("On screen")
    until(lambda: "AI pictures" in labels(phone.last()[1]))
    phone.tap("AI pictures")
    until(lambda: "On screen: AI pictures, like a real photo" in text(phone))
    phone.tap("Look")
    until(lambda: "Watercolour" in labels(phone.last()[1]))
    phone.tap("Watercolour")
    until(lambda: "watercolour" in text(phone))
    phone.tap("Make the video")
    until(lambda: list_jobs())
    s = list_jobs()[-1]
    assert (s["format"], s["language"], s["options"]["voice"], s["options"]["kind"], s["options"]["seconds"], s["options"]["show"], s["options"]["look"]) == ("long", "bn", "bn-BD-PradeepNeural", "list", 600, "ai", "paint")
    until(lambda: phone.last()[1].get("film"))
    phone.write("Another one")  # the next question starts with the last choices
    until(lambda: "wide" in text(phone) and "watercolour" in text(phone))


def test_own_words_are_kept_and_long_ones_arrive_in_pieces(app, phone):
    paired(app, phone, writing=False)
    phone.write("সকালে নদীতে নৌকা ছাড়ে। জেলেরা মাছ ধরে।")
    until(lambda: "Language: Bangla" in text(phone))
    assert "Read exactly as you wrote it" in text(phone) and "Kind" not in text(phone) and "Write it for me instead" not in labels(phone.last()[1])
    a, b = "The river flows. " * 235, "And it reaches the sea."
    phone.write(a.strip())
    phone.write(b)
    until(lambda: f"{len(a.strip()) + 1 + len(b):,} letters" in text(phone))
    phone.tap("Make the video")
    until(lambda: list_jobs())
    assert list_jobs()[-1]["kind"] == "words" and list_jobs()[-1]["options"]["text"].endswith(b)


def test_a_topic_can_be_read_as_it_is(app, phone):
    paired(app, phone)
    phone.write("Bees dance to talk.")
    until(lambda: "Read my exact words instead" in labels(phone.last()[1]))
    phone.tap("Read my exact words instead")
    until(lambda: "Read exactly as you wrote it" in text(phone))
    phone.tap("Write it for me instead")
    until(lambda: "Kind: Explain it" in text(phone))
    phone.tap("Cancel")
    until(lambda: text(phone) == "Cancelled.")
    assert not list_jobs()


def test_one_video_at_a_time_and_stop_and_continue(app, phone):
    paired(app, phone)
    app.making.go = False
    phone.write("First")
    until(lambda: "New video" in text(phone))
    phone.tap("Make the video")
    until(lambda: "Making First" in text(phone))
    phone.write("Second")
    until(lambda: "Second" in text(phone))
    phone.tap("Make the video")
    until(lambda: any("already being made" in a["text"] and a["show_alert"] for a in phone.answers))
    assert "Second" in text(phone) and "Make the video" in labels(phone.last()[1])  # the question stays, for later
    phone.write("/status")
    until(lambda: "Making First" in text(phone))
    phone.tap("Stop")
    until(lambda: "is stopped" in text(phone))
    app.making.go = True
    phone.tap("Continue")
    until(lambda: phone.last()[1].get("film"))
    assert len(list_jobs()) == 1
    phone.write("/stop")
    until(lambda: "Nothing is being made" in text(phone))


def test_a_failed_video_says_why_and_can_go_on(app, phone):
    paired(app, phone)
    app.making.fail = "No <voice> answered & the internet is gone."
    phone.write("Rivers")
    until(lambda: "New video" in text(phone))
    phone.tap("Make the video")
    until(lambda: "No <voice> answered & the internet is gone." in text(phone))
    app.making.fail = ""
    phone.tap("Continue")
    until(lambda: phone.last()[1].get("film"))


def test_buttons_from_before_a_restart_say_so(app, phone):
    paired(app, phone)
    phone.write("Rivers")
    until(lambda: "New video" in text(phone))
    app.bot.cards.clear()
    phone.tap("Make the video")
    until(lambda: any("Send the topic again" in a["text"] for a in phone.answers))
    assert not list_jobs()


def test_other_messages_get_a_short_answer(app, phone):
    paired(app, phone)
    for said, answer in (("👍", "I understand words"), ("/new", "What is your video about"), ("/nonsense", "Send me a topic"), ("/help@tubekarigar_test_bot", "Send me a topic"), ("/videos", "no videos yet"), ("/status", "Nothing is being made"), ("/new Trees", "Trees")):
        n = phone.last()[0]
        phone.write(said)
        until(lambda: phone.last()[0] > n)
        assert answer in text(phone), said


# ---------------------------------------------------------------- trouble

def test_a_film_waits_for_the_internet_and_is_sent_once(app, phone):
    paired(app, phone)
    phone.write("Rivers")
    until(lambda: "New video" in text(phone))
    phone.trouble = {"sendVideo": [429, 500]}
    phone.tap("Make the video")
    until(lambda: phone.last()[1].get("film"), 30)
    time.sleep(0.3)
    assert sum("film" in m for m in phone.chats[7].values()) == 1


def test_listening_goes_on_after_every_kind_of_trouble(app, phone, monkeypatch):
    paired(app, phone)
    monkeypatch.setattr(app.bot.wake, "wait", lambda s=0: time.sleep(0.01))
    phone.trouble["getUpdates"] = [502, "cut", 409, 429, "cut", 500]
    until(lambda: not phone.trouble["getUpdates"])
    phone.write("/status")
    until(lambda: "Nothing is being made" in text(phone))
    phone.trouble["getUpdates"] = [409] * 6
    until(lambda: "Another program" in app.bot.state["error"])
    until(lambda: app.bot.state == {"status": "on", "error": ""})
    phone.token = "1:changed"  # taken back at BotFather
    until(lambda: "BotFather" in app.bot.state["error"])


def test_the_phone_hears_what_happened_while_the_app_closed(app, phone):
    job = film(size=20_000)
    (job.dir / "poster.jpg").write_bytes(fakes.picture(1, 900, 600))
    bots.note(job, card=5)
    other = film(size=20_000)  # made on the computer, long ago
    config.save_keys("telegram", {"token": fakes.GOOD["telegram"]}, {"state": "works"})
    config.save_account("telegram", {"chat": 7, "name": "M", "bot": "b", "bot_id": fakes.GOOD["telegram"].partition(":")[0], "since": 1.0})
    started(app, token=False)
    until(lambda: phone.last()[1].get("film"))
    time.sleep(0.2)
    assert len(phone.chats[7]) == 1 and bots.note(job)["film"] and not bots.note(other)


def test_an_upload_started_on_the_page_is_told_too(app, phone, google):
    paired(app, phone)
    job = film(size=20_000)
    google.refuse["videos"] = (403, "quotaExceeded")
    from test_youtube import ANSWERS
    assert app.post(f"/api/jobs/{job.id}/upload", json=ANSWERS, headers=H).status_code == 200
    until(lambda: "did not finish" in text(phone))
    google.refuse.clear()
    phone.tap("Continue")
    until(lambda: "is on River Stories" in text(phone))
    assert len(google.videos) == 1


def test_a_long_film_says_on_the_phone_what_youtube_asks_for(app, phone, google):
    paired(app, phone)
    for minutes, warned in ((5, False), (20, True)):
        app.bot.review(film(pieces=minutes, seconds=60))
        until(lambda: "Before it goes up" in text(phone))
        assert ("youtube.com/verify" in text(phone)) == warned


def test_an_upload_that_may_have_arrived_is_sent_again_only_after_you_looked(app, phone, google):
    paired(app, phone)
    google.trouble = ["", "", "", "drop and expire"]
    job = film()
    (job.dir / "poster.jpg").write_bytes(fakes.picture(1, 900, 600))
    app.bot.out.put(("film", job.id))
    until(lambda: phone.last()[1].get("film"))
    phone.tap("Upload to YouTube")
    until(lambda: "Before it goes up" in text(phone))
    phone.tap("No, not for children: upload")
    until(lambda: "Look in YouTube Studio" in text(phone))
    assert len(google.videos) == 1 and labels(phone.last()[1]) == ["It is not there: Send it again"]
    phone.tap("It is not there: Send it again")
    until(lambda: "is on River Stories. Only you can see it." in text(phone))
    assert len(google.videos) == 2 and not youtube.state(job.dir)["unsure"]


def test_big_films_come_as_a_smaller_copy(app, phone, monkeypatch, data):
    paired(app, phone, channel=False)
    job = film(size=20_000)
    util.run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=3,noise=alls=40:allf=t", "-f", "lavfi", "-i", "sine=d=3", "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "8M", "-c:a", "aac", "-shortest", job.dir / "final.mp4"])
    util.run_ffmpeg(["-i", job.dir / "final.mp4", "-frames:v", "1", job.dir / "poster.jpg"])
    util.write_json(job.dir / "voice.json", {"duration": 3.0, "scenes": []})
    monkeypatch.setattr(bots, "MOST", 1_000_000)
    assert (job.dir / "final.mp4").stat().st_size > 1_000_000
    app.bot.out.put(("film", job.id))
    m = until(lambda: phone.last()[1].get("film") and phone.last()[1])
    assert len(m["film"]) <= 1_000_000 and "smaller copy" in m["text"] and "connect your YouTube channel" in m["text"] and not m["keys"]
    until(lambda: not list((data / "cache" / "phone").iterdir()))  # the copy is thrown away afterwards
    util.write_json(job.dir / "voice.json", {"duration": 7200.0, "scenes": []})  # hours: too long even for that
    app.bot.out.put(("film", job.id))
    assert "Watch it on the computer" in until(lambda: phone.last()[1].get("photo") and phone.last()[1])["text"]


@pytest.mark.parametrize("seconds, words", [(30, "30 seconds"), (60, "1 minute"), (90, "90 seconds"), (180, "3 minutes"), (3600, "1 hour"), (7200, "2 hours"), (5400, "1 hour 30 minutes")])
def test_lengths_read_well(seconds, words):
    assert bots.long(seconds) == words


@pytest.mark.parametrize("said, now, language", [("How bees make honey", "bn", "en"), ("নদী", "en", "bn"), ("iPhone এর গল্প কী", "en", "bn"), ("Kaffee", "de", "de"), ("日本の歴史", "en", "ja"), ("中国历史", "en", "zh"), ("یہ میری کہانی ہے", "en", "ur"), ("Здраво, ово је мој глас", "en", "sr"),
                                                ("Это мой голос", "bn", "ru"), ("123", "bn", "bn"), ("आहे माझा आवाज", "en", "mr"), ("मेरी आवाज़", "en", "hi")])
def test_the_language_of_a_topic(said, now, language):
    from tubekarigar.languages import language_of
    assert language_of(said, now) == language
