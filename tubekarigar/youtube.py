"""Your YouTube channel: connect it, then send it a video that you approved. Private unless you say otherwise, and never twice.

The addresses, limits and error names were read in Google's own documentation in December 2026:
developers.google.com/youtube/v3 (videos, captions, thumbnails, errors, resumable uploads) and
developers.google.com/identity/protocols/oauth2/native-app."""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import queue
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from . import APP_NAME, config, thumb
from .jobs import Job, list_jobs
from .protect import protect, unprotect
from .services import BASE, _json, call
from .util import Problem, digest, keep_awake, log, read_json, redact, register_secret, write_json

SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"  # the smallest one that covers video, subtitles, thumbnail and the channel's name
CHUNK = 16 * 256 * 1024  # Google asks for multiples of 256 KB
SIGN_IN_MINUTES = 10
CATEGORIES = {"27": "Education", "28": "Science & Technology", "22": "People & Blogs", "24": "Entertainment", "1": "Film & Animation", "26": "Howto & Style", "25": "News & Politics",
              "19": "Travel & Events", "15": "Pets & Animals", "17": "Sports", "20": "Gaming", "10": "Music", "23": "Comedy", "2": "Autos & Vehicles", "29": "Nonprofits & Activism"}
FITTING = {"story": "24", "howto": "26", "motivate": "22", "advert": "22"}  # everything else teaches something
PRIVACY = {"private": "Private: only you", "unlisted": "Unlisted: anyone with the link", "public": "Public: everyone", "later": "Public at a time you choose"}
ACTIVE = ("queued", "sending", "finishing")
AGAIN = "Google asks you to sign in again. Press “Connect again”. The upload then goes on by itself."
UNSURE = ("The connection broke at the very last moment, so YouTube may already have this video. Look in YouTube Studio first. "
          "If it is there, you are done. If it is not, press “Send it again”.")

rest = time.sleep  # replaced in tests
_lock = threading.RLock()


# ---------------------------------------------------------------- what went wrong, in plain words

MEANING = {
    "quotaExceeded": "Google's free daily limit for this app is used up. It starts again at midnight in California. Press Continue after that.",
    "dailyLimitExceeded": "Google's free daily limit for this app is used up. It starts again at midnight in California. Press Continue after that.",
    "uploadLimitExceeded": "YouTube says that your channel has reached its own upload limit for today. Press Continue tomorrow.",
    "youtubeSignupRequired": "This Google account has no YouTube channel yet. Open youtube.com/create_channel, make one, then connect again.",
    "accessNotConfigured": "“YouTube Data API v3” is not turned on in your Google Cloud project yet. Open console.cloud.google.com/apis/library/youtube.googleapis.com, press Enable, wait a minute, then try again.",
    "invalidTitle": "YouTube did not accept the title. Shorten it or take out unusual signs.",
    "invalidDescription": "YouTube did not accept the description. Make it shorter, then try again.",
    "invalidTags": "YouTube did not accept the tags. Use fewer or simpler ones.",
    "invalidCategoryId": "YouTube does not offer this category in your country. Choose another one.",
    "invalidPublishAt": "YouTube did not accept the publishing time. Choose a later one.",
    "authenticatedUserAccountClosed": "This YouTube account is closed.",
    "authenticatedUserAccountSuspended": "YouTube has suspended this account.",
    "channelClosed": "This YouTube channel is closed.",
    "channelSuspended": "YouTube has suspended this channel.",
    "insufficientPermissions": "Google did not give TubeKarigar every permission it needs. Press “Connect again” under Setup and tick every box.",
    "forbiddenPrivacySetting": "YouTube did not accept this choice of who may watch.",
    "videoNotFound": "YouTube no longer has this video.",
    "captionExists": "",
}


class SignInAgain(Problem):
    pass


def reason(r: requests.Response) -> str:
    err = _json(r).get("error")
    if not isinstance(err, dict):
        return str(err or "")
    found = [e.get("reason") for e in [*(err.get("errors") or []), *(err.get("details") or [])] if isinstance(e, dict) and e.get("reason")]
    if "SERVICE_DISABLED" in found or "accessNotConfigured" in found:
        return "accessNotConfigured"
    if "ACCESS_TOKEN_SCOPE_INSUFFICIENT" in found:
        return "insufficientPermissions"
    return str(next((f for f in found if f in MEANING), found[0] if found else ""))


