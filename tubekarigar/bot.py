"""The Telegram bot: order, watch and approve videos from your phone.

It obeys one private chat only: the one that was paired with a one-time code. Everybody else gets no answer. It works while this app is open.
The Bot API was read in December 2026: https://core.telegram.org/bots/api"""
from __future__ import annotations

import hmac
import html
import json
import queue
import secrets
import threading
import time

import requests

from . import APP_NAME, config, maker, painter, thumb, writer, youtube
from .captions import SHAPE
from .jobs import Job, Worker, list_jobs
from .languages import LANGUAGES, VOICES, language_of
from .services import BASE, _json, call
from .util import DATA, Problem, log, read_json, redact, run_ffmpeg, write_json

COMMANDS = [("new", "Make a video"), ("videos", "Your latest videos"), ("status", "What is happening now"), ("stop", "Stop the video that is being made"), ("help", "What this bot can do")]
HOLD = 25             # seconds that Telegram may keep a question for news open
CODE_MINUTES = 10
MOST = 49_000_000     # a bot may send files of up to 50 MB
STEPS = {"script": "Script", "voice": "Voice", "pictures": "Pictures", "render": "Film"}
SEEN_BY = {"private": "Only you can see it.", "unlisted": "Anyone with the link can see it.", "public": "Everyone can see it."}
PAGE = 8              # choices on one page of a menu
OLD = "These buttons are from an earlier time. Send the topic again."
AWAY = "Telegram cannot be reached. Check the internet, then try again."


class Refused(Exception):
    """Telegram said no."""

    def __init__(self, code: int, why: str, wait: int = 0):
        super().__init__(f"{code}: {why}")
        self.code, self.why, self.wait = code, why, wait


def e(text) -> str:
    return html.escape(str(text or ""), quote=False)


