"""Finds a different picture for every shot and keeps a licence record for each one."""
from __future__ import annotations

import html
import re
import threading
import time
from functools import partial
from itertools import zip_longest
from pathlib import Path

import numpy as np

from . import config, net
from .languages import EDITION
from .languages import get as get_language
from .net import get
from .services import BASE
from .text import split_words
from .util import DATA, Problem, digest, file_digest, log, probe, read_json, replace_retry, run_ffmpeg, side_by_side, write_atomic, write_json

MAX_BYTES = 40_000_000
FREE = re.compile(r"^((CC0( 1\.0)?|Public domain|CC BY \d(\.\d)?)( [a-z]{2,4})?|Pixabay Content License|Pexels License)$", re.I)


MADE_WITH_AI, YOURS = "Made with AI", "Your own"
CARTOON, FLUENT = "Cartoon by TubeKarigar", "https://github.com/microsoft/fluentui-emoji"


def allowed(licence: str) -> bool:
    """Only CC0, public domain, plain CC BY, and the free Pixabay and Pexels licences. Never BY-SA, NC or ND."""
    return bool(FREE.match(" ".join((licence or "").split())))


# ---------------------------------------------------------------- search plug-ins: query, tall -> records

def _cached(name: str, query: str, tall: bool, fetch, hours: float = 24 * 60) -> list[dict]:
    """The same search is not sent twice. Pixabay's picture addresses are only good for a day, so those answers expire."""
    path = DATA / "cache" / "search" / f"{digest(name, query.lower().strip(), tall)}.json"
    if path.exists() and time.time() - path.stat().st_mtime < hours * 3600 and (hit := read_json(path)):
        return hit
    hit = fetch()
    if hit:
        write_json(path, hit)
    return hit


def _plain(s) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(s or ""))).split())[:200]


def commons_size(thumb: str, width: int) -> str:
    """The largest ready-made copy. Wikimedia throttles downloads of full originals, and allows only fixed widths."""
    thumb = thumb.split("?")[0]
    if "/thumb/" not in thumb:
        return thumb
    step = next((s for s in (3840, 1920, 1280) if s < width), 1280)
    return re.sub(r"/\d+px-(?=[^/]*$)", f"/{step}px-", thumb)


_search_rests = [0.0]  # until then, Wikimedia's search is not asked again