def explain(r: requests.Response) -> Problem:
    why = reason(r)
    if MEANING.get(why):
        return Problem(MEANING[why])
    said = _json(r).get("error")
    said = re.sub(r"<[^>]+>", "", str(said.get("message") or "")) if isinstance(said, dict) else ""
    log.warning("YouTube answered %s %s: %s", r.status_code, why, redact(said)[:300])
    if r.status_code == 429 or r.status_code >= 500 or why == "rateLimitExceeded":
        return Problem("YouTube is busy right now. Press Continue in a few minutes.")
    return Problem(f"YouTube refused ({r.status_code}{', ' + why if why else ''}).{' It says: ' + redact(said)[:200] if said else ''}")


# ---------------------------------------------------------------- the account

_token = {"for": "", "value": "", "until": 0.0}


def account() -> dict | None:
    """The connected channel, without anything secret."""
    return config.account("youtube")


def forget(tell_google: bool = True) -> None:
    key = config.keys("youtube_account").get("refresh")
    config.save_account("youtube", None)
    config.delete_keys("youtube_account")
    _token.update({"for": "", "value": "", "until": 0.0})
    if key and tell_google:
        try:
            call("POST", f"{BASE['google_oauth']}/revoke", data={"token": key}, timeout=(5, 10))
        except requests.RequestException:
            log.info("Google could not be told that the channel was removed here")


def access(fresh: bool = False) -> str:
    """A pass for the next hour. Raises SignInAgain when Google wants the owner to sign in once more."""
    with _lock:
        key, client = config.keys("youtube_account").get("refresh"), config.keys("youtube")
        if not key or not client:
            raise SignInAgain("Connect your YouTube channel under Setup first.")
        if not fresh and _token["for"] == digest(key) and time.time() < _token["until"]:
            return _token["value"]
        r = call("POST", f"{BASE['google_oauth']}/token", data={"client_id": client["client_id"], "client_secret": client["client_secret"], "refresh_token": key, "grant_type": "refresh_token"})
        d = _json(r)
        if r.status_code == 200 and d.get("access_token"):
            register_secret(d["access_token"])
            _token.update({"for": digest(key), "value": d["access_token"], "until": time.time() + float(d.get("expires_in") or 3600) - 120})
            return _token["value"]
        if d.get("error") in ("invalid_grant", "invalid_client", "unauthorized_client"):
            if a := account():
                config.save_account("youtube", {**a, "again": True})
            raise SignInAgain(AGAIN)
        raise requests.ConnectionError(f"Google answered {r.status_code} when asked for a pass")


def ask(method: str, path: str, base: str = "youtube", check=lambda: None, tries: int = 4, **kw) -> requests.Response:
    """One question to YouTube, asked again after a hiccup. Returns every clear answer, also a refusal."""
    fresh, headers = False, kw.pop("headers", {})
    for i in range(tries):
        check()
        try:
            r = call(method, f"{BASE[base]}{path}", headers={**headers, "Authorization": f"Bearer {access(fresh)}"}, **kw)
            if r.status_code == 401 and not fresh:
                fresh = True
                continue
            if r.status_code not in (408, 429, 500, 502, 503, 504) or i + 1 == tries:
                return r
        except requests.RequestException:
            if i + 1 == tries:
                raise Problem("YouTube cannot be reached. Check the internet, then try again.") from None
        rest(2.0 ** i)
    return r


