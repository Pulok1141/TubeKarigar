"""AI-made pictures, for ideas that no camera has seen. Only free services, and every picture is marked as made with AI."""
from __future__ import annotations

import base64
import re
import threading
import time
from functools import partial
from pathlib import Path

from . import config, net, writer
from .pictures import MADE_WITH_AI
from .services import BASE, _json, call
from .text import split_sentences
from .util import DATA, Problem, digest, file_digest, log, probe, replace_retry, run_ffmpeg, side_by_side

LOOKS = {  # what the page offers, and what the painter is told
    "photo": ("Like a real photo", "realistic photograph, natural light, fine detail"),
    "film": ("Like a film", "cinematic film still, dramatic light, shallow depth of field"),
    "paint": ("Watercolour", "soft watercolour painting on textured paper, gentle colours"),
    "oil": ("Oil painting", "classical oil painting, visible brush strokes, rich colours"),
    "cartoon": ("Cartoon", "friendly cartoon illustration, clean lines, bright flat colours"),
    "3d": ("3D animation", "3D animated film look, soft light, rounded friendly shapes"),
    "comic": ("Comic book", "comic book panel, bold ink lines, strong shadows, no speech bubbles"),
    "pencil": ("Pencil drawing", "detailed pencil drawing on white paper, fine shading"),
}
KEYLESS = 8     # pictures for one video without a key: that service makes one every 45 seconds
WITH_KEY = 120  # and with a Cloudflare key, whose free plan gives about 170 a day
WAIT = 46


class Spent(Problem):
    """The free amount is used up, so asking again now is pointless."""


def ready() -> bool:
    return bool(config.keys("cloudflare"))


# ---------------------------------------------------------------- the free services: text -> picture

FLUX = "@cf/black-forest-labs/flux-1-schnell"


def _cloudflare(prompt: str, seed: int, tall: bool, check) -> bytes:
    k = config.keys("cloudflare")
    try:
        r = call("POST", f"{BASE['cloudflare']}/client/v4/accounts/{k['account_id']}/ai/run/{FLUX}", headers={"Authorization": f"Bearer {k['token']}"},
                 json={"prompt": prompt[:2000], "steps": 4, "seed": seed}, timeout=(10, 90))
    except OSError:
        raise Problem("Cloudflare did not answer.") from None
    d = _json(r)
    if r.status_code in (401, 403):
        raise Spent("Cloudflare no longer accepts the key.")
    if r.status_code == 429 or "neurons" in str(d.get("errors")):
        raise Spent("Cloudflare's free pictures for today are used up. They come back at midnight, UTC.")
    try:
        return base64.b64decode(d["result"]["image"], validate=True)
    except (KeyError, TypeError, ValueError):
        raise Problem(f"Cloudflare made no picture (answer {r.status_code}).") from None


_next_turn = [0.0]


def _pollinations(prompt: str, seed: int, tall: bool, check) -> bytes:
    """No key. One picture every 45 seconds for each internet connection, with the small mark of the service in a corner."""
    width, height = (768, 768) if tall else (864, 672)  # shapes that are shown whole, so the mark is never cut off
    for _ in range(3):
        while (left := _next_turn[0] - time.monotonic()) > 0:
            check()
            net.sleep(min(0.25, left))
        try:
            r = call("GET", f"{BASE['pollinations']}/prompt/{re.sub(r'[^A-Za-z0-9,.-]+', '%20', prompt[:600])}",
                     params={"width": width, "height": height, "seed": seed, "safe": "true"}, timeout=(10, 90))
        except OSError:
            raise Problem("The picture service did not answer.") from None
        _next_turn[0] = time.monotonic() + WAIT
        if r.ok and r.headers.get("content-type", "").startswith("image/"):
            return r.content
        if r.status_code not in (402, 429):
            break
        later = re.search(r"[Rr]etry after (\d+)", r.text)
        _next_turn[0] = time.monotonic() + min(90, int(later[1]) + 1 if later else WAIT)
    raise Problem(f"The picture service made no picture (answer {r.status_code}).")


PAINTERS = {
    "cloudflare": (_cloudflare, {"source": "Cloudflare Workers AI", "author": "AI (FLUX.1 schnell)", "page": "https://developers.cloudflare.com/workers-ai/models/flux-1-schnell/",
                                 "licence_url": "https://www.apache.org/licenses/LICENSE-2.0"}),
    "pollinations": (_pollinations, {"source": "Pollinations", "author": "AI (Pollinations)", "page": "https://pollinations.ai", "licence_url": "https://pollinations.ai/terms"}),
}


# ---------------------------------------------------------------- one picture for each shot

