"""Settings and keys, kept in data/config.json. Keys are encrypted and never sent back to the browser."""
from __future__ import annotations

import re
import threading
import time

from . import __author__
from .languages import LANGUAGES, VOICES
from .protect import protect, unprotect
from .util import DATA, read_json, register_secret, write_json

_lock = threading.RLock()

DEFAULT_SETTINGS = {
    "creator_name": __author__,
    "ui_language": "en",      # en | bn
    "theme": "auto",          # auto | light | dark
    "video_language": "",     # empty: follow the browser
    "voices": {},             # the voice last used for each language
    "aloud": {},              # for each language: “Worcester = Wooster”, one on each line
    "made_with": False,       # adds “Made with TubeKarigar” to the description text
    "contact": "",            # email or website, sent only to Wikimedia, which then answers more often
    "auto_videos_per_day": 1,
}
ALLOWED = {
    "ui_language": {"en", "bn"},
    "theme": {"auto", "light", "dark"},
    "video_language": {"", *LANGUAGES},
    "made_with": {True, False},
}


def _path():
    return DATA / "config.json"


def load() -> dict:
    with _lock:
        c = read_json(_path(), {}) or {}
        c.setdefault("keys", {})
        c.setdefault("tests", {})
        c["settings"] = {**DEFAULT_SETTINGS, **{k: v for k, v in (c.get("settings") or {}).items() if k in DEFAULT_SETTINGS}}
        for service, fields in list(c["keys"].items()):
            plain = {k: unprotect(v) for k, v in fields.items()}
            if None in plain.values():  # copied from another PC or Windows user: ask for it again
                c["keys"].pop(service)
                c["tests"].pop(service, None)
                continue
            for v in plain.values():
                register_secret(v)
            c["keys"][service] = plain
        return c


def _save(c: dict) -> None:
    locked = {s: {k: protect(v) for k, v in f.items()} for s, f in c["keys"].items()}
    write_json(_path(), {**c, "keys": locked})


def keys(service: str) -> dict:
    return dict(load()["keys"].get(service) or {})


def save_keys(service: str, fields: dict, result: dict) -> None:
    with _lock:
        c = load()
        c["keys"][service] = fields
        c["tests"][service] = result
        _save(c)


def save_test(service: str, result: dict) -> None:
    with _lock:
        c = load()
        if service in c["keys"]:
            c["tests"][service] = result
            _save(c)


def delete_keys(service: str) -> None:
    with _lock:
        c = load()
        c["keys"].pop(service, None)
        c["tests"].pop(service, None)
        _save(c)


def settings() -> dict:
    return load()["settings"]


def update_settings(changes: dict) -> dict:
    """Apply only known settings with valid values. Raises ValueError with a plain message."""
    clean = {}
    for k, v in changes.items():
        if k == "voices":
            if not isinstance(v, dict) or any(l not in LANGUAGES or not isinstance(i, str) or VOICES.get(i, {}).get("language") != l for l, i in v.items()):
                raise ValueError("That is not a valid voice.")
            clean[k] = {**settings()["voices"], **v}
            continue
        if k == "aloud":
            if not isinstance(v, dict) or any(l not in LANGUAGES or not isinstance(x, str) or len(x) > 12000 for l, x in v.items()):
                raise ValueError("That list is too long.")
            clean[k] = {**settings()["aloud"], **v}
            continue
        if isinstance(v, (list, dict)):
            raise ValueError(f"That is not a valid choice for {k}.")
        if k not in DEFAULT_SETTINGS:
            raise ValueError(f"Unknown setting: {k}")
        if k in ALLOWED and v not in ALLOWED[k]:
            raise ValueError(f"That is not a valid choice for {k}.")
        if k == "creator_name":
            v = " ".join(str(v).split())[:80]
            if not v:
                raise ValueError("The creator name cannot be empty.")
        if k == "contact":
            v = str(v).strip()
            if v and not re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+|https?://[\w./~%#?=&-]+", v, re.A) or len(v) > 120:
                raise ValueError("Type an email address or a website that starts with https://, or leave it empty.")
        if k == "auto_videos_per_day":
            if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= 3:
                raise ValueError("Automatic videos must be between 1 and 3 a day.")
        clean[k] = v
    with _lock:
        c = load()
        c["settings"].update(clean)
        _save(c)
        return c["settings"]


# ---------------------------------------------------------------- free-limit meter

def note_limit(service: str, limit: int, left: int, per: str = "day") -> None:
    """Remember what a service itself reported about its free limit."""
    with _lock:
        c = load()
        c.setdefault("limits", {})[service] = {"limit": limit, "left": left, "per": per, "seen": time.time()}
        _save(c)


def limits() -> dict:
    return load().get("limits") or {}


# ---------------------------------------------------------------- connected accounts: only what may be shown, the secret part is under “keys”

def account(name: str) -> dict | None:
    return (load().get("accounts") or {}).get(name)


def save_account(name: str, info: dict | None) -> None:
    with _lock:
        c = load()
        accounts = c.setdefault("accounts", {})
        if info is None:
            accounts.pop(name, None)
        else:
            accounts[name] = info
        _save(c)