class SignIn:
    """Google's own page asks you, and the answer comes back to this computer only (RFC 8252, with PKCE)."""

    def __init__(self):
        self.lock, self.state, self.turn = threading.Lock(), {"status": "idle", "error": "", "url": ""}, 0
        self.after = lambda: None  # what waits for a sign-in goes on

    def start(self) -> str:
        client = config.keys("youtube")
        if not client:
            raise Problem("Add the file from Google first.")
        verifier, secret = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
        with self.lock:
            self.turn += 1  # an older, unfinished sign-in ends by itself
            turn = self.turn
        me = self

        class Answer(BaseHTTPRequestHandler):
            timeout = 20

            def log_message(self, *a):
                pass

            def do_GET(self):
                u = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                if u.path != "/" or not hmac.compare_digest(q.get("state", "").encode(), secret.encode()):
                    return self.say(404, "Nothing here", "")
                if turn != me.turn or me.state["status"] != "waiting":
                    return self.say(200, "This page is not needed any more", "You can close it.")
                try:
                    if "code" not in q:
                        raise Problem("You did not give permission, so nothing was connected." if q.get("error") == "access_denied" else f"Google did not finish the sign-in ({q.get('error', 'no answer')[:60]}). Try again.")
                    name = me.finish(client, q["code"], verifier, back)
                    me.state = {"status": "done", "error": "", "url": ""}
                    self.say(200, f"{name} is connected", f"You can close this page and go back to {APP_NAME}.")
                    me.after()
                except Exception as e:
                    if not isinstance(e, Problem):
                        log.exception("the sign-in at Google did not finish")
                    text = str(e) if isinstance(e, Problem) else "Google could not be reached. Check the internet, then try again."
                    me.state = {"status": "failed", "error": redact(text), "url": ""}
                    self.say(200, "Not connected yet", f"{redact(text)} You can close this page.")

            def say(self, code: int, title: str, text: str):
                page = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>TubeKarigar</title><style>body{margin:0;min-height:100vh;display:grid;place-content:center;"
                        "background:#0a0708;color:#fbf4f3;font:18px/1.6 system-ui;text-align:center;padding:24px}h1{font-size:2rem;margin:0 0 8px}p{margin:0;color:#b9a7a9;max-width:34rem}</style>"
                        f"<h1>{html.escape(title)}</h1><p>{html.escape(text)}</p>").encode()
                self.send_response(code)
                for k, v in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(page))), ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
                             ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'"), ("Connection", "close")):
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(page)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        server.daemon_threads = True
        back = f"http://127.0.0.1:{server.server_port}"
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        url = f"{BASE['google_accounts']}/o/oauth2/v2/auth?" + urlencode({
            "client_id": client["client_id"], "redirect_uri": back, "response_type": "code", "scope": SCOPE, "state": secret,
            "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "consent"})
        self.state = {"status": "waiting", "error": "", "url": url}

        def wait():
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True).start()
            end = time.monotonic() + SIGN_IN_MINUTES * 60
            while time.monotonic() < end and turn == self.turn and self.state["status"] == "waiting":
                time.sleep(0.2)
            if turn == self.turn and self.state["status"] == "waiting":
                self.state = {"status": "failed", "error": f"Nobody answered on Google's page for {SIGN_IN_MINUTES} minutes. Press Connect to try again.", "url": ""}
            time.sleep(1)  # let the last page reach the browser
            server.shutdown()
            server.server_close()
        threading.Thread(target=wait, name="google-sign-in", daemon=True).start()
        return url

    def finish(self, client: dict, code: str, verifier: str, back: str) -> str:
        r = call("POST", f"{BASE['google_oauth']}/token", data={"client_id": client["client_id"], "client_secret": client["client_secret"], "code": code,
                                                                "code_verifier": verifier, "grant_type": "authorization_code", "redirect_uri": back})
        d = _json(r)
        if r.status_code != 200 or not d.get("refresh_token") or not d.get("access_token"):
            log.warning("sign-in: Google answered %s %s", r.status_code, d.get("error"))
            raise Problem("Google did not finish the sign-in. Press Connect to try again.")
        register_secret(d["refresh_token"])
        register_secret(d["access_token"])
        if SCOPE not in str(d.get("scope") or "").split():
            raise Problem("The box for YouTube was not ticked on Google's page. Press Connect again and tick it.")
        r = call("GET", f"{BASE['youtube']}/youtube/v3/channels", params={"part": "snippet", "mine": "true"}, headers={"Authorization": f"Bearer {d['access_token']}"})
        if r.status_code != 200:
            raise explain(r)
        items = _json(r).get("items") or []
        if not items:
            raise Problem(MEANING["youtubeSignupRequired"])
        name = str((items[0].get("snippet") or {}).get("title") or "Your channel")
        ends = d.get("refresh_token_expires_in")
        with _lock:
            config.save_keys("youtube_account", {"refresh": d["refresh_token"]}, {"state": "works", "at": time.time()})
            config.save_account("youtube", {"name": name, "id": str(items[0].get("id") or ""), "since": time.time(), "again": False,
                                            "ends": time.time() + float(ends) if isinstance(ends, (int, float)) and ends else None})
            _token.update({"for": digest(d["refresh_token"]), "value": d["access_token"], "until": time.time() + float(d.get("expires_in") or 3600) - 120})
        return name


sign_in = SignIn()


# ---------------------------------------------------------------- title, description and the other answers

def _clean(text: str) -> str:
    return "".join(c for c in str(text or "").replace("\r\n", "\n").replace("<", "‹").replace(">", "›") if c in "\n\t" or c.isprintable() or c in "\u200c\u200d")  # YouTube allows no < or >


def _tags(raw) -> list[str]:
    out: list[str] = []
    for t in raw if isinstance(raw, list) else re.split(r"[,\n،、]", str(raw or "")):
        t = " ".join(_clean(t).split()).strip("#\"' ")
        if t and len(t) <= 100 and t.casefold() not in {x.casefold() for x in out}:
            out.append(t)
    return out


def _tag_size(tags: list[str]) -> int:
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1)


