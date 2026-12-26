"""Finds free moving clips and cuts out just the seconds a shot needs. No sound, and a licence record for each one."""
from __future__ import annotations

import re
import subprocess
import threading
import time
import unicodedata
from contextlib import nullcontext
from functools import partial
from itertools import zip_longest
from pathlib import Path
from urllib.parse import quote

import numpy as np

from . import PROJECT_URL, __version__, config, net
from .captions import FPS
from .net import get
from .pictures import _EVENTS, _GENERAL, _HEAVY, _cached, _files_in, _is_name, _phrases, _plain, _said, alike, allowed, flat, ranked
from .services import BASE
from .util import DATA, Problem, digest, file_digest, log, probe, replace_retry, run_ffmpeg, side_by_side

VERSION = "clip-1"
AGENT = f"TubeKarigar/{__version__} ({PROJECT_URL})"
LONGEST = 1800       # seconds: whole lectures and films are not worth searching for one good moment
MAX_BYTES = 120_000_000
AT_ONCE = 30_000_000  # a clip up to this size is fetched whole, with one request; from a larger one only the needed seconds are read
SPOTS = (0.12, 0.45, 0.75)  # a long clip can serve three shots, each from another place in it
ROOM = 5.0           # extra seconds that are fetched, so a stretch without a cut can be chosen
# People talking, titles and edited programmes: moving, but not a view of the thing itself.
_TALK = set("""interview interviews lecture lectures talk talks episode trailer teaser news newscast broadcast tutorial webinar presentation presentations keynote speech
conference meeting panel podcast vlog gameplay screencast screencapture wikimania wikipedia wikimedia wikidata wikicon hackathon workshop seminar documentary discussion debate statement
suspect police wanted arrest felony shooting robbery surveillance bodycam court trial unboxing review anleitung announcement introduction promo advert commercial animation animated music song concert sign language signing explained explainer pronunciation propaganda message campaign
cartoon cartoons animations subtitled subtitles illustrated simulation simulations visualization satellite radar goes cira viirs slideshow timeline memorial funeral""".split())


_FINE = {"message", "sign", "language", "song", "music", "concert", "part", "introduction", "wikimedia", "wikipedia", "goes", "conference", "campaign", "review", "timeline"}  # harmless in the name of an album
_LAND = {"mount", "lake", "river", "city", "north", "south", "east", "west", "new", "saint", "san", "great", "national", "park", "bridge", "tower", "island", "the", "of"}  # part of a name, but not what makes it one


def _near(text: str) -> set[str]:
    """The beginnings of the words, so that “bees” and “bee” are the same."""
    letters = "".join(c if unicodedata.category(c)[0] in "LM" else " " for c in text.lower())  # vowel signs belong to the word in Bangla or Hindi
    return {(w.rstrip("s") or w)[:5] for w in letters.split() if len(w) > 2}


def about(title: str, query: str) -> bool:
    """Does the title name what was searched? “Istanbul tram” needs Istanbul, “espresso machine” needs espresso or both words.
    A wrong clip is worse than a good photo."""
    words, has = [w for w in query.split() if _near(w)][:6], _near(title)
    if len(words) > 1 and (names := [w for i, w in enumerate(words) if w[:1].isupper() and (i or _is_name(query) or w.lower() not in _GENERAL)]):
        names = [w for w in names if w.lower() not in _LAND] or names
        return all(_near(w) <= has for w in names)
    clear = [w for w in words if w.lower() not in _GENERAL] or words
    return bool(_near(clear[0]) & has) if clear else False


# ---------------------------------------------------------------- search plug-ins: query, tall -> records

_INFO = {"prop": "videoinfo|categories", "viprop": "url|size|mime|derivatives|extmetadata", "cllimit": "max", "clshow": "!hidden"}
_search_rests = [0.0]
_wikimedia_at_once = threading.Semaphore(2)  # it answers “too many requests” to more