_PHOTO = {"prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 1280}


def _commons_records(d: dict, album: bool) -> list[dict]:
    out = []
    for p in sorted((d.get("query") or {}).get("pages") or [], key=lambda p: p.get("index", 0)):
        i = (p.get("imageinfo") or [{}])[0]
        m = i.get("extmetadata") or {}
        lic = _plain((m.get("LicenseShortName") or {}).get("value"))
        if not allowed(lic) or i.get("mime") not in ("image/jpeg", "image/png", "image/webp"):
            continue
        name = p["title"].partition(":")[2]
        out.append({"id": f"commons:{digest(name)}", "source": "Wikimedia Commons",
                    "title": re.sub(r"\.\w+$", "", name),
                    "author": _plain((m.get("Artist") or {}).get("value")) or "Unknown author", "licence": lic,
                    "licence_url": (m.get("LicenseUrl") or {}).get("value", ""), "page": i.get("descriptionurl", ""),
                    "url": commons_size(i.get("thumburl") or i["url"], i["width"]), "width": i["width"], "height": i["height"],
                    "praised": bool((m.get("Assessments") or {}).get("value")), "album": album})
    return out


def _forms(phrase: str) -> list[str]:
    """An album can be named “Espresso cups” or “Padma Bridge”: the other number and capital letters are tried too."""
    if phrase.endswith("ies"):
        other = phrase[:-3] + "y"
    elif phrase.endswith("s") and not phrase.endswith("ss"):
        other = phrase[:-1]
    elif re.search(r"[^aeiou]y$", phrase):
        other = phrase[:-1] + "ies"
    else:
        other = phrase + ("es" if re.search(r"(s|x|z|ch|sh)$", phrase) else "s")
    return list(dict.fromkeys(n[:1].upper() + n[1:] for n in (other, phrase, phrase.title())))


def _files_in(names: list[str]) -> dict[str, tuple[str, int, int]]:
    """For each album name on Wikimedia Commons: its real title, how many files it holds, and how many smaller albums."""
    out, names = {}, list(dict.fromkeys(names))
    for part in (names[i:i + 50] for i in range(0, len(names), 50)):
        q = net.wikimedia("Wikimedia Commons", f"{BASE['commons']}/w/api.php", titles="|".join(f"Category:{n}" for n in part), prop="categoryinfo|templates|links",
                          tltemplates="Template:Category redirect", tllimit="max", plnamespace=14, pllimit="max", redirects=1).get("query") or {}
        moved = {m["from"]: m["to"] for kind in ("normalized", "redirects") for m in q.get(kind) or []}
        pages = {p["title"]: p for p in q.get("pages") or []}
        for n in part:
            title = f"Category:{n}"
            for _ in range(3):
                title = moved.get(title, title)
            p = pages.get(title) or {}
            info = p.get("categoryinfo") or {}
            if p.get("templates") and p.get("links"):  # “Lions” only points to “Panthera leo”
                out[n] = (p["links"][0]["title"], 5, 5)
            else:
                out[n] = (title, 0, 0) if info.get("hidden") else (title, info.get("files", 0), info.get("subcats", 0))
    return out


def _words(query: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:['’-][^\W_]+)*", query)[:6]


def _is_name(query: str) -> bool:
    """“Padma Bridge” is one certain thing, “river boat” is any."""
    return any(w[:1].isupper() for w in _words(query)[1:])


def _phrases(query: str) -> list[str]:
    """What an album could be called, the most exact first: “roasted coffee beans”, “coffee beans”, “beans”, “coffee”."""
    words = _words(query)
    if len(words) < 2:
        return words
    if _is_name(query) or len(words) > 4:  # a wrong photo is worse than none: names and whole sentences are never taken apart
        return [" ".join(words)]
    alone = [w for w in reversed(words) if len(w) > 2 and w.lower() not in _GENERAL and w.lower().rstrip("s") not in _GENERAL and not w.lower().endswith("ing")]
    first = [" ".join(words[:-1])] if len(words) > 2 and not words[-2].lower().endswith("ing") else []  # “mobile phone charging” is about a mobile phone, not about any phone
    return list(dict.fromkeys([*[" ".join(words[i:]) for i in range(len(words) - 1)][:3], *first, *alone[:2]]))


# Alone these words say too little: “coffee ceremony” must never end in an album of military ceremonies.
_GENERAL = set("""old new big small little large young happy sad busy beautiful colorful colourful red blue green white black golden fresh hot cold warm modern ancient traditional empty crowded
dark bright high low fast slow rich poor early late first last people person man woman men women child children boy girl group crowd view scene background life day night morning evening year time place
thing way ceremony ceremonies event festival process concept idea world country city history story part side top close detail family friend hand face body color colour light power system work""".split())


class Albums:
    """Which album fits which search. All searches of a video are looked up in one request."""

    def __init__(self):
        self.expected: list[str] = []
        self.known: dict[str, str | None] = {}
        self.lock = threading.Lock()

    def expect(self, queries) -> None:
        with self.lock:
            self.expected = list(dict.fromkeys(queries))[:40]

    def of(self, query: str) -> str | None:
        with self.lock:
            asked = [q for q in dict.fromkeys([query, *self.expected]) if q not in self.known]
        if query in asked:
            found = _files_in([n for q in asked for p in _phrases(q) for n in _forms(p)])
            for q in asked:
                self.known[q] = next((found[n][0] for p in _phrases(q) for n in _forms(p) if found[n][1] >= 5 or found[n][2] >= 5), None)
        return self.known[query]


albums = Albums()


# Smaller albums that hold something else than plain photos of the subject.
_SIDE = {"art", "painting", "drawing", "illustration", "map", "logo", "heraldry", "coat", "dead", "stamp", "video", "sound", "audio", "icon", "svg", "book", "statue", "sculpture", "unidentified", "people", "name", "history",
         "historical", "museum", "taxidermied", "skull", "skeleton", "anatomy", "diagram", "chart", "poster", "sign", "toy", "model", "costume", "film", "distribution", "disease", "roadkill", "hunting", "fur", "skin", "by"}


def _photos_in(title: str) -> list[dict]:
    out, more = [], {}
    for _ in range(2):  # many photos there have licences this app does not use, so look a little further
        d = net.wikimedia("Wikimedia Commons", f"{BASE['commons']}/w/api.php", generator="categorymembers", gcmtitle=title, gcmtype="file", gcmlimit=50, **_PHOTO, **more)
        out += _commons_records(d, True)
        more = d.get("continue") or {}
        if len(out) >= 6 or not more:
            break
    return out


def _smaller_albums(title: str) -> list[str]:
    d = net.wikimedia("Wikimedia Commons", f"{BASE['commons']}/w/api.php", generator="categorymembers", gcmtitle=title, gcmtype="subcat", gcmlimit=100, prop="categoryinfo")
    asked = _said(title)
    found = [(p["title"], (p.get("categoryinfo") or {}).get("files", 0)) for p in (d.get("query") or {}).get("pages") or []]
    fit = [(t, n) for t, n in found if n >= 5 and not _said(t) & (_SIDE | _HEAVY | _EVENTS) - asked]
    return [t for t, _ in sorted(fit, key=lambda x: (not asked & _said(x[0]) - {"category"}, -min(x[1], 200)))][:2]


def _from_articles(query: str) -> list[dict]:
    """The photos of the Wikipedia article about it: people have already chosen those by hand."""
    names = articles(query, "en")
    if _is_name(query):  # “Padma River” may help with “Padma Bridge”, “Jamuna Bridge” may not
        first = _words(query)[0].casefold()
        names = [n for n in names if first in n.casefold()]
    if not names:
        return []
    d = net.wikimedia("Wikipedia", f"{BASE['wikipedia'].replace('{language}', 'en')}/w/api.php", generator="images", titles="|".join(names[:2]), gimlimit=50, redirects=1, **_PHOTO)
    return _commons_records(d, True)


def _from_albums(query: str) -> list[dict]:
    if not _words(query):
        return []
    title, out = albums.of(query), []
    if title:
        out = _photos_in(title)
        for smaller in _smaller_albums(title) if len(out) < 6 else []:
            out += _photos_in(smaller)
    if len(out) < 6:
        out += _from_articles(query)
    return list({r["id"]: r for r in out}.values())


def commons(query: str, tall: bool) -> list[dict]:
    def fetch():
        if time.monotonic() >= _search_rests[0]:
            d = net.wikimedia("Wikimedia Commons", f"{BASE['commons']}/w/api.php", generator="search", gsrsearch=f"{query} filetype:bitmap haslicense:attribution|unrestricted",
                      gsrnamespace=6, gsrlimit=30, **_PHOTO)
            if "error" not in d:
                return _commons_records(d, False)
            _search_rests[0] = time.monotonic() + 600  # “too busy”: its albums still answer
        return _from_albums(query)
    return _cached("commons-2", query, tall, fetch)


def _roots(text: str, language: str) -> set[str]:
    return {w.casefold()[:5] for w in (x.strip(".,:;!?।“”\"'()¿¡؟、。") for x in split_words(text, language)) if len(w) > (2 if get_language(language).spaces else 1)}


def articles(phrase: str, language: str) -> list[str]:
    """English names for a phrase in any language: the Wikipedia articles that share a word with it. No key needed."""
    def fetch():
        d = net.wikimedia("Wikipedia", f"{BASE['wikipedia'].replace('{language}', EDITION.get(language, language))}/w/api.php", generator="search", gsrsearch=phrase[:250], gsrlimit=4,
                  prop="langlinks", lllang="en", lllimit=20)
        out, asked = [], _roots(phrase, language)

        def fit(p: dict) -> float:
            title = _roots(p["title"], language)
            return 2 * len(asked & title) / (len(asked) + len(title) or 1)
        pages = sorted((d.get("query") or {}).get("pages") or [], key=lambda p: p.get("index", 0))
        for p in sorted((p for p in pages if fit(p) > 0), key=fit, reverse=True):  # its search also returns loosely related pages
            name = p["title"] if language == "en" else next((x.get("title") for x in p.get("langlinks") or []), None)
            if name:
                out.append(re.sub(r"\s*\(.*?\)$", "", name))
        out = [n for n in out if not _said(n) & _HEAVY - (_said(phrase) if language == "en" else set())]
        return list(dict.fromkeys(out))[:3]
    try:
        return _cached(f"articles-{language}", phrase, False, fetch)
    except Problem as e:
        log.info("no article names for picture words: %s", e)
        return []


def openverse(query: str, tall: bool) -> list[dict]:
    def fetch():
        params = {"q": query, "license": "cc0,pdm,by", "page_size": 20, "mature": "false"}
        if tall:
            params["aspect_ratio"] = "tall,square"
        r = get("Openverse", f"{BASE['openverse']}/v1/images/", params=params)
        lim, left = r.headers.get("x-ratelimit-limit-anon_search", ""), r.headers.get("x-ratelimit-available-anon_search", "")
        if left.isdigit() and lim.partition("/")[0].isdigit():
            config.note_limit("openverse", int(lim.partition("/")[0]), int(left))
        names, out = {"by": "CC BY", "cc0": "CC0", "pdm": "Public domain"}, []
        for x in r.json().get("results") or []:
            if x.get("license") not in names or not x.get("url"):
                continue
            lic = names[x["license"]] + (f" {x.get('license_version')}" if x["license"] == "by" else "")
            out.append({"id": f"openverse:{x['id']}", "source": f"{str(x.get('source') or 'web').title()} via Openverse",
                        "title": _plain(x.get("title")) or "Untitled", "author": _plain(x.get("creator")) or "Unknown author",
                        "licence": lic, "licence_url": x.get("license_url") or "", "page": x.get("foreign_landing_url") or "",
                        "url": x["url"], "width": x.get("width") or 0, "height": x.get("height") or 0})
        return out
    return _cached("openverse", query, tall, fetch)


def pixabay(query: str, tall: bool) -> list[dict]:
    def fetch():
        d = get("Pixabay", f"{BASE['pixabay']}/api/", params={
            "key": config.keys("pixabay").get("key"), "q": query[:100], "image_type": "photo", "safesearch": "true",
            "orientation": "vertical" if tall else "horizontal", "per_page": 50}).json()
        return [{"id": f"pixabay:{x['id']}", "source": "Pixabay", "title": _plain(x.get("tags")) or "Photo", "author": _plain(x.get("user")) or "Unknown author",
                 "licence": "Pixabay Content License", "licence_url": "https://pixabay.com/service/license-summary/", "page": x.get("pageURL") or "",
                 "url": x["largeImageURL"], "width": x.get("imageWidth") or 0, "height": x.get("imageHeight") or 0}
                for x in d.get("hits") or [] if x.get("largeImageURL")]
    return _cached("pixabay", query, tall, fetch, hours=20) if config.keys("pixabay") else []


def pexels(query: str, tall: bool) -> list[dict]:
    def fetch():
        d = get("Pexels", f"{BASE['pexels']}/v1/search", headers={"Authorization": config.keys("pexels").get("key")},
                params={"query": query, "orientation": "portrait" if tall else "landscape", "per_page": 40}).json()
        return [{"id": f"pexels:{x['id']}", "source": "Pexels", "title": _plain(x.get("alt")) or "Photo", "author": _plain(x.get("photographer")) or "Unknown author",
                 "licence": "Pexels License", "licence_url": "https://www.pexels.com/license/", "page": x.get("url") or "",
                 "url": x["src"]["large2x"], "width": x.get("width") or 0, "height": x.get("height") or 0}
                for x in d.get("photos") or [] if (x.get("src") or {}).get("large2x")]
    return _cached("pexels", query, tall, fetch) if config.keys("pexels") else []


_NOT_A_PHOTO = {"logo", "map", "diagram", "chart", "flag", "stamp", "poster", "icon", "drawing", "scan", "page", "text", "screenshot", "coat", "sign", "label", "advertisement", "plan", "graph", "plot", "infographic", "schematic", "table", "figure", "fig",
                "signature", "seal", "emblem", "cover", "comparison", "statistics", "levels", "simulation", "render", "svg", "ph", "manuscript", "fol", "folio", "codex", "engraving", "lithograph"}
_HEAVY = {"scandal", "corruption", "controversy", "massacre", "disaster", "attack", "war", "murder", "killing", "death", "crash", "riot", "genocide", "bombing", "assassination", "suicide", "terrorism", "rape",
          "accident", "crime", "criticism", "conspiracy", "sinking", "collapse", "execution"}
_EVENTS = {"minister", "president", "parliament", "ceremony", "conference", "meeting", "award", "summit", "army", "military", "election", "protest", "politician", "governor", "delegation", "inauguration",
           "navy", "naval", "squadron", "soldier", "soldiers", "troops", "marines", "airmen", "warship", "missile"}
# “Beta Tea House” is a shop front, not tea.
_PLACES = {"house", "building", "shop", "store", "office", "hotel", "restaurant", "museum", "company", "headquarters", "factory", "street", "road", "station", "school", "church", "entrance", "facade", "mall", "bar", "pub"}


def _stems(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[^\W\d_]{3,}", text.lower())}


def _said(title: str) -> set[str]:
    return {f for w in re.findall(r"[a-z]+", title.lower()) for f in (w, w.rstrip("s"))}


def ranked(query: str, found: list[dict], tall: bool | None = None) -> list[dict]:
    """The search service's own order, improved: titles that are about exactly this come first, logos and maps last."""
    asked = _stems(query)

    def score(i: int, r: dict) -> float:
        title = _stems(r["title"])
        both = len(asked & title)
        fit = 2 * both / (len(asked) + len(title)) if both else 0.0
        said = _said(r["title"]) - _said(query)
        odd = said & _NOT_A_PHOTO or r["url"].lower().endswith(".png")
        suits = tall is not None and r["width"] and (r["height"] > r["width"]) == tall
        return (0 if r.get("album") else i / 30 * 0.7) - fit - (0.2 if suits else 0) - (0.35 if r.get("praised") else 0) + (1.5 if odd else 0) + (0.8 if said & _EVENTS else 0) + (0.6 if said & _PLACES else 0) + (0.5 if min(r["width"] or 999, r["height"] or 999) < 900 else 0)
    order = sorted(range(len(found)), key=lambda i: score(i, found[i]))
    return [found[i] for i in order]


_FILLER = {"the", "and", "with", "from", "for", "near", "photo", "photos", "photograph", "picture", "image", "img", "dsc", "dscn", "dscf", "file", "close", "view", "untitled", "copy", "free", "stock"}


def alike(title: str) -> str:
    """“Coffee house 4” and “Coffee house 5” are nearly the same picture. Titles that say nothing are not compared."""
    return " ".join([w for w in re.findall(r"[^\W\d_]{3,}", title.lower()) if w not in _FILLER][:3])


# The first group is searched together. Openverse allows few searches a day, so it is asked only when the others run out.
SOURCES = [[("Pixabay", pixabay), ("Wikimedia Commons", commons), ("Pexels", pexels)], [("Openverse", openverse)]]


# ---------------------------------------------------------------- downloading

def host(rec: dict) -> str:
    return (rec["url"].split("/") + ["", "", ""])[2]


def download(rec: dict) -> Path:
    """Fetch one picture and turn it into a clean JPEG. Kept, so the same picture is never fetched twice."""
    out = DATA / "cache" / "pictures" / f"{digest(rec['url'])}.jpg"
    if out.exists():
        return out
    if not re.match(r"https?://", rec["url"]):
        raise Problem("Not a web address.")
    who = {"headers": net.identity()} if host(rec).endswith(".wikimedia.org") else {}
    r = get(f"The picture site ({host(rec)})", rec["url"], attempts=2, trip=False, stream=True, timeout=(8, 40), **who)
    with r:
        if not r.headers.get("content-type", "").startswith("image/"):
            raise Problem("That address is not a picture.")
        data = bytearray()
        started = time.monotonic()
        for part in net.parts(r, 1 << 16):
            data += part
            if len(data) > MAX_BYTES or time.monotonic() - started > 90:
                raise Problem("The picture is too large or too slow.")
    out.parent.mkdir(parents=True, exist_ok=True)
    raw = out.with_name(f"{out.stem}.{threading.get_ident()}.raw")
    tmp = out.with_name(f"{out.stem}.{threading.get_ident()}.jpg.tmp")
    try:
        raw.write_bytes(data)
        run_ffmpeg(["-i", raw, "-frames:v", "1", "-vf",
                    "scale='min(iw,3840)':'min(ih,3840)':force_original_aspect_ratio=decrease:flags=lanczos,format=yuvj420p",
                    "-c:v", "mjpeg", "-q:v", "2", "-f", "image2", "-update", "1", tmp], timeout=60)
        v = probe(tmp)["video"]
        if not v or min(v["width"], v["height"]) < 400:
            raise Problem("The picture is too small.")
        replace_retry(tmp, out)
    finally:
        raw.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    return out


APART = 30  # shots between two showings of the same photo


def judged(path: Path) -> str:
    """“dark” when it is nearly black everywhere and would look like a hole in the film, “graphic” for charts and logos, otherwise nothing."""
    try:
        raw = run_ffmpeg(["-i", path, "-frames:v", "1", "-vf", "scale=160:160:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], timeout=30, quiet=True).stdout
        a = np.frombuffer(raw, np.uint8).reshape(160, 160, 3).astype(np.int16)
    except (Problem, ValueError):
        return ""
    return "dark" if (a.mean(2) < 22).mean() >= 0.96 else "graphic" if flat(a) else ""


def flat(a: np.ndarray) -> bool:
    """Charts, logos and cut-outs have large, perfectly even bright areas. Photos do not, not even dark ones or a clear sky."""
    even = (np.abs(np.diff(a, axis=0)).max(2)[:, :-1] <= 1) & (np.abs(np.diff(a, axis=1)).max(2)[:-1] <= 1)
    if (even & (a.mean(2)[:-1, :-1] > 60)).mean() >= 0.55:
        return True
    shade = (a // 6) @ np.array([1, 64, 4096])
    kinds, counts = np.unique(shade, return_counts=True)
    main = a[shade == kinds[counts.argmax()]].mean(0)
    return bool(main.mean() >= 225 and (np.abs(a - main).max(2) <= 6).mean() >= 0.45)


# ---------------------------------------------------------------- a drawn background, when no picture fits

PALETTES = [((24, 6, 10), (118, 14, 34), (255, 120, 128)), ((9, 46, 38), (16, 94, 74), (232, 178, 62)), ((20, 32, 58), (38, 78, 122), (240, 150, 96)),
            ((58, 24, 30), (134, 50, 48), (244, 196, 120)), ((30, 38, 34), (84, 98, 74), (222, 208, 160))]


def draw(seed: int, w: int, h: int) -> bytes:
    """A calm woven pattern in the style of jamdani cloth, as a PPM picture."""
    a, b, thread = (np.array(c, dtype=np.float32) for c in PALETTES[seed % len(PALETTES)])
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    t = np.clip((x / w * 0.35 + y / h * 0.65), 0, 1)[..., None]
    img = a * (1 - t) + b * t
    cell = min(w, h) / (6 + seed % 3)
    u, v = (x / cell) % 1 - 0.5, (y / cell + 0.5 * (np.floor(x / cell) % 2)) % 1 - 0.5
    d = np.abs(u) + np.abs(v)
    steps = np.floor(d * 14) / 14  # stepped edges, like threads on a loom
    lines = ((np.abs(steps - 0.357) < 0.02) | (np.abs(steps - 0.214) < 0.02) | (steps < 0.06)).astype(np.float32)
    weave = 0.5 + 0.5 * (((x // 3) + (y // 3)) % 2)
    vignette = 1 - 0.45 * np.clip(np.hypot((x / w - 0.5), (y / h - 0.5)) * 1.4, 0, 1)
    img = img * (1 - 0.24 * (lines * weave)[..., None]) + thread * (0.24 * (lines * weave)[..., None])
    img *= vignette[..., None]
    return b"P6\n%d %d\n255\n" % (w, h) + np.clip(img, 0, 255).astype(np.uint8).tobytes()


def drawn(seed: int, fmt: str) -> tuple[Path, dict]:
    w, h = (1440, 2560) if fmt == "short" else (2560, 1440)
    out = DATA / "cache" / "pictures" / f"drawn-4-{fmt}-{seed}.jpg"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".jpg.tmp")
        run_ffmpeg(["-f", "ppm_pipe", "-i", "pipe:0", "-c:v", "mjpeg", "-q:v", "2", "-pix_fmt", "yuvj420p",
                    "-frames:v", "1", "-f", "image2", "-update", "1", tmp], stdin=draw(seed, w, h), timeout=60)
        replace_retry(tmp, out)
    return out, {"id": f"drawn:{fmt}:{seed}", "source": "TubeKarigar", "title": "Drawn background", "author": "TubeKarigar",
                 "licence": "Own work", "licence_url": "", "page": "", "url": "", "width": w, "height": h}


# ---------------------------------------------------------------- the pictures step

def _searches(scenes: list[dict]) -> list[str]:
    """What will be searched, in the order it is needed."""
    return list(dict.fromkeys(q for i in range(3) for s in scenes for q in (s.get("search") or s.get("spare") or [])[i:i + 1]))


def warm_up(scenes: list[dict], fmt: str, check) -> None:
    """Do the first search of every scene while the voice is still being recorded. The real step finds the answers ready."""
    net.patience.check = check
    albums.expect(_searches(scenes))
    for query in dict.fromkeys((s.get("search") or s.get("spare") or [""])[0] for s in scenes):
        for name, source in SOURCES[0] if query else []:
            check()
            try:
                source(query, fmt == "short")
            except Problem as e:
                log.info("early search: %s", e)


def prepare(pics: Path, shot: dict, path: Path, rec: dict, h: str) -> dict:
    """Copy one picture or clip into the folder of the video, with a small and a medium still of it."""
    name, small, medium = f"{h}.jpg", f"{h}_s.jpg", f"{h}_m.jpg"  # small for the strip, medium for the phone on the page
    more, shape = {}, None
    if rec.get("clip"):  # the moving file, and one still from it for everything that does not move
        if not (pics / f"{h}.mp4").exists():
            write_atomic(pics / f"{h}.mp4", path.read_bytes())
        if not (pics / name).exists():
            middle = rec["from"] + (shot["end"] - shot["start"]) / 60 / rec["slow"]
            run_ffmpeg(["-ss", f"{middle:.2f}", "-i", pics / f"{h}.mp4", "-frames:v", "1", "-q:v", "2", "-pix_fmt", "yuvj420p", "-update", "1", pics / name], timeout=60)
        more, shape = {"clip": f"pictures/{h}.mp4", "from": rec["from"], "slow": rec["slow"]}, probe(pics / f"{h}.mp4")["video"]
    elif not (pics / name).exists():
        write_atomic(pics / name, path.read_bytes())
    if not ((pics / small).exists() and (pics / medium).exists()):
        run_ffmpeg(["-i", pics / name, "-filter_complex",
                    "[0:v]split[a][b];[a]scale=-2:240[s];[b]scale=-2:'min(960,trunc(ih/2)*2)'[m]",
                    "-map", "[s]", "-q:v", "4", "-frames:v", "1", "-update", "1", pics / small,
                    "-map", "[m]", "-q:v", "4", "-frames:v", "1", "-update", "1", pics / medium], timeout=60)
    v = shape or probe(pics / name)["video"]
    return {**shot, **more, "file": f"pictures/{name}", "small": f"pictures/{small}", "medium": f"pictures/{medium}", "hash": h,
            "size": [v["width"], v["height"]], "picture": {k: rec[k] for k in (
                "id", "source", "title", "author", "licence", "licence_url", "page")}}


def choose(folder: Path, scenes: list[dict], shots: list[dict], fmt: str, check, tick, sources: list[dict] | None = None,
           ready: dict[int, tuple[Path, dict, str]] | None = None, note: str = "") -> list[dict]:
    """One different picture for every shot. Falls back to a drawn background, so this step cannot get stuck.
    ready: moving clips and AI pictures that were already found for some of the shots."""
    ready = ready or {}
    pics = folder / "pictures"
    pics.mkdir(exist_ok=True)
    tall = fmt == "short"
    net.patience.check = check
    albums.expect(_searches(scenes))
    used: set[str] = set()
    seen: set[str] = set()
    trouble: dict[str, str] = {"AI pictures": note} if note else {}
    looks: set[str] = set()
    chosen, n_drawn = [], 0
    pool: dict[tuple[str, str], list[dict]] = {}

    def results(query: str, name: str, source) -> list[dict]:
        key = (query, name)
        if key not in pool:
            check()
            try:
                good = [r for r in source(query, tall) if min(r["width"] or 999, r["height"] or 999) >= 500 and allowed(r["licence"])]
                pool[key] = ranked(query, good, tall) if name in ("Wikimedia Commons", "Openverse") else good
            except Problem as e:
                trouble[name] = str(e)
                pool[key] = []
        return pool[key]

    def in_order(scene: int):
        for field in ("search", "spare"):  # “spare” searches are only a last resort
            for group in SOURCES:
                for query in scenes[scene].get(field) or []:  # the best of every source, then the second best, and so on
                    found = [results(query, name, source) for name, source in group]
                    yield from (r for row in zip_longest(*found) for r in row if r)

    def candidates(scene: int):
        """Pictures that look like one already in the video wait until everything else is used."""
        later = []
        for r in in_order(scene):
            if (look := alike(r["title"])) and look in looks and len(later) < 60:
                later.append(r)
            else:
                yield r
        yield from later

    # First fetch the likely picture of every shot next to each other. The careful choice below then finds them ready.
    likely: dict[str, dict] = {}
    for n, shot in enumerate(shots):
        rec = next((r for r in candidates(shot["scene"]) if r["id"] not in likely), None) if n not in ready else None
        if rec:
            likely[rec["id"]] = rec
            looks.add(alike(rec["title"]))
    looks.clear()
    broken: dict[str, Problem] = {}
    judgement: dict[str, str] = {}
    reserve: list[tuple[Path, dict, str]] = []  # charts, logos, political events: better than a drawn background, but only just
    asked = _said(" ".join(_searches(scenes)))

    def looks_like(rec: dict, path: Path) -> str:
        if rec["id"] not in judgement:
            judgement[rec["id"]] = judged(path)
        return "" if judgement[rec["id"]] == "graphic" and rec["source"] in ("Pixabay", "Pexels") else judgement[rec["id"]]

    def fetch(rec: dict) -> None:
        try:
            looks_like(rec, download(rec))
        except Problem as e:
            broken[rec["id"]] = e
    tick(len(ready), len(shots), "")
    side_by_side([partial(fetch, r) for r in likely.values()], 3, check, lambda k: tick(min(len(ready) + k, len(shots)), len(shots), ""), patient=False)
    refusals: dict[str, int] = {}
    for rec in [likely[i] for i in broken]:  # a site that was asked too quickly gets a rest, then one calm request at a time
        check()
        if refusals.get(host(rec), 0) < 3:
            net.sleep(2)
            try:
                download(rec)
                broken.pop(rec["id"])
                refusals.pop(host(rec), None)
            except Problem:
                refusals[host(rec)] = refusals.get(host(rec), 0) + 1

    for n, shot in enumerate(shots):
        check()
        if n in ready:
            chosen.append((shot, *ready[n]))
            continue
        found = None
        failures = passed_over = 0
        refused: list[dict] = []
        for rec in candidates(shot["scene"]):
            if rec["id"] in used or refusals.get(host(rec), 0) >= 6:  # a site that keeps failing is left alone for this video
                continue
            used.add(rec["id"])
            try:
                if rec["id"] in broken:
                    raise broken[rec["id"]]
                path = download(rec)
                refusals.pop(host(rec), None)
            except Problem as e:
                log.info("picture %s skipped: %s", rec["id"], e)
                refusals[host(rec)] = refusals.get(host(rec), 0) + 1
                trouble[host(rec)] = str(e)
                refused.append(rec)
                failures += 1
                if failures >= 8:
                    break
                continue
            h = file_digest(path)
            if h in seen or looks_like(rec, path) == "dark":  # the same photo listed twice under different names, or one that is almost black
                continue
            seen.add(h)
            if passed_over < 4 and (looks_like(rec, path) == "graphic" or _said(rec["title"]) & _EVENTS - asked):
                passed_over += 1
                reserve.append((path, rec, h))
                continue
            looks.add(alike(rec["title"]))
            found = (path, rec, h)
            break
        for rec in refused[:3] if not found else []:  # a busy site often answers a moment later
            check()
            net.sleep(2)
            try:
                path = download(rec)
            except Problem:
                continue
            if (h := file_digest(path)) not in seen and looks_like(rec, path) != "dark":
                seen.add(h)
                refusals.pop(host(rec), None)
                found = (path, rec, h)
                break
        if not found and reserve:
            found = reserve.pop(0)
        if not found and len(chosen) > APART:  # a long video: a photo from long ago is better than a drawn background
            again = {}
            for i, (_, _, r, h) in enumerate(chosen):
                again[h] = (i, r)
            old = [(i, h) for h, (i, r) in again.items() if len(chosen) - i > APART and r["licence"] != "Own work" and not r.get("clip")]
            if old:
                found = chosen[min(old)[0]][1:]
        if not found:
            path, rec = drawn(n_drawn, fmt)
            n_drawn += 1
            found = (path, rec, file_digest(path))
        chosen.append((shot, *found))

    result = side_by_side([partial(prepare, pics, *c) for c in chosen], 4, check)
    count = {"clips": sum("clip" in s for s in result), "ai": sum(s["picture"]["licence"] == MADE_WITH_AI for s in result)}
    write_json(folder / "pictures.json", {"shots": result, "drawn": n_drawn, "trouble": trouble, **count})
    write_atomic(folder / "credits.txt", credits(result, sources))
    return result


def credits(shots: list[dict], sources: list[dict] | None = None) -> str:
    """The credit lines that go into the video description."""
    out, seen, painters = [], set(), set()
    for s in shots:
        p = s["picture"]
        if p["licence"] == MADE_WITH_AI:
            painters.add(f"{p['author'].removeprefix('AI (').removesuffix(')')}, {p['page']}")
            continue
        if p["licence"] == CARTOON:
            painters.add(CARTOON)
            continue
        if (what := p["page"] or p["id"]) in seen or p["licence"] in ("Own work", YOURS):
            continue
        seen.add(what)
        out.append(f"“{p['title']}” by {p['author']} ({p['licence']}) {p['page']}".strip())
    text = ("Pictures:\n" + "\n".join(out) + "\n") if out else "" if painters or any(s["picture"]["licence"] == YOURS for s in shots) else "All backgrounds were drawn by TubeKarigar.\n"
    if CARTOON in painters:
        painters.remove(CARTOON)
        text += f"Cartoon drawings: Microsoft Fluent Emoji (MIT licence), {FLUENT}\n"
    if painters:
        text += ("\n" if text else "") + "Some pictures were made with AI: " + "; ".join(sorted(painters)) + "\n"
    if sources:
        text += "\nRead more:\n" + "\n".join(f"{s['title']}: {s['page']}" for s in sources) + "\n"
    if config.settings()["made_with"]:
        text += "\nMade with TubeKarigar\n"
    return text