def _short_credits(shots: list[dict], full: str, how: int) -> str:
    """The same credits with fewer words: 1 leaves out the titles, 2 names every author once for all their pictures."""
    body, _, after = full.partition("\n\n")
    lines, people = [], {}
    for s in shots:
        p = s["picture"]
        if p["licence"] == "Own work" or not p.get("page"):
            continue
        lines.append(f"{p['author']} ({p['licence']}) {p['page']}")
        people.setdefault((p["author"], p["licence"]), []).append(p["page"])
    if not lines or "Made with AI" in body or "Cartoon" in body:
        return full
    small = list(dict.fromkeys(lines)) if how == 1 else [f"{a} ({l}) {' '.join(dict.fromkeys(pages))}" for (a, l), pages in people.items()]
    return "Pictures:\n" + "\n".join(small) + ("\n\n" + after if after else "\n")


def chapters(script: dict, spoken: dict, fmt: str) -> str:
    """Time stamps that YouTube turns into chapters: at least three, ten seconds or more each, the first at 0:00."""
    marks = [(sc["start"], s["key"]) for s, sc in zip(script["scenes"], spoken["scenes"]) if s.get("key")]
    if fmt != "long" or not marks:
        return ""
    if marks[0][0] >= 10:
        marks.insert(0, (0.0, script["title"]))
    out: list[tuple[float, str]] = []
    for at, name in [(0.0, marks[0][1]), *marks[1:]]:
        if (not out or at - out[-1][0] >= 10) and spoken["duration"] - at >= 10:
            out.append((at, " ".join(_clean(name).split())[:80]))
    if len(out) < 3:
        return ""
    hours = out[-1][0] >= 3600

    def stamp(t: float) -> str:
        t = int(t)
        return f"{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}" if hours else f"{t // 60}:{t % 60:02d}"
    return "\n".join(f"{stamp(t)} {n}" for t, n in out)


def suggested(job: Job) -> dict:
    """Everything the upload form starts with. Two answers are left to you: who may watch, and whether it is made for children."""
    d, s = job.dir, job.state
    script, spoken, pics = (read_json(d / n) or {} for n in ("script.json", "voice.json", "pictures.json"))
    scenes, shots = script.get("scenes") or [], pics.get("shots") or []
    opening = ""
    for sc in scenes:
        if len(opening) + len(sc["say"]) > 300:
            break
        opening = f"{opening} {sc['say']}".strip()
    opening = _clean(opening or (scenes[0]["say"][:280].rsplit(" ", 1)[0] + "…" if scenes else s["title"]))
    parts = chapters(script, spoken, s["format"]) if scenes and spoken else ""
    try:
        full = _clean((d / "credits.txt").read_text("utf-8")).strip()
    except OSError:
        full = ""
    text, cut = "", False
    for how in (0, 1, 2):
        text = "\n\n".join(x for x in (opening, parts, full if how == 0 else _short_credits(shots, full, how).strip()) if x)
        if len(text.encode()) <= 5000:
            break
    if len(text) > 5000:  # hundreds of photos: as many as fit, and the page says so
        text, cut = text[:4990].rsplit("\n", 1)[0], True
    counted: dict[str, int] = {}
    for sc in scenes:
        for q in sc.get("search") or []:
            counted[q.lower()] = counted.get(q.lower(), 0) + 1
    tags: list[str] = []
    for t in _tags(sorted(counted, key=lambda q: -counted[q])):
        if len(tags) < 12 and _tag_size([*tags, t]) <= 300:
            tags.append(t)
    options = s.get("options") or {}
    return {"title": " ".join(_clean(s["title"]).split())[:100], "description": text, "tags": tags, "category": FITTING.get(options.get("kind", ""), "27"), "privacy": "private", "publish_at": "",
            "kids": None, "synthetic": bool(pics.get("ai")) and options.get("look", "photo") in ("photo", "film"), "captions": True, "thumbnail": True, "cut": cut}