def _best_copy(v: dict) -> tuple[str, int, int, int]:
    """The sharpest ready-made copy up to 1080 lines: far smaller than the original, and always playable. With its size in bytes."""
    made = [(min(int(d["width"]), int(d["height"])), d["src"], int(d["width"]), int(d["height"]), int((d.get("bandwidth") or 0) * (v.get("duration") or 0) / 8)) for d in v.get("derivatives") or []
            if re.fullmatch(r"\d+p\.(vp9\.)?webm", d.get("transcodekey") or "") and d.get("width") and d.get("height")]
    made = [m for m in made if m[0] <= 1100]
    if made:
        return max(made)[1:]
    return v["url"], v.get("width") or 0, v.get("height") or 0, v.get("size") or 0


def _commons_records(d: dict, query: str, sure: bool = False) -> list[dict]:
    """sure: they come from an album about exactly this. Otherwise the title must name it."""
    out = []
    for p in sorted((d.get("query") or {}).get("pages") or [], key=lambda p: p.get("index", 0)):
        v = (p.get("videoinfo") or [{}])[0]
        m, name = v.get("extmetadata") or {}, p["title"].partition(":")[2]
        lic = _plain((m.get("LicenseShortName") or {}).get("value"))
        if not allowed(lic) or not str(v.get("mime")).startswith(("video/", "application/ogg")) or not v.get("height"):
            continue
        if not sure and not (about(name, query) or len(_near(name) & _near(query)) > 1 and not _is_name(query)):
            continue
        url, width, height, size = _best_copy(v)
        out.append({"id": f"commons:{digest(name)}", "source": "Wikimedia Commons", "title": re.sub(r"\.\w+$", "", name),
                    "author": _plain((m.get("Artist") or {}).get("value")) or "Unknown author", "licence": lic, "licence_url": (m.get("LicenseUrl") or {}).get("value", ""),
                    "page": v.get("descriptionurl", ""), "url": url, "width": width, "height": height, "seconds": float(v.get("duration") or 0), "album": True, "whole": 0 < size <= AT_ONCE,
                    "albums": " ".join(c["title"].partition(":")[2] for c in p.get("categories") or [])[:600]})
    return out


def _names(query: str) -> list[str]:
    """What an album of clips could be called: “Videos of coffee beans”, “Videos of coffee”, “Videos of Istanbul”."""
    out = []
    for p in _phrases(query):
        p = p if _is_name(query) or p[:1].isupper() else p.lower()
        other = p[:-3] + "y" if p.endswith("ies") else p[:-1] if p.endswith("s") and not p.endswith("ss") else re.sub(r"([^aeiou])y$", r"\1ie", p) + "s"
        out += [f"Videos of {n}" for n in dict.fromkeys((other, p))]
    return out


class Albums:
    """All albums of clips for one video are looked up in one request."""

    def __init__(self):
        self.expected: list[str] = []
        self.known: dict[str, list[tuple[str, bool]]] = {}  # the album, and whether it is about the whole search
        self.lock = threading.Lock()

    def expect(self, queries) -> None:
        with self.lock:
            self.expected = list(dict.fromkeys(queries))[:40]

    def of(self, query: str) -> list[tuple[str, bool]]:
        with self.lock:
            asked = [q for q in dict.fromkeys([query, *self.expected]) if q not in self.known]
        if query in asked:
            found = _files_in([n for q in asked for n in _names(q)])
            for q in asked:
                self.known[q] = list({found[n][0]: (found[n][0], i < 2) for i, n in reversed(list(enumerate(_names(q)))) if found[n][1] or found[n][2]}.values())[::-1][:2]
        return self.known[query]


albums = Albums()