def paint(who: str, prompt: str, seed: int, tall: bool, check) -> tuple[Path, dict]:
    work, facts = PAINTERS[who]
    out = DATA / "cache" / "pictures" / f"ai-{digest(who, prompt, seed, tall)}.jpg"
    if not out.exists():
        data = work(prompt, seed, tall, check)
        out.parent.mkdir(parents=True, exist_ok=True)
        raw, tmp = (out.with_name(f"{out.stem}.{threading.get_ident()}.{end}") for end in ("raw", "jpg.tmp"))
        try:
            raw.write_bytes(data)
            run_ffmpeg(["-i", raw, "-frames:v", "1", "-vf", "format=yuvj420p", "-c:v", "mjpeg", "-q:v", "2", "-f", "image2", "-update", "1", tmp], timeout=60)
            v = probe(tmp)["video"]
            if not v or min(v["width"], v["height"]) < 400:
                raise Problem("The AI picture is too small.")
            replace_retry(tmp, out)
        finally:
            raw.unlink(missing_ok=True)
            tmp.unlink(missing_ok=True)
    return out, {"id": f"ai:{out.stem[3:]}", "title": prompt.rpartition(". ")[0][:140], "licence": MADE_WITH_AI, **facts}


def ideas(scenes: list[dict], title: str, look: str, wishes: str, check) -> list[list[str]]:
    """What to paint for each scene, in English: described by a writer when there is a key, otherwise from the picture words."""
    if writer.ready():
        try:
            return writer.scenes_to_paint(scenes, title, LOOKS[look][0], wishes, check)
        except Problem as e:
            log.info("no picture ideas from a writer: %s", e)
    return [_simply(s, title if _latin(title) else "", title) for s in scenes]


def _latin(text: str) -> bool:
    """Words the painters understand: they learned from English."""
    return sum(c.isascii() for c in text) >= 0.95 * len(text)


def _simply(scene: dict, about: str, title: str) -> list[str]:
    """Without a writer: the picture words of the scene, or else what is said in it."""
    if scene.get("search"):
        return [q if not about or about.lower() in q.lower() else f"{q}, {about}" for q in scene["search"]]
    if _latin(scene["say"]):
        return [f"{about}: {x}" if about and x.rstrip(".!?") != about.rstrip(".!?") else x for x in split_sentences(scene["say"])]
    return scene.get("spare") or [title]


def spread(many: int, most: int) -> list[int]:
    """Which shots get a picture when there are not enough for all: evenly over the video, the first one always."""
    return list(range(many)) if many <= most else [i * many // most for i in range(most)]


def find(scenes: list[dict], shots: list[dict], title: str, look: str, wishes: str, fmt: str, check, tick, taken=()) -> tuple[dict[int, tuple[Path, dict, str]], str]:
    """AI pictures for the shots, and one sentence when some could not be made. The other shots get a photo. taken: shots that already have a picture."""
    net.patience.check = check
    keyed, tall = ready(), fmt == "short"
    free = [n for n in range(len(shots)) if n not in taken]
    wanted = [free[i] for i in spread(len(free), WITH_KEY if keyed else KEYLESS)]
    if not wanted:
        return {}, ""
    tick(0, len(wanted), "ideas")
    told = ideas(scenes, title, look, wishes, check)
    style, count, plan, same = LOOKS[look][1], {}, [], {}
    for n in wanted:
        scene = shots[n]["scene"]
        k = count[scene] = count.get(scene, -1) + 1
        said = told[scene] or [title]
        prompt = f"{said[k % len(said)].rstrip('. ')}. {style}"
        same[prompt] = same.get(prompt, 0) + 1  # the same words with another seed make another picture
        plan.append((n, prompt, same[prompt]))
    out, trouble = {}, []
    stop = threading.Event()

    def attempt(who: str, n: int, prompt: str, seed: int) -> None:
        if stop.is_set() or n in out:
            return
        try:
            path, rec = paint(who, prompt, seed, tall, check)
            out[n] = (path, rec, file_digest(path))
        except Spent as e:
            stop.set()
            trouble.append(str(e))
        except Problem as e:
            trouble.append(str(e))
            if len(trouble) >= 5:  # it is not going to work today
                stop.set()
    tick(0, len(plan), "ai")
    if keyed:
        side_by_side([partial(attempt, "cloudflare", *p) for p in plan], 3, check, lambda k: tick(min(k, len(plan)), len(plan), "ai"), patient=False)
    if not out:  # no key, or nothing left of today's free amount
        stop.clear()
        keyless = [plan[i] for i in spread(len(plan), KEYLESS)]
        before = len(trouble)
        for i, p in enumerate(keyless):
            check()
            tick(i, len(keyless), "ai")
            attempt("pollinations", *p)
            if stop.is_set() or len(trouble) - before >= 3:
                break
    return out, trouble[-1] if trouble and len(out) < len(plan) else ""