def checked(raw: dict) -> dict:
    """The answers of the form, checked against YouTube's limits before anything is sent."""
    title = " ".join(_clean(raw.get("title")).split())
    description = _clean(raw.get("description")).strip()
    tags = _tags(raw.get("tags"))
    if not title:
        raise Problem("The title is empty.")
    if len(title) > 100:
        raise Problem(f"The title has {len(title)} letters. YouTube allows 100.")
    if len(description) > 5000:
        raise Problem(f"The description has {len(description):,} letters. YouTube allows 5,000.")
    if _tag_size(tags) > 500:
        raise Problem(f"The tags have {_tag_size(tags)} letters together. YouTube allows 500. Take a few out.")
    if str(raw.get("category")) not in CATEGORIES:
        raise Problem("Choose a category.")
    if raw.get("kids") not in (True, False):
        raise Problem("Say whether this video is made for children. YouTube asks this for every video, and only you can answer it.")
    privacy, when = raw.get("privacy"), ""
    if privacy not in PRIVACY:
        raise Problem("Choose who may watch it.")
    if privacy == "later":
        try:
            at = datetime.fromisoformat(str(raw.get("publish_at")).replace("Z", "+00:00"))
            at = at.astimezone(timezone.utc)
        except (ValueError, OSError):
            raise Problem("Choose the day and time for publishing.") from None
        now = datetime.now(timezone.utc)
        if at < now + timedelta(minutes=15):
            raise Problem("Choose a publishing time at least 15 minutes from now, so the upload can finish first.")
        if at > now + timedelta(days=730):
            raise Problem("Choose a publishing time within the next two years.")
        when = at.strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"title": title, "description": description, "tags": tags, "category": str(raw["category"]), "kids": raw["kids"], "synthetic": bool(raw.get("synthetic")),
            "privacy": privacy, "publish_at": when, "captions": bool(raw.get("captions", True)), "thumbnail": bool(raw.get("thumbnail", True))}


def _resource(d: dict, language: str) -> dict:
    code = {"zh": "zh-CN", "nb": "no", "he": "iw", "jv": "jv"}.get(language, language)
    snippet = {"title": d["title"], "description": d["description"], "categoryId": d["category"], "defaultLanguage": code, "defaultAudioLanguage": code}
    if d["tags"]:
        snippet["tags"] = d["tags"]
    status = {"privacyStatus": "private" if d["privacy"] == "later" else d["privacy"], "selfDeclaredMadeForKids": d["kids"], "containsSyntheticMedia": d["synthetic"]}
    if d["publish_at"]:
        status["publishAt"] = d["publish_at"]
    return {"snippet": snippet, "status": status}


# ---------------------------------------------------------------- the state of one upload, kept beside its video

def state(folder: Path) -> dict:
    d = read_json(folder / "upload.json")
    return d if isinstance(d, dict) else {}


def change(folder: Path, **kw) -> dict:
    with _lock:
        d = {**state(folder), **kw}
        write_json(folder / "upload.json", d)
        return d


def long(folder: Path) -> str:
    """A word of warning before a long video goes up. The app cannot ask YouTube whether the phone number is confirmed."""
    seconds = (read_json(folder / "voice.json") or {}).get("duration") or 0
    return "This video is over 15 minutes. YouTube takes those only from channels with a confirmed phone number. If you have not done that yet, open youtube.com/verify first." if seconds > 895 else ""


def shown(folder: Path) -> dict | None:
    """What the page and the bot may see of it."""
    d = state(folder)
    if not d:
        return None
    video = d.get("video") or ""
    return {k: d.get(k) for k in ("status", "error", "sent", "total", "details", "seen", "extras", "channel", "unsure", "at")} | {
        "video": video, "url": f"https://youtu.be/{video}" if video else "", "studio": f"https://studio.youtube.com/video/{video}/edit" if video else ""}


# ---------------------------------------------------------------- sending

def _ours(url: str) -> bool:
    """The pass goes only to Google (or, in tests, to the fake Google)."""
    u, base = urlparse(url), urlparse(BASE["youtube_upload"])
    return (u.scheme, u.netloc) == (base.scheme, base.netloc) or u.scheme == "https" and (u.hostname or "").endswith(".googleapis.com")


def _begin(body: dict, total: int, check) -> str:
    """Tell YouTube what is coming. Returns the address where the pieces go."""
    for plain in (False, True):
        r = ask("POST", "/upload/youtube/v3/videos", "youtube_upload", check, params={"uploadType": "resumable", "part": "snippet,status"},
                data=json.dumps(body, ensure_ascii=False).encode(), headers={"Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Length": str(total), "X-Upload-Content-Type": "video/mp4"})
        where = r.headers.get("location", "")
        if r.status_code == 200 and _ours(where):
            return where
        if plain or r.status_code != 400 or MEANING.get(reason(r)):
            break
        for k in ("defaultLanguage", "defaultAudioLanguage"):  # a language that YouTube does not list must not stop the video
            body["snippet"].pop(k, None)
    if r.status_code == 401:
        raise SignInAgain(AGAIN)
    raise explain(r)


def _put(session: str, data: bytes, span: str) -> requests.Response:
    return call("PUT", session, data=data, allow_redirects=False, timeout=(15, 180),
                headers={"Authorization": f"Bearer {access()}", "Content-Length": str(len(data)), "Content-Range": f"bytes {span}"})


def _stored(r: requests.Response) -> int:
    m = re.fullmatch(r"bytes=0-(\d+)", r.headers.get("range", "").strip())
    return int(m[1]) + 1 if m else 0