def _in_album(title: str, query: str, sure: bool) -> list[dict]:
    ask = partial(net.wikimedia, "Wikimedia Commons", f"{BASE['commons']}/w/api.php", generator="categorymembers")
    out = _commons_records(ask(gcmtitle=title, gcmtype="file", gcmlimit=50, **_INFO), query, sure)
    if len(out) < 4:  # “Videos of rivers” holds an album for every country
        d = ask(gcmtitle=title, gcmtype="subcat", gcmlimit=60, prop="categoryinfo")
        inner = [(p["title"], (p.get("categoryinfo") or {}).get("files", 0)) for p in (d.get("query") or {}).get("pages") or []]
        fit = sorted((x for x in inner if x[1] >= 2 and not _said(x[0]) & (_HEAVY | _EVENTS | _TALK) - _said(title)), key=lambda x: -min(x[1], 60))
        for t, _ in fit[:3]:
            out += _commons_records(ask(gcmtitle=t, gcmtype="file", gcmlimit=50, **_INFO), query, sure)
    return out


def commons(query: str, tall: bool) -> list[dict]:
    def fetch():
        out = [r for title, sure in albums.of(query) for r in _in_album(title, query, sure)]
        for _ in range(4) if time.monotonic() >= _search_rests[0] else ():  # its search is often “too busy”, and answers a moment later
            d = net.wikimedia("Wikimedia Commons", f"{BASE['commons']}/w/api.php", generator="search", gsrnamespace=6, gsrlimit=40, gsrsearch=f"{query} filetype:video", **_INFO)
            if "error" not in d:
                out = _commons_records(d, query) + out
                break
            net.sleep(1.5)
        else:
            _search_rests[0] = max(_search_rests[0], time.monotonic() + 60)
        return list({r["id"]: r for r in out}.values())
    return _cached("clips-commons-4", query, tall, fetch)


def pixabay(query: str, tall: bool) -> list[dict]:
    def fetch():
        d = get("Pixabay", f"{BASE['pixabay']}/api/videos/", params={"key": config.keys("pixabay").get("key"), "q": query[:100], "video_type": "film", "safesearch": "true", "per_page": 50}).json()
        out = []
        for x in d.get("hits") or []:
            copies = x.get("videos") or {}
            v = next((copies[k] for k in ("medium", "small", "large") if (copies.get(k) or {}).get("url") and copies[k].get("size", 0) <= MAX_BYTES), None)
            if v:
                out.append({"id": f"pixabay-clip:{x['id']}", "source": "Pixabay", "title": _plain(x.get("tags")) or "Clip", "author": _plain(x.get("user")) or "Unknown author",
                            "licence": "Pixabay Content License", "licence_url": "https://pixabay.com/service/license-summary/", "page": x.get("pageURL") or "",
                            "url": v["url"], "width": v.get("width") or 0, "height": v.get("height") or 0, "seconds": float(x.get("duration") or 0), "whole": True})
        return out
    return _cached("clips-pixabay-1", query, tall, fetch, hours=24) if config.keys("pixabay") else []


def pexels(query: str, tall: bool) -> list[dict]:
    def fetch():
        d = get("Pexels", f"{BASE['pexels']}/v1/videos/search", headers={"Authorization": config.keys("pexels").get("key")},
                params={"query": query, "orientation": "portrait" if tall else "landscape", "per_page": 40}).json()
        out = []
        for x in d.get("videos") or []:
            copies = [f for f in x.get("video_files") or [] if f.get("link") and f.get("width") and f.get("height") and min(f["width"], f["height"]) <= 1100]
            if copies:
                v = max(copies, key=lambda f: min(f["width"], f["height"]))
                title = _plain((x.get("url") or "").rstrip("/").rpartition("/")[2].replace("-", " "))
                out.append({"id": f"pexels-clip:{x['id']}", "source": "Pexels", "title": re.sub(r"\s*\d+$", "", title) or "Clip", "author": _plain((x.get("user") or {}).get("name")) or "Unknown author",
                            "licence": "Pexels License", "licence_url": "https://www.pexels.com/license/", "page": x.get("url") or "",
                            "url": v["link"], "width": v["width"], "height": v["height"], "seconds": float(x.get("duration") or 0), "whole": True})
        return out
    return _cached("clips-pexels-1", query, tall, fetch) if config.keys("pexels") else []