def cut(text: str, most: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= most else text[:most - 1].rstrip() + "…"


def long(seconds: float) -> str:
    s = round(seconds)
    if s < 120 and s != 60:
        return f"{s} seconds"
    h, m = divmod(round(s / 60), 60)
    return " ".join(x for x in (f"{h} hour{'s' if h > 1 else ''}" if h else "", f"{m} minute{'s' if m > 1 else ''}" if m else "") if x)


def key(text: str, data: str = "", url: str = "") -> dict:
    return {"text": text, **({"url": url} if url else {"callback_data": data})}


def note(job: Job, **kw) -> dict:
    """What the chat already knows about a video, kept beside it."""
    d = read_json(job.dir / "telegram.json") or {}
    if kw:
        d.update(kw)
        write_json(job.dir / "telegram.json", d)
    return d


class Bot:
    def __init__(self, worker: Worker, publisher: youtube.Publisher):
        self.worker, self.publisher = worker, publisher
        self.state = {"status": "off", "error": ""}
        self.code: dict | None = None
        self.cards: dict[int, dict] = {}   # questions about a new video, by message
        self.live: dict[str, dict] = {}    # videos whose progress is shown
        self.going: dict[str, dict] = {}   # uploads whose progress is shown
        self.out: queue.Queue = queue.Queue()
        self.wake, self.over, self.lock = threading.Event(), threading.Event(), threading.RLock()
        self.pause = 4.0                   # seconds between two looks at the progress
        self.threads = [threading.Thread(target=self._listen_loop, name="telegram-listen", daemon=True), threading.Thread(target=self._tell_loop, name="telegram-tell", daemon=True)]
        worker.finished.append(self.film_ended)
        publisher.finished.append(self.upload_ended)

    # ------------------------------------------------------------ life

    def start(self) -> None:
        for s in list_jobs():  # what happened while the app was closing
            if not (job := Job.load(s["id"])) or not (known := read_json(job.dir / "telegram.json")):
                continue
            if s["status"] in ("queued", "running") and known.get("card"):
                self.live[job.id] = {"message": known["card"], "text": ""}
            elif s["status"] == "review" and known.get("card") and not known.get("film"):
                self.out.put(("film", job.id))
            if known.get("sending") and not known.get("there") and youtube.state(job.dir).get("status") in youtube.ACTIVE:
                self.going[job.id] = {"message": known["sending"], "text": ""}
        for t in self.threads:
            t.start()

    def stop(self) -> None:
        self.over.set()
        self.wake.set()
        self.out.put(None)

    def token(self) -> str:
        return config.keys("telegram").get("token") or ""

    def owner(self) -> dict | None:
        """The paired chat. It belongs to one bot; with another token it has to be paired again."""
        a, token = config.account("telegram"), self.token()
        return a if a and token and a.get("bot_id") == token.partition(":")[0] else None

    def pairing(self) -> dict | None:
        c = self.code
        return c if c and time.time() < c["until"] else None

    def shown(self) -> dict:
        a, c = self.owner(), self.pairing()
        return {**self.state, "name": a["name"] if a else "", "bot": (a or c or {}).get("bot", ""), "since": a["since"] if a else None,
                "pairing": {k: c[k] for k in ("link", "qr", "until")} if c else None}

    # ------------------------------------------------------------ talking to Telegram

    def ask(self, method: str, files=None, patience: float = 30, tries: int = 3, **data):
        """One question to Telegram. files: a function that opens them, because every new try needs them from the start."""
        token = self.token()
        if not token:
            raise Refused(401, "no token")
        for i in range(tries):
            opened = files() if files else None
            how = {"data": {k: v if isinstance(v, str) else json.dumps(v) for k, v in data.items()}, "files": opened} if opened else {"json": data}
            try:
                r = call("POST", f"{BASE['telegram']}/bot{token}/{method}", timeout=(8, patience), **how)
            finally:
                for f in (opened or {}).values():
                    if hasattr(f[1], "close"):
                        f[1].close()
            d = _json(r)
            if r.ok and d.get("ok"):
                return d.get("result")
            wait = int((d.get("parameters") or {}).get("retry_after") or 0)
            if (r.status_code == 429 or r.status_code >= 500) and i + 1 < tries and wait <= 60:
                self.over.wait(max(wait, 2))
                continue
            raise Refused(r.status_code, str(d.get("description") or ""), wait)

    def say(self, text: str, keys: list | None = None, chat: int | None = None) -> int:
        a = self.owner()
        chat = chat or (a or {}).get("chat")
        if not chat:
            return 0
        return self.ask("sendMessage", chat_id=chat, text=text[:4000], parse_mode="HTML", link_preview_options={"is_disabled": True},
                        **({"reply_markup": {"inline_keyboard": keys}} if keys else {}))["message_id"]

    def rewrite(self, message: int, text: str, keys: list | None = None) -> bool:
        """Change a message that is already there. False when it is gone."""
        if not (a := self.owner()):
            return False
        try:
            self.ask("editMessageText", chat_id=a["chat"], message_id=message, text=text[:4000], parse_mode="HTML", link_preview_options={"is_disabled": True}, reply_markup={"inline_keyboard": keys or []})
        except Refused as x:
            if x.code == 400 and "not modified" in x.why:
                return True
            if x.code == 400:
                return False
            raise
        return True

    def rekey(self, message: int, keys: list | None = None) -> None:
        """Change only the buttons, also under a film."""
        if a := self.owner():
            try:
                self.ask("editMessageReplyMarkup", chat_id=a["chat"], message_id=message, reply_markup={"inline_keyboard": keys or []})
            except Refused as x:
                if x.code != 400:
                    raise

    # ------------------------------------------------------------ pairing

    def pair(self) -> dict:
        """Called by the page. Makes a code that works once, and only for a few minutes."""
        token = self.token()
        if not token:
            raise Problem("Add the bot token first.")
        try:
            me = self.ask("getMe", tries=2)
            if not self.owner():
                self.ask("deleteWebhook", drop_pending_updates=True)  # old messages may hold old codes
        except Refused as x:
            raise Problem("Telegram does not know this token any more. Copy it again from BotFather." if x.code in (401, 404) else f"Telegram answered with error {x.code}. Try again.") from None
        except requests.RequestException:
            raise Problem(AWAY) from None
        import segno
        code = secrets.token_urlsafe(18)
        link = f"https://t.me/{me['username']}?start={code}"
        self.code = {"code": code, "until": time.time() + CODE_MINUTES * 60, "wrong": 0, "bot": me["username"], "bot_id": token.partition(":")[0], "link": link,
                     "qr": segno.make(link, error="m").svg_data_uri(scale=6, border=3, dark="#0a0708", light="#ffffff")}
        self.wake.set()
        return self.shown()

    def forget(self) -> None:
        config.save_account("telegram", None)
        self.code = None
        self.cards.clear()
        self.live.clear()
        self.going.clear()
        self.wake.set()

    def _try_code(self, given: str, who: dict) -> bool:
        with self.lock:
            c = self.pairing()
            if not c or c["bot_id"] != self.token().partition(":")[0]:
                return False
            if not hmac.compare_digest(given.encode(), c["code"].encode()):
                c["wrong"] += 1
                if c["wrong"] >= 5:
                    self.code = None
                return False
            self.code = None  # it works once
            before = self.owner()
            config.save_account("telegram", {"chat": who["id"], "name": cut(who.get("first_name") or who.get("username") or "your phone", 60), "bot": c["bot"], "bot_id": c["bot_id"], "since": time.time()})
        if before and before["chat"] != who["id"]:
            try:
                self.say("This bot now obeys another phone.", chat=before["chat"])
            except (Refused, requests.RequestException):
                pass
        return True

    # ------------------------------------------------------------ listening

    def _trouble(self, status: str, error: str = "", wait: float = 0) -> None:
        self.state = {"status": status, "error": error}
        if wait:
            self.wake.wait(wait)
            self.wake.clear()

    def _listen_loop(self) -> None:
        offset, ready_for, heard_for, bad = 0, "", "", 0
        while not self.over.is_set():
            token = self.token()
            if not token or not (self.owner() or self.pairing()):
                ready_for = ""
                self._trouble("off", wait=30)
                continue
            try:
                if token != ready_for:
                    self.ask("deleteWebhook")  # with one set, a bot cannot ask for its messages
                    self.ask("setMyCommands", commands=[{"command": c, "description": d} for c, d in COMMANDS])
                    ready_for = token
                    if heard_for != token:
                        offset, heard_for = 0, token
                news = self.ask("getUpdates", patience=HOLD + 15, tries=1, offset=offset, limit=50, timeout=HOLD, allowed_updates=["message", "callback_query"])
                self._trouble("on")
                bad = 0
                if token != self.token():
                    continue
                for u in news:
                    offset = u["update_id"] + 1
                    try:
                        self.hear(u)
                    except (Refused, requests.RequestException) as x:
                        log.warning("an answer could not be sent to the phone: %s", redact(x))
                    except Exception:
                        log.exception("a message from the phone could not be handled")
            except Refused as x:
                bad += 1
                if x.code in (401, 403, 404):
                    ready_for = ""
                    self._trouble("trouble", "Telegram does not know this bot any more. Copy the token again from BotFather and save it here.", 300)
                elif x.code == 409:
                    self._trouble("trouble" if bad > 3 else "on", "Another program is using this bot at the same time. Close it, or make a new bot for this app." if bad > 3 else "", 5 if bad < 4 else 20)
                else:
                    self._trouble("trouble", f"Telegram answered with error {x.code}. The bot tries again by itself.", max(x.wait, 10))
            except requests.RequestException:
                bad += 1
                self._trouble("offline", "Telegram cannot be reached right now. The bot tries again by itself.", min(60, 2 ** bad))
            except Exception:
                log.exception("the bot stumbled")
                self._trouble("trouble", "Something unexpected went wrong. Details are in data/logs/app.log.", 30)

    def hear(self, u: dict) -> None:
        a = self.owner()
        if q := u.get("callback_query"):
            m = q.get("message") or {}
            if not a or q["from"]["id"] != a["chat"] or (m.get("chat") or {}).get("id") != a["chat"]:
                return
            text, loud = "", False
            try:
                text = self.press(str(q.get("data") or ""), m["message_id"]) or ""
            except Problem as x:
                text, loud = str(x), True
            except requests.RequestException:
                text, loud = AWAY, True
            finally:
                if loud and len(text) > 200:
                    self.say(e(text))
                    text, loud = "", False
                try:
                    self.ask("answerCallbackQuery", callback_query_id=q["id"], text=text[:200], show_alert=loud)
                except Refused as x:  # pressed long ago, while the app was closed
                    log.info("a button could not be answered: %s", x)
            return
        m = u.get("message") or {}
        who = m.get("from") or {}
        if (m.get("chat") or {}).get("type") != "private" or not who.get("id") or who.get("is_bot"):
            return
        text = str(m.get("text") or m.get("caption") or "")
        word, _, rest = text.partition(" ")
        if word == "/start" and rest.strip() and self._try_code(rest.strip(), who):
            return self.welcome("<b>Your phone is paired.</b> From now on this bot obeys only you.")
        if not a or who["id"] != a["chat"] or m["chat"]["id"] != a["chat"]:
            if not a and word == "/start":
                self.say(f"This bot is not paired yet. On the computer, open {APP_NAME}, then Setup, then Telegram bot, and press “Pair my phone”.", chat=m["chat"]["id"])
            return  # strangers get no answer
        self.listen(text)

    def welcome(self, first: str = "") -> None:
        can = bool(writer.ready())
        self.say("\n\n".join(x for x in (first or f"<b>{APP_NAME}</b>", ("Send me a topic, for example: <i>How bees make honey</i>. Or paste your own words, and they are read exactly as you wrote them." if can else
                 "Paste the words for your video, and they are read exactly as you wrote them. To send only a topic, first add a free Gemini key under Setup on the computer."),
                 "The film comes here when it is ready. Nothing goes to YouTube before you press the button for it.",
                 "/new  make a video\n/videos  your latest videos\n/status  what is happening now\n/stop  stop the video that is being made",
                 f"Your computer does the work, so it must be on and {APP_NAME} must be open.") if x))

    def listen(self, text: str) -> None:
        text = text.strip()
        if text.startswith("/"):
            word, _, rest = text.partition(" ")
            word = word[1:].partition("@")[0].lower()
            if word == "new" and rest.strip():
                return self.new_card(rest.strip())
            return {"new": lambda: self.say("What is your video about? Send me a topic, or paste your own words."), "videos": self.videos, "status": self.status, "stop": self.halt}.get(word, self.welcome)()
        if not any(c.isalnum() for c in text):
            self.say("I understand words. Send me a topic, or paste the text for your video.")
            return
        last = max(self.cards, default=0)
        card = self.cards.get(last)
        if card and card["menu"] == "language" and len(text) < 40:  # typed instead of pressed
            found = [k for k, v in LANGUAGES.items() if text.lower() in f"{v.name} {v.native}".lower()]
            if found:
                card.update(options=found, start=0)
                if len(found) == 1:
                    self.choose(card, found[0])
                return self.show(last)
        if card and card["long"] and time.time() - card["at"] < 4:  # Telegram cuts a long text into several messages
            card.update(text=f"{card['text']}\n{text}", at=time.time(), long=len(text) > 3500)
            return self.show(last)
        self.new_card(text)

    # ------------------------------------------------------------ a new video

    def new_card(self, text: str) -> None:
        s, before = config.settings(), [j for j in list_jobs()][-1:]
        language = language_of(text, s["video_language"] or "en")
        o = before[0].get("options") or {} if before else {}
        fmt = before[0]["format"] if before else "short"
        card = {"text": text, "long": len(text) > 3500, "at": time.time(), "mode": "topic" if len(text) <= 400 and writer.ready() else "words", "format": fmt, "kind": "explain", "seconds": writer.LENGTHS[fmt][1],
                "language": language, "voice": self.voice_for(language), "show": o.get("show") if o.get("show") in maker.SHOWS else "photos", "look": o.get("look") if o.get("look") in painter.LOOKS else "photo", "menu": "", "options": [], "start": 0}
        message = self.say(*self.drawn(card))
        self.cards[message] = card
        for old in sorted(self.cards)[:-20]:
            self.cards.pop(old)

    @staticmethod
    def voice_for(language: str) -> str:
        chosen = config.settings()["voices"].get(language)
        return chosen if VOICES.get(chosen, {}).get("language") == language else next(k for k, v in VOICES.items() if v["language"] == language)

    def drawn(self, c: dict) -> tuple[str, list]:
        topic, voice = c["mode"] == "topic", VOICES[c["voice"]]
        lines = ["<b>New video</b>", f"<i>{e(cut(c['text'], 300))}</i>", ""]
        if not topic:
            lines.append(f"Read exactly as you wrote it: {len(c['text']):,} letters")
        lines += [f"Shape: {'Shorts, tall' if c['format'] == 'short' else 'Normal video, wide'}", *([f"Length: about {long(c['seconds'])}", f"Kind: {writer.KINDS[c['kind']][0]}"] if topic else []),
                  f"Language: {LANGUAGES[c['language']].name}", f"Voice: {voice['name']}, {voice['label']}",
                  f"On screen: {maker.SHOWS[c['show']]}" + (f", {painter.LOOKS[c['look']][0].lower()}" if c["show"] == "ai" else "")]
        if c["menu"]:
            names, now, page = self.names(c["menu"]), c[c["menu"]], c["options"][c["start"]:c["start"] + PAGE]
            keys = [[key(("● " if o == now else "") + names[o], f"c:s:{c['start'] + i}")] for i, o in enumerate(page)]
            if c["menu"] == "language":
                lines += ["", "Choose a language, or type its name."]
            more = [key("‹ Back a page", f"c:n:{max(0, c['start'] - PAGE)}")] if c["start"] else []
            more += [key("More ›", f"c:n:{c['start'] + PAGE}")] if c["start"] + PAGE < len(c["options"]) else []
            return "\n".join(lines), [*keys, *([more] if more else []), [key("Done", "c:b")]]
        keys = [[key(("● " if c["format"] == f else "") + n, f"c:f:{f}") for f, n in (("short", "Shorts"), ("long", "Normal video"))]]
        if topic:
            keys.append([key("Length", "c:m:seconds"), key("Kind", "c:m:kind")])
        keys += [[key("Language", "c:m:language"), key("Voice", "c:m:voice")], [key("On screen", "c:m:show"), *([key("Look", "c:m:look")] if c["show"] == "ai" else [])]]
        if topic or (len(c["text"]) <= 400 and writer.ready()):
            keys.append([key("Read my exact words instead" if topic else "Write it for me instead", "c:w")])
        return "\n".join(lines), [*keys, [key("Make the video", "c:go")], [key("Cancel", "c:x")]]

    @staticmethod
    def names(menu: str) -> dict:
        return {"seconds": {s: long(s) for f in writer.LENGTHS.values() for s in f}, "kind": {k: v[0] for k, v in writer.KINDS.items()}, "show": maker.SHOWS, "look": {k: v[0] for k, v in painter.LOOKS.items()},
                "language": {k: f"{v.name}, {v.native}" if v.name != v.native else v.name for k, v in LANGUAGES.items()}, "voice": {k: f"{v['name']}, {v['label']}" for k, v in VOICES.items()}}[menu]

    def choose(self, c: dict, value) -> None:
        c[c["menu"]] = value
        if c["menu"] == "language":
            c["voice"] = self.voice_for(value)
        c["menu"] = ""

    def show(self, message: int) -> None:
        self.rewrite(message, *self.drawn(self.cards[message]))

    def press_card(self, message: int, what: str, value: str) -> str | None:
        c = self.cards.get(message)
        if not c:
            self.rekey(message)
            raise Problem(OLD)
        if what == "x":
            self.cards.pop(message)
            self.rewrite(message, "Cancelled.")
            return None
        if what == "go":
            job = maker.order(self.worker, {**{k: c[k] for k in ("format", "voice", "mode", "kind", "seconds", "show", "look")}, "topic": c["text"], "text": c["text"]})
            self.cards.pop(message)
            note(job, card=message)
            self.live[job.id] = {"message": message, "text": ""}
            self.tick()
            return "Started"
        if what == "f" and value in ("short", "long"):
            c.update(format=value, seconds=writer.LENGTHS[value][1])
        elif what == "w":
            c["mode"] = "words" if c["mode"] == "topic" else "topic"
        elif what == "m":
            recent = [l for l in dict.fromkeys([c["language"], *config.settings()["voices"], "en"]) if l in LANGUAGES]
            options = {"seconds": lambda: list(writer.LENGTHS[c["format"]]), "kind": lambda: [k for k in writer.KINDS if k != "own"], "show": lambda: list(maker.SHOWS), "look": lambda: list(painter.LOOKS),
                       "language": lambda: [*recent, *(l for l in LANGUAGES if l not in recent)], "voice": lambda: [k for k, v in VOICES.items() if v["language"] == c["language"]]}.get(value)
            if options:
                c.update(menu=value, options=options(), start=0)
        elif what == "n" and value.isdigit() and int(value) < len(c["options"]):
            c["start"] = int(value)
        elif what == "s" and value.isdigit() and c["menu"] and int(value) < len(c["options"]):
            self.choose(c, c["options"][int(value)])
        elif what == "b":
            c["menu"] = ""
        self.show(message)
        return None

    # ------------------------------------------------------------ buttons

    def press(self, data: str, message: int) -> str | None:
        """What a button does. The words that come back are shown for a moment."""
        what, _, rest = data.partition(":")
        if what == "c":
            return self.press_card(message, *(rest.split(":", 1) + [""])[:2])
        jid, _, value = rest.partition(":")
        job = Job.load(jid)
        if not job:
            raise Problem("This video is no longer on the computer.")
        name = e(job.state["title"])
        if what == "stop":
            self.worker.cancel(jid)
            return "Stopping"
        if what == "go":
            if job.state["status"] not in ("failed", "stopped") or youtube.state(job.dir).get("video"):
                raise Problem("There is nothing to continue here.")
            self.worker.submit(job)
            note(job, card=message)
            self.live[jid] = {"message": message, "text": ""}
            return "It goes on"
        if job.state["status"] != "review":
            raise Problem("This video is not finished yet.")
        if what == "see":
            self.out.put(("film", jid))
            return "The film is on its way"
        if what == "no":
            self.rekey(message)
            return "It stays on your computer. /videos finds it again."
        if what == "up":
            self.review(job)
            return None
        if what == "ok" and value in ("0", "1"):
            if youtube.state(job.dir).get("unsure"):
                self.send_upload(job)
                return None
            thumb.ready(job)
            self.publisher.approve(job, {**youtube.suggested(job), "kids": value == "1", "privacy": "private", "publish_at": ""})
            note(job, sending=message, there=False)
            self.going[jid] = {"message": message, "text": ""}
            return "Approved"
        if what in ("on", "sure"):
            if what == "on":
                self.publisher.carry_on(job)
            else:  # you looked in YouTube Studio, and it is not there
                st = youtube.state(job.dir)
                if not st.get("unsure"):
                    raise Problem("There is nothing to continue here.")
                youtube.same_channel(st)
                self.publisher.approve(job, {**youtube.suggested(job), **(st.get("details") or {}), "sure": True})
            note(job, sending=message)
            self.going[jid] = {"message": message, "text": ""}
            return "It goes on"
        if what == "halt":
            self.publisher.cancel(jid)
            return "Stopping"
        if what == "ask" and value in SEEN_BY:
            self.rewrite(message, f"<b>{name}</b>\n\n" + ("Everyone will be able to see it. Have you watched it to the end?" if value == "public" else "Anyone who has the link will be able to see it."),
                         [[key("Yes, make it public" if value == "public" else "Yes, share it by link", f"set:{jid}:{value}")], [key("Back", f"back:{jid}")]])
            return None
        if what in ("set", "back"):
            if what == "set":
                youtube.set_privacy(job.dir, value)
            self.rewrite(message, *self.there(job))
            return None
        raise Problem(OLD)

    def film_keys(self, job: Job) -> list:
        up = youtube.shown(job.dir) or {}
        if up.get("video"):
            return [[key("Watch on YouTube", url=up["url"])]]
        if up.get("status") in youtube.ACTIVE or not youtube.account():
            return []
        return [[key("Upload to YouTube", f"up:{job.id}")], [key("Not this one", f"no:{job.id}")]]

    def review(self, job: Job) -> None:
        """Everything that will be public one day, before you approve it."""
        channel = youtube.account()
        if not channel:
            raise Problem("Connect your YouTube channel first: on the computer, under Setup.")
        if youtube.state(job.dir).get("video"):
            raise Problem("This video is already on YouTube. It is never sent twice.")
        d = youtube.suggested(job)
        claims = (read_json(job.dir / "script.json") or {}).get("check_claims") or []
        self.say("\n".join(x for x in (
            "<b>Before it goes up</b>", f"Channel: {e(channel['name'])}", f"Title: {e(d['title'])}", f"Description: {e(cut(d['description'], 500))}", f"Tags: {e(', '.join(d['tags'])) or 'none'}",
            "Who may watch: only you. You can change that afterwards.", "YouTube tells viewers that it shows realistic AI pictures." if d["synthetic"] else "",
            "\n<b>Facts to check yourself</b>\n" + "\n".join(f"• {e(cut(c, 160))}" for c in claims[:5]) if claims else "",
            f"\n{youtube.long(job.dir)}" if youtube.long(job.dir) else "",
            "\nIs it made for children? YouTube asks this for every video, by law. Your answer sends it off.") if x),
            [[key("No, not for children: upload", f"ok:{job.id}:0")], [key("Yes, for children: upload", f"ok:{job.id}:1")], [key("Do not upload", f"no:{job.id}")]])

    def there(self, job: Job) -> tuple[str, list]:
        """A video that is on YouTube, with what can still be done."""
        up = youtube.shown(job.dir)
        seen, d = up.get("seen") or {}, up.get("details") or {}
        now = seen.get("privacy") or d.get("privacy") or "private"
        at = d.get("publish_at") if d.get("privacy") == "later" else ""
        lines = [f"<b>{e(job.state['title'])}</b> is on {e(up.get('channel') or 'YouTube')}. " + (f"It becomes public on {at[:16].replace('T', ' at ')} UTC." if at else SEEN_BY.get(now, ""))]
        if seen.get("upload") in ("failed", "rejected", "deleted", "gone"):
            lines.append("YouTube did not keep it" + (f": {e(seen['why'])}." if seen.get("why") else ". Look in YouTube Studio on the computer."))
        lines += [f"{what}: {e(up['extras'][k])}" for k, what in (("captions", "Subtitles"), ("thumbnail", "Thumbnail")) if (up.get("extras") or {}).get(k) not in (None, "done")]
        change = [key("Make it public", f"ask:{job.id}:public")] if now != "public" else [key("Make it private", f"set:{job.id}:private")]
        if now == "private":
            change.append(key("Share by link", f"ask:{job.id}:unlisted"))
        return "\n".join(lines), [[key("Watch on YouTube", url=up["url"])], change]

    # ------------------------------------------------------------ commands

    def videos(self) -> None:
        some = [s for s in reversed(list_jobs())][:8]
        if not some:
            self.say("There are no videos yet. Send me a topic to make the first one.")
            return
        lines, keys = ["<b>Your latest videos</b>"], []
        for i, s in enumerate(some, 1):
            up = youtube.state(Job.load(s["id"]).dir)
            how = "on YouTube" if up.get("video") else {"review": "ready", "failed": "did not finish", "stopped": "stopped"}.get(s["status"], "being made")
            lines.append(f"{i}. {e(cut(s['title'], 70))}, {how}")
            if s["status"] == "review":
                keys.append(key(f"Show {i}", f"see:{s['id']}"))
            elif s["status"] in ("failed", "stopped"):
                keys.append(key(f"Continue {i}", f"go:{s['id']}"))
        self.say("\n".join(lines), [keys[i:i + 4] for i in range(0, len(keys), 4)])

    def status(self) -> None:
        busy = [s for s in list_jobs() if s["status"] in ("queued", "running")]
        for s in busy[:1]:
            text, keys = self.progress(s)
            message = self.say(text, keys)
            self.live[s["id"]] = {"message": message, "text": text}
        jid = self.publisher.current
        if jid and (job := Job.load(jid)):
            self.say(self.sending(job)[0])
        if not busy and not jid:
            self.say("Nothing is being made right now. Send me a topic.")

    def halt(self) -> None:
        busy = [s for s in list_jobs() if s["status"] in ("queued", "running")]
        for s in busy:
            self.worker.cancel(s["id"])
        self.say(f"Stopping “{e(busy[0]['title'])}”. What is finished is kept." if busy else "Nothing is being made right now.")

    # ------------------------------------------------------------ telling

    def film_ended(self, job: Job) -> None:
        if self.owner():
            self.out.put(("film" if job.state["status"] == "review" else "failed", job.id))

    def upload_ended(self, job: Job, up: dict | None) -> None:
        if self.owner():
            self.out.put(("upload", job.id))

    def _tell_loop(self) -> None:
        while not self.over.is_set():
            try:
                item = self.out.get(timeout=self.pause)
            except queue.Empty:
                item = ()
            if item is None:
                return
            for attempt in range(40):
                try:
                    if self.owner():
                        self.tick()
                        if item:
                            {"film": self.send_film, "failed": self.send_failed, "upload": self.send_upload}[item[0]](Job.load(item[1]))
                    break
                except (Refused, requests.RequestException) as x:
                    lasting = isinstance(x, Refused) and x.code != 429 and x.code < 500
                    if lasting:
                        log.warning("the phone could not be told: %s", redact(x))
                    # No internet, or Telegram is busy: a finished film waits for better times.
                    if lasting or not item or self.over.wait(max(getattr(x, "wait", 0), min(60, self.pause * (attempt + 1)))):
                        break
                except Exception:
                    log.exception("the phone could not be told")
                    break

    def progress(self, s: dict) -> tuple[str, list]:
        p, lines, names = s.get("progress") or {}, [], list(STEPS)
        for name in names:
            st = s["steps"][name]["status"]
            now = f": {p['done']} of {p['total']}" if st == "running" and p.get("step") == name and p.get("total") else ""
            lines.append({"done": "✓ ", "running": "▸ "}.get(st, "· ") + STEPS[name] + now)
        return f"Making <b>{e(s['title'])}</b>\n" + "\n".join(lines), [[key("Stop", f"stop:{s['id']}")]]

    def sending(self, job: Job) -> tuple[str, list]:
        up = youtube.shown(job.dir) or {}
        sent, total = up.get("sent") or 0, up.get("total") or 1
        return f"<b>{e(job.state['title'])}</b> is on its way to {e(up.get('channel') or 'YouTube')}: {100 * sent // total}%", [[key("Stop", f"halt:{job.id}")]]

    def tick(self) -> None:
        """Bring every message that shows progress up to date."""
        for jid, live in list(self.live.items()):
            job = Job.load(jid)
            s = job.state if job else {"status": "gone"}
            if s["status"] in ("queued", "running"):
                text, keys = self.progress(s)
            else:
                self.live.pop(jid, None)
                text, keys = {"review": (f"<b>{e(s.get('title'))}</b> is ready.", []), "failed": (f"<b>{e(s.get('title'))}</b> did not get finished.", []),
                              "stopped": (f"<b>{e(s.get('title'))}</b> is stopped. What is finished is kept.", [[key("Continue", f"go:{jid}")]])}.get(s["status"], ("This video is no longer on the computer.", []))
            if text != live["text"]:
                live["text"] = text
                if not self.rewrite(live["message"], text, keys):
                    self.live.pop(jid, None)
        for jid, live in list(self.going.items()):
            job = Job.load(jid)
            up = youtube.state(job.dir) if job else {}
            if up.get("video"):
                self.going.pop(jid, None)
                self.rewrite(live["message"], f"<b>{e(job.state['title'])}</b> was sent.")
                self.send_upload(job)
                continue
            if up.get("status") not in youtube.ACTIVE:
                self.going.pop(jid, None)
                if up.get("status") == "stopped":
                    self.rewrite(live["message"], f"The upload of <b>{e(job.state['title'])}</b> is stopped.", [[key("Continue", f"on:{jid}")]])
                continue
            text, keys = self.sending(job)
            if text != live["text"]:
                live["text"] = text
                self.rewrite(live["message"], text, keys)

    def send_failed(self, job: Job | None) -> None:
        if job and job.state["status"] == "failed":
            self.say(f"<b>{e(job.state['title'])}</b> did not get finished.\n\n{e(job.state['error'])}", [[key("Continue", f"go:{job.id}")]])

    def send_upload(self, job: Job | None) -> None:
        up = youtube.shown(job.dir) if job else None
        if not up:
            return
        if up["video"]:
            bad = (up.get("seen") or {}).get("upload") in ("failed", "rejected", "deleted")
            if not note(job).get("there") or bad:
                note(job, there=True)
                self.say(*self.there(job))
        elif up["status"] == "failed":
            self.going.pop(job.id, None)
            again = [[key("It is not there: Send it again", f"sure:{job.id}")]] if up.get("unsure") else [] if youtube.state(job.dir).get("signin") else [[key("Continue", f"on:{job.id}")]]
            self.say(f"The upload of <b>{e(job.state['title'])}</b> did not finish.\n\n{e(up['error'])}", again)

    def caption(self, job: Job, extra: str = "") -> str:
        s, spoken, script = job.state, read_json(job.dir / "voice.json") or {}, read_json(job.dir / "script.json") or {}
        lines = [f"<b>{e(cut(s['title'], 200))}</b>", e(", ".join(x for x in ("Shorts" if s["format"] == "short" else "Normal video", long(spoken["duration"]) if spoken.get("duration") else "", LANGUAGES[s["language"]].name) if x))]
        if extra:
            lines += ["", extra]
        claims = script.get("check_claims") or []
        if claims:
            lines += ["", "Facts to check yourself:", *(f"• {e(cut(c, 110))}" for c in claims[:4])]
        if not youtube.account():
            lines += ["", "To upload from here, connect your YouTube channel under Setup on the computer."]
        return "\n".join(lines)

    def smaller(self, job: Job, seconds: float):
        """A copy that Telegram accepts, for films above 50 MB. None when the film is too long even for that."""
        rate = int(MOST * 0.9 * 8 / max(seconds, 1)) - 64_000
        if rate < 130_000:
            return None
        rate, lines = min(rate, 1_500_000), 480 if rate > 400_000 else 360
        folder = DATA / "cache" / "phone"
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / f"{job.id}.mp4"
        run_ffmpeg(["-i", job.dir / "final.mp4", "-vf", f"scale='if(gt(iw,ih),-2,{lines})':'if(gt(iw,ih),{lines},-2)'", "-c:v", "libx264", "-preset", "veryfast", "-threads", "2", "-b:v", rate, "-maxrate", int(rate * 1.2), "-bufsize", rate * 2,
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k", "-ac", "1", "-movflags", "+faststart", out], timeout=3600)
        return out if out.stat().st_size <= MOST else None

    def send_film(self, job: Job | None) -> None:
        film = job.dir / "final.mp4" if job else None
        if not film or not film.exists() or job.state["status"] != "review":
            return
        a, seconds = self.owner(), float((read_json(job.dir / "voice.json") or {}).get("duration") or 0)
        w, h = SHAPE[job.state["format"]]
        copy = None
        try:
            size = film.stat().st_size
            if size > MOST:
                copy = film = self.smaller(job, seconds)
            extra = "" if not copy and film else "This is a smaller copy for your phone. The film on the computer is sharper." if film else f"The film has {size / 1e6:,.0f} MB, too much for Telegram. Watch it on the computer."
            keys = self.film_keys(job)
            common = {"chat_id": a["chat"], "caption": self.caption(job, extra), "parse_mode": "HTML", **({"reply_markup": {"inline_keyboard": keys}} if keys else {})}
            if film:
                small = run_ffmpeg(["-i", job.dir / "poster.jpg", "-vf", "scale=320:320:force_original_aspect_ratio=decrease", "-frames:v", "1", "-q:v", "5", "-f", "mjpeg", "pipe:1"]).stdout
                m = self.ask("sendVideo", files=lambda: {"video": ("film.mp4", open(film, "rb"), "video/mp4"), "thumbnail": ("small.jpg", small, "image/jpeg")}, patience=300, tries=2,
                             duration=round(seconds), width=w, height=h, supports_streaming=True, **common)
            else:
                m = self.ask("sendPhoto", files=lambda: {"photo": ("poster.jpg", open(job.dir / "poster.jpg", "rb"), "image/jpeg")}, patience=120, tries=2, **common)
            note(job, film=m["message_id"])
        finally:
            if copy:
                copy.unlink(missing_ok=True)