def _send(folder: Path, language: str, check) -> str:
    """Send the file piece by piece and return YouTube's id for it. A broken connection goes on where it stopped."""
    st, path = state(folder), folder / "final.mp4"
    total, body = path.stat().st_size, _resource(st["details"], language)
    mark = digest(body, total, int(path.stat().st_mtime), st.get("channel_id"))
    session = (unprotect(st["session"]) or "") if st.get("session") and st.get("mark") == mark else ""
    if session and not _ours(session):
        session = ""
    if st.get("all") and not session:
        change(folder, unsure=True)
        raise Problem(UNSURE)
    register_secret(session)
    asked, lost, at, renewed = bool(session), 0, 0, False
    if not session:
        session = _begin(body, total, check)
        register_secret(session)
        change(folder, session=protect(session), mark=mark, all=False, sent=0, total=total)
    with open(path, "rb") as f:
        while True:
            check()
            answer = None
            try:
                if asked:  # after any break, YouTube says how much it really has
                    answer = _put(session, b"", f"*/{total}")
                else:
                    f.seek(at)
                    piece = f.read(CHUNK)
                    if at + len(piece) >= total:
                        change(folder, all=True)  # from here on YouTube may have the whole video
                    answer = _put(session, piece, f"{at}-{at + len(piece) - 1}/{total}")
            except requests.RequestException as e:
                log.info("upload interrupted: %s", type(e).__name__)
            code = answer.status_code if answer is not None else 0
            if code in (200, 201):
                if video := _json(answer).get("id"):
                    return str(video)
                code = 0
            if code == 308:
                now = _stored(answer)
                lost = 0 if now > at else lost + 1  # a piece that never arrives must not go round for ever
                at, asked = now, False
                change(folder, sent=at, all=False)
                if lost <= 8:
                    continue
            elif code in (404, 410):
                if state(folder).get("all"):
                    change(folder, unsure=True, session="")
                    raise Problem(UNSURE)
                if renewed:
                    raise Problem("YouTube ended this upload twice. Press Continue to start it again.")
                renewed, asked, at = True, False, 0
                session = _begin(body, total, check)
                register_secret(session)
                change(folder, session=protect(session), mark=mark, sent=0)
                continue
            elif code == 401 and lost < 3:
                access(fresh=True)
            elif 400 <= code < 500 and code not in (408, 429):
                change(folder, all=False)  # a clear no: the video was not taken
                raise explain(answer)
            lost, asked = lost + 1, True
            if lost > 9:
                raise Problem(f"The internet broke off at {at * 100 // max(1, total)}%. Press Continue: it goes on from there.")
            after = answer.headers.get("retry-after", "") if answer is not None else ""
            for _ in range(min(60, max(2 ** lost, int(after) if after.isdigit() else 0))):
                check()
                rest(1)


def _subtitles(folder: Path, video: str, language: str, check) -> str:
    code = {"zh": "zh-CN", "nb": "no", "he": "iw"}.get(language, language)
    line, meta = "tubekarigar" + secrets.token_hex(12), {"snippet": {"videoId": video, "language": code, "name": "", "isDraft": False}}
    body = (f"--{line}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n--{line}\r\nContent-Type: application/octet-stream\r\n\r\n".encode()
            + (folder / "captions.srt").read_bytes() + f"\r\n--{line}--\r\n".encode())
    r = ask("POST", "/upload/youtube/v3/captions", check=check, params={"uploadType": "multipart", "part": "snippet"}, data=body, headers={"Content-Type": f"multipart/related; boundary={line}"})
    if r.status_code in (200, 201) or reason(r) == "captionExists":
        return "done"
    return f"The subtitles were not added. {explain(r)} You can add captions.srt by hand in YouTube Studio."


def _thumbnail(job: Job, video: str, check) -> str:
    picture = thumb.ready(job)
    r = ask("POST", "/upload/youtube/v3/thumbnails/set", check=check, params={"videoId": video, "uploadType": "media"}, data=picture.read_bytes(), headers={"Content-Type": "image/jpeg"})
    if r.status_code in (200, 201):
        return "done"
    if r.status_code == 403 and reason(r) in ("forbidden", ""):
        return "YouTube did not take the thumbnail. A channel usually needs a confirmed phone number for its own thumbnails: open youtube.com/verify, then press “Try the rest again”."
    return f"The thumbnail was not added. {explain(r)}"


WHY = {"length": "it is over 15 minutes, and the channel has no confirmed phone number yet. Open youtube.com/verify, then upload it again in YouTube Studio",
       "tooSmall": "the file is too small", "duplicate": "the same video is already there", "copyright": "a copyright claim", "claim": "a copyright claim"}