# NASA's archive needs no key, and NASA's own films are free of copyright. It is asked only when a search is about its world,
# and only films by NASA itself that show a plain view are taken: no other maker, no briefings, no people with something to say.
_SPACE = set("""space rocket rockets launch launchpad nasa moon lunar mars martian planet planets earth sun solar eclipse saturn jupiter venus mercury neptune uranus pluto asteroid comet meteor galaxy galaxies nebula
stars universe cosmos cosmic telescope hubble webb astronaut astronauts cosmonaut spacecraft spaceship satellite orbit spacewalk shuttle apollo artemis orion rover perseverance curiosity ingenuity voyager iss
hurricane hurricanes typhoon typhoons cyclone cyclones aurora auroras lightning""".split())
_VIEW = re.compile(r"b-?\s?roll|\bviews?\b|time-?\s?lapse|\bsped up\b|fly-?\s?(?:over|around)|footage|\b4k\b|on-?board camera|\brising\b|\bsets\b|\bcaptured?s?\b", re.I)
_CHAT = set("""week briefing briefings coverage commentary tip tips share shares candidate candidates report episode select selects announce announces how what why who when benefit benefits pandemic name names naming
reveal explain explains recap overview expert ask asked meet career intern interns student students challenge contest celebrate celebrates anniversary mission video file approaches getting selfie ask viewing safely promo official live hosts en de del la""".split())
_OTHERS = re.compile(r"©|\(c\)|copyright|courtesy|licen[sc]ed|getty|shutterstock|pond5|artbeats|istock|storyblocks|permission|credits?:(?!\s*nasa)|(?:footage|video|images?) (?:by|from|provided by) (?!nasa|the (?:international )?space station|orion|space)", re.I)


def nasa_view(d: dict, query: str) -> bool:
    """Is this film by NASA itself, a plain view, and about the search?"""
    title, who = d.get("title") or "", f"{d.get('photographer') or ''} {d.get('secondary_creator') or ''}".strip()
    return bool((not who or "NASA" in who) and not _OTHERS.search(f"{title} {who} {d.get('description') or ''}") and _VIEW.search(title) and not _said(title) & _CHAT - _said(query) and about(title, query))


def _nasa_file(address: str) -> str:
    """The archive writes its addresses with blanks in them, and without https."""
    return quote(re.sub(r"^https?://images-assets\.nasa\.gov", BASE["nasa_files"], address), safe=":/~%")


def nasa(query: str, tall: bool) -> list[dict]:
    def look(d: dict, href: str) -> dict | None:
        files = [_nasa_file(u) for u in get("NASA", href, trip=False).json() if isinstance(u, str)]
        url = next((u for size in ("large", "medium", "orig") for u in files if u.endswith(f"~{size}.mp4") and u.startswith(BASE["nasa_files"] + "/")), None)
        v = probe(url) if url else {"video": None}
        if not v["video"] or (v["duration"] or 0) > (4 * LONGEST if d["title"].startswith("Earth") else 900):  # a long one is a broadcast, with title cards and guests
            return None
        who = _plain(d.get("photographer"))
        return {"id": f"nasa:{digest(d['nasa_id'])}", "source": "NASA", "title": _plain(d["title"]), "author": who if "NASA" in who and len(who) < 50 else "NASA", "licence": "Public domain",
                "licence_url": "https://www.nasa.gov/nasa-brand-center/images-and-media/", "page": f"https://images.nasa.gov/details/{quote(d['nasa_id'], safe='')}", "url": url,
                "width": v["video"]["width"], "height": v["video"]["height"], "seconds": v["duration"] or 0, "whole": False, "long": True}

    def fetch():
        found = get("NASA", f"{BASE['nasa']}/search", params={"q": query[:100], "media_type": "video", "page_size": 100}, timeout=(8, 25)).json()["collection"]["items"]
        plain, titles = [], set()
        for i in found:
            d = i["data"][0]
            if nasa_view(d, query) and (look_alike := alike(d["title"])) not in titles:
                titles.add(look_alike)
                plain.append((d, _nasa_file(i["href"])))

        def one(d, href):
            try:
                return look(d, href) if href.startswith(BASE["nasa_files"] + "/") else None
            except (Problem, ValueError, subprocess.TimeoutExpired) as e:
                log.info("NASA clip %s: %s", d.get("nasa_id"), type(e).__name__)
        return [r for r in side_by_side([partial(one, *p) for p in plain[:6]], 3) if r]
    return _cached("clips-nasa-3", query, tall, fetch) if _said(query) & _SPACE else []


