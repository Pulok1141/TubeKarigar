"""Every outside service: what it is for, how to get its key, and a real test of that key."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Callable

import requests

from . import USER_AGENT
from .util import Problem, log, redact, register_secret

# Tests point these at small fake servers.
BASE = {
    "gemini": "https://generativelanguage.googleapis.com",
    "groq": "https://api.groq.com",
    "openrouter": "https://openrouter.ai",
    "cloudflare": "https://api.cloudflare.com",
    "pixabay": "https://pixabay.com",
    "pexels": "https://api.pexels.com",
    "telegram": "https://api.telegram.org",
    "google_oauth": "https://oauth2.googleapis.com",
    "google_accounts": "https://accounts.google.com",
    "youtube": "https://youtube.googleapis.com",
    "youtube_upload": "https://www.googleapis.com",
    "openverse": "https://api.openverse.org",
    "commons": "https://commons.wikimedia.org",
    "wikipedia": "https://{language}.wikipedia.org",
    "pollinations": "https://image.pollinations.ai",
    "nasa": "https://images-api.nasa.gov",
    "nasa_files": "https://images-assets.nasa.gov",
    "anthropic": "https://api.anthropic.com",
    "openai": "https://api.openai.com",
}
CLAUDE_VERSION = "2026-10-21"
TIMEOUT = (8, 25)


def call(method: str, url: str, **kw) -> requests.Response:
    headers = {"User-Agent": USER_AGENT, **kw.pop("headers", {})}
    return requests.request(method, url, headers=headers, timeout=kw.pop("timeout", TIMEOUT), **kw)


def _json(r: requests.Response) -> dict:
    try:
        d = r.json()
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


# A test returns (state, message). States: works | bad_key | limit | offline | unknown
Result = tuple[str, str]


def _common(r: requests.Response, name: str) -> Result | None:
    """Answers that mean the same thing at every service."""
    if r.status_code == 429:
        return "limit", f"{name} knows this key, but its free limit is used up right now. Try again later."
    if r.ok and not _json(r):
        return "unknown", f"The answer did not come from {name}. If this Wi-Fi has a login page, log in first, then test again."
    if r.status_code >= 500:
        return "unknown", f"{name} has a problem on its side (error {r.status_code}). Try again in a few minutes."
    return None


def _gemini(k: dict) -> Result:
    r = call("GET", f"{BASE['gemini']}/v1beta/models", params={"pageSize": 1000},
             headers={"x-goog-api-key": k["key"]})
    if x := _common(r, "Gemini"):
        return x
    if r.ok:
        n = sum("generateContent" in (m.get("supportedGenerationMethods") or []) for m in _json(r).get("models", []))
        return ("works", f"Key works. Google offers it {n} writing model{'s' if n != 1 else ''}.") if n else \
               ("bad_key", "Google accepted the key but offers it no writing models. Create the key in AI Studio.")
    err = _json(r).get("error") or {}
    reasons = {d.get("reason") for d in err.get("details") or [] if isinstance(d, dict)}
    if r.status_code in (401, 403) or "API_KEY_INVALID" in reasons or "api key" in str(err.get("message")).lower():
        return "bad_key", "Google did not accept this key. Copy it again from AI Studio."
    return "unknown", f"Google answered with error {r.status_code}. Try again."


def _groq(k: dict) -> Result:
    r = call("GET", f"{BASE['groq']}/openai/v1/models", headers={"Authorization": f"Bearer {k['key']}"})
    if x := _common(r, "Groq"):
        return x
    if r.ok:
        return "works", f"Key works. Groq offers it {len(_json(r).get('data') or [])} models."
    if r.status_code in (400, 401, 403):
        return "bad_key", "Groq did not accept this key. Create a new one and copy all of it."
    return "unknown", f"Groq answered with error {r.status_code}. Try again."


def _openrouter(k: dict) -> Result:
    r = call("GET", f"{BASE['openrouter']}/api/v1/key", headers={"Authorization": f"Bearer {k['key']}"})
    if x := _common(r, "OpenRouter"):
        return x
    if r.ok:
        return "works", "Key works. Only OpenRouter's free models will be used."
    if r.status_code in (400, 401, 403):
        return "bad_key", "OpenRouter did not accept this key. Create a new one and copy all of it."
    return "unknown", f"OpenRouter answered with error {r.status_code}. Try again."


def _cloudflare(k: dict) -> Result:
    if not re.fullmatch(r"[0-9a-fA-F]{32}", k["account_id"]):
        return "bad_key", "The Account ID should be 32 letters and numbers. Copy it from the Workers AI page."
    r = call("GET", f"{BASE['cloudflare']}/client/v4/accounts/{k['account_id']}/ai/models/search",
             params={"per_page": 5}, headers={"Authorization": f"Bearer {k['token']}"})
    if x := _common(r, "Cloudflare"):
        return x
    if r.ok and _json(r).get("success"):
        return "works", "Token works with Workers AI."
    if r.status_code in (400, 401, 403, 404):
        return "bad_key", "Cloudflare refused. Check the Account ID, and that the token allows Workers AI."
    return "unknown", f"Cloudflare answered with error {r.status_code}. Try again."


def _paid(name: str, company: str, r: requests.Response) -> Result:
    if x := _common(r, company):
        return x
    if r.ok and _json(r).get("data"):
        return "works", f"Key works. {company} bills each script to your account there."
    if r.status_code in (400, 401, 403):
        return "bad_key", f"{company} did not accept this key. Create a new one and copy all of it."
    return "unknown", f"{company} answered with error {r.status_code}. Try again."


def _anthropic(k: dict) -> Result:
    return _paid("Claude", "Anthropic", call("GET", f"{BASE['anthropic']}/v1/models", headers={"x-api-key": k["key"], "anthropic-version": CLAUDE_VERSION}))


def _openai(k: dict) -> Result:
    return _paid("ChatGPT", "OpenAI", call("GET", f"{BASE['openai']}/v1/models", headers={"Authorization": f"Bearer {k['key']}"}))


def _pixabay(k: dict) -> Result:
    r = call("GET", f"{BASE['pixabay']}/api/", params={"key": k["key"], "q": "river", "per_page": 3})
    if x := _common(r, "Pixabay"):
        return x
    if r.ok and "hits" in _json(r):
        return "works", "Key works. A test search found free pictures."
    if r.status_code in (400, 401, 403):
        return "bad_key", "Pixabay did not accept this key. Log in to Pixabay, open the link again and copy the key."
    return "unknown", f"Pixabay answered with error {r.status_code}. Try again."


def _pexels(k: dict) -> Result:
    r = call("GET", f"{BASE['pexels']}/v1/search", params={"query": "river", "per_page": 1},
             headers={"Authorization": k["key"]})
    if x := _common(r, "Pexels"):
        return x
    if r.ok and "photos" in _json(r):
        return "works", "Key works. A test search found free pictures."
    if r.status_code in (400, 401, 403):
        return "bad_key", "Pexels did not accept this key."
    return "unknown", f"Pexels answered with error {r.status_code}. Try again."


def _telegram(k: dict) -> Result:
    if not re.fullmatch(r"\d{5,}:[\w-]{20,}", k["token"]):
        return "bad_key", "A bot token looks like 123456789:ABC… Copy the whole line from BotFather."
    r = call("GET", f"{BASE['telegram']}/bot{k['token']}/getMe")
    if x := _common(r, "Telegram"):
        return x
    d = _json(r)
    if r.ok and d.get("ok"):
        return "works", f"Bot found: @{(d.get('result') or {}).get('username', 'your bot')}."
    if r.status_code in (400, 401, 403, 404):
        return "bad_key", "Telegram does not know this token. Copy it again from BotFather."
    return "unknown", f"Telegram answered with error {r.status_code}. Try again."


def _youtube(k: dict) -> Result:
    # Google checks the client before it looks at the code. A deliberately useless code therefore
    # gives "invalid_client" for wrong details and "invalid_grant" for correct ones (RFC 6749, 5.2).
    r = call("POST", f"{BASE['google_oauth']}/token", data={
        "client_id": k["client_id"], "client_secret": k["client_secret"], "code": "tubekarigar-check",
        "grant_type": "authorization_code", "redirect_uri": "http://127.0.0.1"})
    if x := _common(r, "Google"):
        return x
    err = _json(r).get("error")
    if err in ("invalid_client", "unauthorized_client"):
        return "bad_key", "Google does not know this app file, or its secret was changed. Download the file again."
    if err in ("invalid_grant", "redirect_uri_mismatch"):
        return "works", "Google knows this app. Now press “Connect my channel”."
    return "unknown", f"Google gave an unexpected answer ({r.status_code}). Try again."


def parse_client_file(text: str) -> dict:
    """Read the client_secret…json file that Google Cloud gives for a desktop app."""
    try:
        d = json.loads(text)
    except ValueError:
        raise Problem("This is not the file from Google. Choose the .json file you downloaded.") from None
    if isinstance(d, dict) and "web" in d:
        raise Problem("This file is for a website. In Google Cloud, create the client again as “Desktop app”.")
    c = d.get("installed") if isinstance(d, dict) else None
    if not isinstance(c, dict) or not c.get("client_id") or not c.get("client_secret"):
        raise Problem("This file has no desktop app details in it. Download the OAuth client file again.")
    return {"client_id": str(c["client_id"]), "client_secret": str(c["client_secret"])}


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    secret: bool = True
    kind: str = "text"  # text | json_file | choice
    options: tuple = ()  # for a choice: what is saved, and what the page says. The first one is the usual one


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    group: str          # write | pictures | publish | paid
    why: str
    link: str
    steps: tuple        # each one a text, or a text with the page it needs
    fields: tuple[Field, ...]
    test: Callable[[dict], Result]
    phase: int          # the phase that starts using it
    recommended: bool = False
    note: str = ""
    parse: Callable[[str], dict] | None = field(default=None)


GROUPS = [
    {"id": "write", "title": "Writes your scripts", "need": "one",
     "text": "Add one, and you only need to type a topic. More keys mean a spare when one runs out."},
    {"id": "pictures", "title": "Finds photos and moving clips", "need": "optional",
     "text": "Works without a key. Pixabay adds many more photos and most of the moving clips, so it is worth the minute."},
    {"id": "publish", "title": "Uploads, and your phone", "need": "optional",
     "text": "Both are free and set up once: YouTube in about ten minutes, Telegram in two. No video is ever uploaded before you approve it."},
    {"id": "paid", "title": "Only if you already pay for an API", "need": "optional",
     "text": "Not needed for anything. These two cost money for every script, and a ChatGPT or Claude subscription does not include them. "
             "To use your own ChatGPT or Claude chat without paying more, open the Studio, choose “Write it for me” and then “Write it with my own ChatGPT, Claude or Gemini”."},
]

SERVICES: dict[str, Service] = {s.id: s for s in [
    Service("gemini", "Google Gemini", "write",
            "The best free writer for Bangla and most other languages.",
            "https://aistudio.google.com/apikey",
            ("Open the page and sign in with your Google account.",
             "Press “Create API key”.",
             "Copy the key and paste it here. On the free plan, Google may use what you send to improve its products."),
            (Field("key", "API key"),), _gemini, 2, recommended=True),
    Service("groq", "Groq", "write", "A fast spare writer for when Gemini's free limit runs out.",
            "https://console.groq.com/keys",
            ("Open the page and sign up. No bank card is needed.",
             "Press “Create API Key” and give it any name.",
             "Copy the key straight away. It is shown only once."),
            (Field("key", "API key"),), _groq, 2),
    Service("openrouter", "OpenRouter", "write", "Another spare writer. Only its free models are used.",
            "https://openrouter.ai/settings/keys",
            ("Open the page and sign up.",
             "Press “Create Key” and give it any name.",
             "Copy the key straight away. It is shown only once."),
            (Field("key", "API key"),), _openrouter, 2),
    Service("cloudflare", "Cloudflare Workers AI", "write",
            "Makes the AI pictures: about 170 a day, free. It can also write.",
            "https://dash.cloudflare.com/?to=/:account/ai/workers-ai",
            ("Open the page and sign up for the free plan.",
             "Choose “Use REST API”, then create a Workers AI API token.",
             "Copy both the token and the Account ID."),
            (Field("account_id", "Account ID", secret=False), Field("token", "API token")), _cloudflare, 2),
    Service("pixabay", "Pixabay", "pictures", "Millions of free photos and moving clips. The most useful picture key.",
            "https://pixabay.com/api/docs/",
            ("Open the page and sign up or log in.",
             "Scroll to “Search Images”. Your key is shown in green beside “key”.",
             "Copy the key and paste it here."),
            (Field("key", "API key"),), _pixabay, 4, recommended=True),
    Service("pexels", "Pexels", "pictures", "More free photos and clips, only if you already have a key.",
            "https://www.pexels.com/api/",
            ("Pexels is not giving out new keys at the moment.",
             "If you made a key earlier, log in and copy it from your API page."),
            (Field("key", "API key"),), _pexels, 4, note="New keys are paused by Pexels."),
    Service("youtube", "YouTube upload", "publish", "Uploads to your own channel, after you approve. Private until you say otherwise.",
            "https://console.cloud.google.com/projectcreate",
            (("Create a project. Any name is fine, and no bank card is needed.", "https://console.cloud.google.com/projectcreate"),
             ("Press “Enable” on the page of the YouTube Data API v3.", "https://console.cloud.google.com/apis/library/youtube.googleapis.com"),
             ("Under “Audience”, choose “Personal” if Google offers it: then you sign in once. Otherwise choose “External” and add your own email address as a test user. Google then asks you to sign in again every 7 days.",
              "https://console.cloud.google.com/auth/audience"),
             ("Under “Clients”, create a client of the type “Desktop app” and download its .json file.", "https://console.cloud.google.com/auth/clients"),
             "Choose that file here and press “Test and save”. Then press “Connect my channel”."),
            (Field("client_file", "The .json file from Google", kind="json_file"),), _youtube, 5,
            parse=parse_client_file),
    Service("telegram", "Telegram bot", "publish", "Order, watch and approve videos from your phone, wherever you are.",
            "https://t.me/BotFather?text=/newbot",
            ("BotFather opens in Telegram with /newbot already typed. Send it.",
             "Give the bot a name, then a username that ends in “bot”.",
             "Copy the token it sends you, paste it here and press “Test and save”.",
             "Press “Pair my phone” and scan the code. The bot then obeys only you."),
            (Field("token", "Bot token"),), _telegram, 6),
    Service("anthropic", "Claude API", "paid", "Lets Claude write your scripts with your own paid key. It is then asked before the free writers.",
            "https://platform.claude.com/settings/keys",
            ("Open the page and sign in to the Claude Console. It needs its own credit.",
             "Press “Create Key”, give it any name and copy it. It is shown only once.",
             "Paste it here."),
            (Field("model", "Which model", secret=False, kind="choice", options=(("best", "Opus 5.6: the best, very roughly 10 to 20 cents a script"), ("small", "Haiku 5.5: the cheapest, under one cent a script"))),
             Field("key", "API key")), _anthropic, 2, note="Costs money."),
    Service("openai", "ChatGPT API", "paid", "Lets ChatGPT write your scripts with your own paid key. It is then asked before the free writers.",
            "https://platform.openai.com/api-keys",
            ("Open the page and sign in to the OpenAI platform. It needs its own credit.",
             "Press “Create new secret key” and copy it. It is shown only once.",
             "Paste it here."),
            (Field("model", "Which model", secret=False, kind="choice", options=(("best", "GPT-6.3 Astra: the best, very roughly 20 to 40 cents a script"), ("small", "GPT-6 Luna: the cheapest, under one cent a script"))),
             Field("key", "API key")), _openai, 2, note="Costs money."),
]}


def clean_fields(service: Service, raw: dict) -> dict:
    """Tidy what the user pasted. Raises Problem when something is missing."""
    if service.parse:
        text = str(raw.get(service.fields[0].name) or "")
        if not text.strip():
            raise Problem("Choose the file first.")
        out = service.parse(text)
    else:
        out = {}
        for f in service.fields:
            v = str(raw.get(f.name) or "").strip().strip("\"'").strip()
            if f.kind == "choice":
                out[f.name] = v if v in dict(f.options) else f.options[0][0]
                continue
            if not v:
                raise Problem(f"{f.label} is empty.")
            if len(v) > 500 or re.search(r"\s", v) or not v.isprintable() or not v.isascii():
                raise Problem(f"{f.label} does not look right. Copy only the key, with no spaces.")
            out[f.name] = v
    for v in out.values():
        register_secret(v)
    return out


def run_test(service: Service, fields: dict) -> dict:
    """Ask the real service whether these details work."""
    try:
        state, message = service.test(fields)
    except (requests.ConnectionError, requests.Timeout):
        state, message = "offline", f"Could not reach {service.name}. Check the internet, then test again."
    except requests.RequestException as e:
        log.warning("key test for %s failed: %s", service.id, e)
        state, message = "unknown", f"The test for {service.name} did not finish. Try again."
    return {"state": state, "message": redact(message), "at": time.time()}