def look(folder: Path, check=lambda: None) -> dict:
    """What YouTube itself says about the video now."""
    video = state(folder)["video"]
    r = ask("GET", "/youtube/v3/videos", check=check, params={"part": "status,processingDetails", "id": video})
    if r.status_code != 200:
        raise explain(r)
    items = _json(r).get("items") or []
    s = items[0].get("status") or {} if items else {}
    seen = {"upload": s.get("uploadStatus") or "gone", "privacy": s.get("privacyStatus") or "", "publish_at": s.get("publishAt") or "",
            "why": WHY.get(why := s.get("failureReason") or s.get("rejectionReason") or "", why), "work": (items[0].get("processingDetails") or {}).get("processingStatus") or "" if items else "", "at": time.time()}
    change(folder, seen=seen)
    return seen


def _settled(seen: dict) -> bool:
    return seen["upload"] in ("processed", "failed", "rejected", "deleted", "gone") or seen["work"] in ("succeeded", "failed", "terminated")


def same_channel(st: dict) -> None:
    """You approved the upload for one channel. It never goes to another one by itself."""
    now = account() or {}
    if st.get("channel_id") and now.get("id") and st["channel_id"] != now["id"]:
        raise Problem(f"You approved this for the channel “{st.get('channel')}”, but “{now.get('name')}” is connected now. " + (
            f"Connect “{st.get('channel')}” again under Setup." if st.get("video") else f"Approve it again to send it to “{now.get('name')}”, or connect the other channel under Setup."))


def pictures_changed(folder: Path) -> None:
    """The film gets new pictures. What was going to be sent is out of date: new credits, and a new approval."""
    st = state(folder)
    if st and not st.get("video"):
        kept = {k: v for k, v in (st.get("details") or {}).items() if k not in ("description", "synthetic", "cut")}
        change(folder, details=kept, signin=False, **({} if st.get("unsure") else {"status": "changed", "error": ""}))


def publish(job: Job, check, hurry=lambda: False) -> None:
    """The whole journey: the video, its subtitles, its thumbnail, then a look at what YouTube made of it."""
    folder, language = job.dir, job.state["language"]
    st = state(folder)
    same_channel(st)
    if not st.get("video"):
        change(folder, status="sending", error="", unsure=False)
        video = _send(folder, language, check)
        change(folder, video=video, session="", sent=st.get("total") or (folder / "final.mp4").stat().st_size, all=False, at=time.time())
        log.info("video %s is on YouTube", job.id)
    st = change(folder, status="finishing", error="")
    video, wanted, extras = st["video"], st["details"], dict(st.get("extras") or {})

    def extra(name: str, work) -> None:
        if not wanted[name] or extras.get(name) == "done":
            return
        try:
            extras[name] = work()
        except (SignInAgain, OSError) as e:
            extras[name] = str(e) if isinstance(e, Problem) else "A file for this step is missing."
        except Problem as e:
            extras[name] = str(e)
        change(folder, extras=extras)
    extra("captions", lambda: _subtitles(folder, video, language, check))
    if job.state["format"] == "long":
        extra("thumbnail", lambda: _thumbnail(job, video, check))
        change(folder, status="done", finished=time.time())  # what follows is only watching how YouTube gets on
    try:
        seen = look(folder, check)
        for wait in (5, 10, 15, 30, 30, 60, 60, 90, 120, 180):
            if _settled(seen) or hurry():
                break
            for _ in range(wait):
                check()
                rest(1)
            seen = look(folder, check)
    except Problem as e:
        log.info("the state of the video could not be read: %s", e)
    if job.state["format"] == "short":  # YouTube takes the thumbnail of a Short only after it has worked through the video
        extra("thumbnail", lambda: _thumbnail(job, video, check))
    change(folder, status="done", finished=time.time())


def set_privacy(folder: Path, privacy: str) -> dict:
    """Change who may watch a video that is already there."""
    st = state(folder)
    if not st.get("video") or privacy not in ("private", "unlisted", "public"):
        raise Problem("This video is not on YouTube yet.")
    d = st["details"]
    r = ask("PUT", "/youtube/v3/videos", params={"part": "status"}, json={"id": st["video"], "status": {
        "privacyStatus": privacy, "selfDeclaredMadeForKids": d["kids"], "containsSyntheticMedia": d["synthetic"]}})
    if r.status_code != 200:
        raise explain(r)
    now = (_json(r).get("status") or {}).get("privacyStatus") or privacy
    change(folder, details={**d, "privacy": now, "publish_at": ""}, seen={**(st.get("seen") or {}), "privacy": now, "publish_at": "", "at": time.time()})
    if now != privacy:
        raise Problem(f"YouTube kept the video {now}. Change it in YouTube Studio.")
    return shown(folder)