SOURCES = [("Pixabay", pixabay), ("Pexels", pexels), ("NASA", nasa), ("Wikimedia Commons", commons)]


# ---------------------------------------------------------------- cutting

def _whole_file(rec: dict, out: Path) -> None:
    """Fetch a clip with one request. Pixabay and Pexels do not hand out a part of a file, and their clips are short."""
    r = get(f"The clip site ({rec['source']})", rec["url"], attempts=3, trip=False, longest=20, stream=True, timeout=(8, 40), headers=net.identity() if "wikimedia.org/" in rec["url"] else {})
    started, n = time.monotonic(), 0
    with r, open(out, "wb") as f:
        if not r.headers.get("content-type", "").startswith(("video/", "application/ogg", "application/octet-stream", "binary/")):
            raise Problem("That address is not a clip.")
        for part in r.iter_content(1 << 18):
            f.write(part)
            n += len(part)
            if n > MAX_BYTES or time.monotonic() - started > 150:
                raise Problem("The clip is too large or too slow.")


def bars(part: np.ndarray) -> tuple[int, int, int, int] | None:
    """Black edges around the real picture, in 160ths from the left, top, right and bottom. None when there are none."""
    def edge(light: np.ndarray) -> int:
        n = int(np.argmax(light > 24)) if (light > 24).any() else 0
        return n + 1 if 3 <= n <= 60 else 0
    rows, columns = np.percentile(part, 98, axis=(0, 2)), np.percentile(part, 98, axis=(0, 1))
    found = edge(columns), edge(rows), edge(columns[::-1]), edge(rows[::-1])
    return found if any(found) else None


def _card(a: np.ndarray) -> bool:
    """A title or a chart is even to the last dot. A bird in a plain sky is not."""
    return bool(flat(a) and ((np.abs(np.diff(a, axis=0)).max(2)[:, :-1] == 0) & (np.abs(np.diff(a, axis=1)).max(2)[:-1] == 0)).mean() >= 0.7)


