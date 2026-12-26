"""Polite requests: wait and retry, and rest a service that keeps failing."""
from __future__ import annotations

import threading
import time

import requests

from . import APP_NAME, PROJECT_URL, __version__, config
from .services import call
from .util import Problem, log


class Breaker:
    """After a few failures in a row, skip a service for a while instead of waiting on it again."""

    def __init__(self, failures: int = 3, rest: float = 600):
        self.failures, self.rest = failures, rest
        self._state: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()

    def resting(self, name: str) -> bool:
        with self._lock:
            n, until = self._state.get(name, (0, 0.0))
            return n >= self.failures and time.monotonic() < until

    def failed(self, name: str) -> None:
        with self._lock:
            n = self._state.get(name, (0, 0.0))[0] + 1
            self._state[name] = (n, time.monotonic() + self.rest)

    def worked(self, name: str) -> None:
        with self._lock:
            self._state.pop(name, None)


breaker = Breaker()
sleep = time.sleep  # replaced in tests


def parts(r: requests.Response, size: int):
    """A file piece by piece. A connection that breaks on the way costs this file, not the whole video."""
    try:
        yield from r.iter_content(size)
    except requests.RequestException:
        raise Problem("The connection broke in the middle of the file.") from None


def get(name: str, url: str, attempts: int = 3, trip: bool = True, longest: int = 12, rest=None, **kw) -> requests.Response:
    """GET with retries. Raises Problem when the service cannot answer. trip=False: a failure here does not rest the whole service."""
    if trip and breaker.resting(name):
        raise Problem(f"{name} keeps failing, so it is resting for a few minutes.")
    why = ""
    for i in range(attempts):
        wait = 2.0 * (i + 1)
        try:
            r = call("GET", url, **kw)
            if r.status_code < 400:
                breaker.worked(name)
                return r
            why = f"error {r.status_code}"
            if r.status_code not in (408, 425, 429) and r.status_code < 500:
                raise Problem(f"{name} refused the request ({why}).")
            after = r.headers.get("retry-after", "")
            if after.isdigit():
                if int(after) > longest:  # nobody wants to watch that: use another way now
                    break
                wait = max(wait, int(after))
        except requests.RequestException as e:
            why = "no answer"
            log.info("%s: %s", name, type(e).__name__)
        if i + 1 < attempts:
            (rest or sleep)(wait)
    if trip:
        breaker.failed(name)
    raise Problem(f"{name} did not answer ({why}).")


# ---------------------------------------------------------------- Wikimedia (Commons and Wikipedia)

class Pace:
    """Wikimedia allows 10 requests a minute to an app without a contact address, and 200 with one
    (mediawiki.org/wiki/Wikimedia_APIs/Rate_limits, read in December 2026). A few may go at once, the rest wait their turn."""

    def __init__(self):
        self.lock = threading.Lock()
        self.due = 0.0  # when the next request would be due if all were evenly spaced

    def wait(self, per_minute: float) -> float:
        """Take the next turn, and return how long to wait for it."""
        gap, now = 60 / per_minute, time.monotonic()
        with self.lock:
            due = max(self.due, now)
            self.due = due + gap
        return max(0.0, due - now - gap * (min(per_minute, 40) - 1))


pace = Pace()
_one_at_a_time = threading.Lock()
patience = threading.local()  # .check is called while waiting, so that Stop works at once


def contact() -> str:
    return config.settings()["contact"] or PROJECT_URL


def identity() -> dict:
    """Who is asking. The contact address goes to Wikimedia only."""
    c = contact()
    return {"User-Agent": f"{APP_NAME}/{__version__} ({c}) python-requests/{requests.__version__}"} if c else {}


def wikimedia(name: str, address: str, **params) -> dict:
    check = getattr(patience, "check", lambda: None)

    def rest(seconds: float) -> None:
        for _ in range(round(seconds / 0.25)):
            check()
            sleep(0.25)
    while not _one_at_a_time.acquire(timeout=0.25):
        check()
    try:
        rest(pace.wait(180 if contact() else 9))
        d = get(name, address, attempts=4, longest=31, rest=rest, params={"action": "query", "format": "json", "formatversion": 2, **params}, headers=identity()).json()
    except ValueError:
        raise Problem(f"{name} gave an answer that cannot be read.") from None
    finally:
        _one_at_a_time.release()
    return d if isinstance(d, dict) else {}