# ---------------------------------------------------------------- one upload after another

class Stopped(Exception):
    pass


class Publisher:
    """Sends approved videos in the background, one at a time. Closing the app only pauses it."""

    def __init__(self):
        self.q: queue.Queue = queue.Queue()
        self.waiting: set[str] = set()
        self.current: str | None = None
        self._stop, self._end = set(), False
        self.lock = threading.RLock()
        self.finished = []  # called with (job, state) after each upload, good or bad
        self.thread = threading.Thread(target=self._loop, name="youtube-upload", daemon=True)
        sign_in.after = self.signed_in

    def signed_in(self) -> None:
        """Uploads that you approved, and that stopped only because Google asked for a new sign-in, go on by themselves."""
        for s in list_jobs():
            if (job := Job.load(s["id"])) and (st := state(job.dir)).get("signin") and st.get("status") == "failed":
                try:
                    self.carry_on(job)
                except Problem as e:  # another channel was connected: this needs a new approval
                    change(job.dir, error=str(e), signin=False)

    def start(self) -> None:
        for s in list_jobs():
            if (job := Job.load(s["id"])) and state(job.dir).get("status") in ACTIVE:  # you had approved it already
                self._add(job.id)
        self.thread.start()

    def stop(self) -> None:
        self._end = True
        self.q.put(None)

    def busy(self, jid: str) -> bool:
        with self.lock:
            return jid in self.waiting or jid == self.current

    def _add(self, jid: str) -> None:
        with self.lock:
            if not self.busy(jid):
                self._stop.discard(jid)
                self.waiting.add(jid)
                self.q.put(jid)

    def approve(self, job: Job, answers: dict) -> None:
        """Only this call, made by you on the page or in the paired chat, ever starts an upload."""
        if job.state["status"] != "review" or not (job.dir / "final.mp4").exists():
            raise Problem("This video is not finished yet.")
        if not account():
            raise Problem("Connect your YouTube channel under Setup first.")
        details = checked(answers)
        with self.lock:
            st = state(job.dir)
            if st.get("video"):
                raise Problem("This video is already on YouTube. It is never sent twice.")
            if self.busy(job.id):
                raise Problem("This video is already on its way.")
            if st.get("unsure") and not answers.get("sure"):
                raise Problem(UNSURE)
            change(job.dir, details=details, status="queued", error="", signin=False, channel=account()["name"], channel_id=account().get("id") or "", approved=time.time(), total=(job.dir / "final.mp4").stat().st_size,
                   **({"unsure": False, "all": False, "session": ""} if st.get("unsure") else {}))
            self._add(job.id)

    def carry_on(self, job: Job) -> None:
        """Go on after a problem, or try the subtitles and the thumbnail again."""
        with self.lock:
            st = state(job.dir)
            if st.get("unsure"):
                raise Problem(UNSURE)
            if "description" not in (st.get("details") or {}) or self.busy(job.id):
                raise Problem("There is nothing to continue here.")
            same_channel(st)
            change(job.dir, status="queued", error="", signin=False)
            self._add(job.id)

    def cancel(self, jid: str) -> None:
        with self.lock:
            if self.busy(jid):
                self._stop.add(jid)

    def _loop(self) -> None:
        while not self._end:
            jid = self.q.get()
            if jid is None:
                return
            with self.lock:
                self.waiting.discard(jid)
                self.current = jid
            job = Job.load(jid)

            def check():
                if self._end or jid in self._stop:
                    raise Stopped
            try:
                if job:
                    check()
                    with keep_awake():
                        publish(job, check, hurry=lambda: not self.q.empty())
            except Stopped:
                if not self._end:  # a closed app goes on by itself next time
                    change(job.dir, status="done" if state(job.dir).get("video") else "stopped")
            except Problem as e:
                change(job.dir, status="failed", error=redact(e), signin=isinstance(e, SignInAgain))
            except Exception as e:
                log.exception("upload of %s failed", jid)
                offline = isinstance(e, requests.RequestException)
                change(job.dir, status="failed", error="YouTube cannot be reached. Check the internet, then press Continue." if offline else
                       f"Something unexpected went wrong ({type(e).__name__}). Details are in data/logs/app.log.")
            finally:
                with self.lock:
                    self.current = None
                    self._stop.discard(jid)
            if job and not self._end:
                for tell in self.finished:
                    try:
                        tell(job, shown(job.dir))
                    except Exception:
                        log.exception("a message about an upload could not be sent")