def steady(path: Path, need: float) -> tuple[float, float, tuple[int, int, int, int] | None]:
    """Where a calm stretch begins, how long it lasts, and its black edges: no cut to another scene, not dark, not a title card, really moving."""
    raw = run_ffmpeg(["-i", path, "-vf", "fps=8,scale=160:160:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], timeout=60, quiet=True).stdout
    a = np.frombuffer(raw, np.uint8).reshape(-1, 160, 160, 3).astype(np.int16)
    if len(a) < 8:
        raise Problem("The clip is too short.")
    grey = a.mean(3)
    step = np.abs(np.diff(grey, axis=0)).mean((1, 2))
    usual = float(np.median(step))
    edges = [0, *(i + 1 for i, s in enumerate(step) if s > 16 and s > 5 * usual + 4), len(a)]
    begin, end = max(zip(edges, edges[1:]), key=lambda e: e[1] - e[0])
    if (end - begin) / 8 < need * 0.75:
        raise Problem("The clip changes its view too quickly.")
    part = grey[begin:end]
    if np.median(part.mean((1, 2))) < 34 or np.median(part.std((1, 2))) < 6:
        raise Problem("The clip is dark or empty.")
    if step[begin:end - 1].mean() < 0.22:
        raise Problem("Nothing moves in this clip.")
    if _card(a[(begin + end) // 2]):
        raise Problem("The clip shows a title or a chart.")
    first = begin / 8 + (0.15 if begin else 0)  # a cut can lie between two looks
    return first, end / 8 - first - (0.15 if end < len(a) else 0), bars(part)


def cut(rec: dict, need: float) -> tuple[Path, float, float]:
    """The seconds for one shot, as a small file that is quick to draw. Returns the file, where to begin in it, and how much there is."""
    whole, spot = rec["seconds"], rec.get("spot", 0)
    start = min(max(0.0, whole - need), whole * SPOTS[spot]) if whole > need + 1 else 0.0
    length = min(whole - start, need + ROOM)
    out = DATA / "cache" / "clips" / f"{digest(VERSION, rec['url'], round(start, 1), round(length, 1))}.mp4"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        raw, tmp = (out.with_name(f"{out.stem}.{threading.get_ident()}.{end}") for end in ("raw", "tmp.mp4"))
        gate = _wikimedia_at_once if "wikimedia.org/" in rec["url"] else nullcontext()
        try:
            if rec["whole"]:
                with gate:
                    _whole_file(rec, raw)
                gate = nullcontext()
                source = ["-i", raw]
            else:  # only web addresses may be opened, never a file of this computer that a playlist names
                source = ["-user_agent", AGENT, "-protocol_whitelist", "http,https,tls,tcp", "-rw_timeout", "20000000", "-reconnect_on_http_error", "429,503", "-reconnect_delay_max", "16", "-i", rec["url"]]
            with gate:
                run_ffmpeg(["-ss", f"{start:.2f}", "-t", f"{length:.2f}", *source, "-map", "0:v:0", "-an", "-sn", "-vf",
                            f"scale='min(iw,1920)':'min(ih,1920)':force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,setsar=1,fps={FPS},format=yuv420p",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-g", "15", "-movflags", "+faststart", tmp], timeout=150, quiet=True)
            if (probe(tmp)["duration"] or 0) < 1:  # the site stopped answering half way
                raise Problem("The clip could not be fetched.")
            replace_retry(tmp, out)
        finally:
            raw.unlink(missing_ok=True)
            tmp.unlink(missing_ok=True)
    begin, have, black = steady(out, need)
    if black:  # black edges from the film are cut away once, here
        left, top, right, bottom = black
        neat = out.with_name(f"{out.stem}-neat.mp4")
        if not neat.exists():
            tmp = out.with_name(f"{out.stem}.{threading.get_ident()}.neat.mp4")
            try:
                run_ffmpeg(["-i", out, "-vf", f"crop=trunc(iw*{160 - left - right}/320)*2:trunc(ih*{160 - top - bottom}/320)*2:iw*{left}/160:ih*{top}/160",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-g", "15", "-movflags", "+faststart", tmp], timeout=90)
                replace_retry(tmp, neat)
            finally:
                tmp.unlink(missing_ok=True)
        out = neat
    return out, begin, have


# ---------------------------------------------------------------- which clip for which shot

def fits(rec: dict, asked: set[str]) -> bool:
    return (allowed(rec["licence"]) and min(rec["width"], rec["height"]) >= 460 and 2.5 <= rec["seconds"] <= LONGEST * (4 if rec.get("long") else 1)
            and not _said(rec["title"]) & (_TALK | _HEAVY | _EVENTS) - asked and not _said(rec.get("albums", "")) & (_TALK - _FINE) - asked)


def order(free: list[int], half: bool) -> tuple[list[int], int]:
    """Which shots are asked first, and how many clips are enough. Half: every other shot, and the ones between only when those find nothing."""
    return ([*free[::2], *free[1::2]], (len(free) + 1) // 2) if half else (free, len(free))


def find(scenes: list[dict], shots: list[dict], half: bool, fmt: str, check, tick, taken=()) -> dict[int, tuple[Path, dict, str]]:
    """A clip for each shot, or for half of them, where one fits. The others are left out and get a photo. taken: shots that already have a picture."""
    wanted, enough = order([n for n in range(len(shots)) if n not in taken], half)
    tall = fmt == "short"
    net.patience.check = check
    searches = list(dict.fromkeys(q for s in scenes for q in s.get("search") or s.get("spare") or []))
    albums.expect(searches)
    asked = _said(" ".join(searches))
    pool: dict[str, list[dict]] = {}

    def results(query: str) -> list[dict]:
        if query not in pool:
            rows = []
            for name, source in SOURCES:
                check()
                try:
                    good = [r for r in source(query, tall) if fits(r, asked)]
                    rows.append(ranked(query, good, tall) if name == "Wikimedia Commons" else good)
                except Problem as e:
                    log.info("clips for “%s”: %s", query, e)
            pool[query] = [r for row in zip_longest(*rows) for r in row if r]
        return pool[query]

    out: dict[int, tuple[Path, dict, str]] = {}
    tried: set[tuple[str, int]] = set()
    bad: set[str] = set()
    shown: dict[str, list[int]] = {}
    looks: dict[str, int] = {}

    def next_clip(n: int) -> dict | None:
        scene = scenes[shots[n]["scene"]]
        need = (shots[n]["end"] - shots[n]["start"]) / FPS
        found = [r for q in scene.get("search") or scene.get("spare") or [] for r in results(q)]
        for spot in range(len(SPOTS)):  # every clip once, before any clip shows another of its moments
            for r in found:
                if (r["id"], spot) in tried or r["id"] in bad or r["seconds"] < need * 0.8 or (spot and r["seconds"] < 14 * (spot + 1)):
                    continue
                if any(abs(n - m) < 4 for m in shown.get(r["id"], [])) or (not spot and looks.get(alike(r["title"]) or r["id"], 0) >= 3):
                    continue
                return {**r, "spot": spot}
        return None

    def attempt(n: int, rec: dict):
        try:
            return cut(rec, (shots[n]["end"] - shots[n]["start"]) / FPS)
        except Problem as e:
            log.info("clip %s skipped: %s", rec["id"], e)
            return None

    tick(0, enough, "clips")
    for _ in range(5):  # a clip that turns out to be unusable is replaced by the next one
        plan: dict[int, dict] = {}
        for n in wanted:
            if len(out) + len(plan) < enough and n not in out and (rec := next_clip(n)):
                tried.add((rec["id"], rec["spot"]))
                shown.setdefault(rec["id"], []).append(n)
                looks[look] = looks.get(look := alike(rec["title"]) or rec["id"], 0) + 1
                plan[n] = rec
        if not plan:
            break
        done = side_by_side([partial(attempt, n, r) for n, r in plan.items()], 3, check, lambda k: tick(min(len(out) + k, enough), enough, "clips"), patient=False)
        for (n, rec), got in zip(plan.items(), done):
            if got:
                path, begin, have = got
                need = (shots[n]["end"] - shots[n]["start"]) / FPS
                begin += max(0.0, have - need) / 2 if have > need else 0
                name = rec["id"] + (f"@{rec['spot']}" if rec["spot"] else "")
                out[n] = (path, {**rec, "id": name, "clip": True, "from": round(begin, 2), "slow": round(max(1.0, need / have), 3)}, file_digest(path))
            else:
                shown[rec["id"]].remove(n)
                if not rec["spot"]:
                    bad.add(rec["id"])
    return out
