"""Cartoon films: the app builds every scene itself and moves it. No key, no limit, every language.
Each drawing appears when its word is spoken. The website does exactly the same in site/make/cartoon.js; a test compares both."""
from __future__ import annotations

import json
import math
import threading
import unicodedata
from functools import lru_cache
from pathlib import Path

from . import pictures
from .captions import FPS, SHAPE
from .util import digest, side_by_side, write_atomic, write_json

ART = Path(__file__).with_name("static") / "art"
VERSION = "cartoon-1"

# ---------------------------------------------------------------- places

# sky: from top to bottom. strips: name, how high its top stands above the ground (parts of the short side), pixels a frame.
# front: strips before the actors. ground: how far down the actors stand, as part of the height, for a Short and a normal video.
PLACES = {
    "meadow": {"sky": ["#3f9fff", "#9ad6ff", "#eef9ff"], "strips": [["hills-far", 0.30, 0.25], ["hills-near", 0.27, 0.5], ["grass", 0.03, 1]], "sun": True, "clouds": True},
    "farm": {"sky": ["#58aef5", "#b9e2ff", "#fff6dc"], "strips": [["hills-far", 0.30, 0.25], ["hills-near", 0.27, 0.5], ["crops", 0.05, 1]], "sun": True, "clouds": True},
    "sea": {"sky": ["#2f8fe8", "#8fd0ff", "#e8f7ff"], "strips": [["sea-far", 0.20, 0.25], ["sea-mid", 0.10, -0.5]], "front": [["sea-near", 0.045, 1]], "sun": True, "clouds": True},
    "river": {"sky": ["#4f9fe6", "#b5dcf8", "#f3fbff"], "strips": [["peaks", 0.44, 0.25], ["pines", 0.24, 0.5], ["hills-near", 0.10, 0.75]], "front": [["sea-near", 0.045, 1.5]], "sun": True, "clouds": True},
    "sea-dusk": {"sky": ["#2b1a55", "#d9486b", "#ffb95e"], "strips": [["dusk-sea-far", 0.20, 0.25], ["dusk-sea-mid", 0.10, -0.5]], "front": [["dusk-sea-near", 0.045, 1]], "low sun": True},
    "sea-night": {"sky": ["#070b26", "#141d4d", "#3a4890"], "strips": [["night-sea-far", 0.20, 0.25], ["night-sea-mid", 0.10, -0.5]], "front": [["night-sea-near", 0.045, 1]], "stars": True, "moon": True},
    "deep": {"sky": ["#1488d0", "#075a9e", "#04305f"], "strips": [["bed-far", 0.24, 0.25], ["bed", 0.10, 0.5]], "bubbles": True},
    "city": {"sky": ["#5db4ff", "#bfe4ff", "#fff1da"], "strips": [["city-far", 0.46, 0.25], ["city-near", 0.36, 0.5], ["road", 0.03, 1]], "sun": True, "clouds": True},
    "city-night": {"sky": ["#0b1030", "#2a2a63", "#7a4580"], "strips": [["lights-far", 0.46, 0.25], ["lights-near", 0.36, 0.5], ["night-road", 0.03, 1]], "stars": True, "moon": True},
    "night": {"sky": ["#070b26", "#141d4d", "#3a4890"], "strips": [["night-far", 0.30, 0.25], ["night-near", 0.27, 0.5], ["night-grass", 0.03, 1]], "stars": True, "moon": True},
    "space": {"sky": ["#05030f", "#180b3c", "#3a1c70"], "strips": [["moon-far", 0.20, 0.25], ["moon", 0.03, 0.5]], "stars": True, "planet": True},
    "desert": {"sky": ["#ff9f43", "#ffd08a", "#fff2d6"], "strips": [["dunes-far", 0.26, 0.25], ["dunes-near", 0.16, 0.5], ["sand", 0.03, 1]], "sun": True},
    "snow": {"sky": ["#6fa9e0", "#c3ddf5", "#f5faff"], "strips": [["snow-peaks", 0.42, 0.25], ["snow-near", 0.24, 0.5], ["snow", 0.03, 1]], "clouds": True},
    "mountain": {"sky": ["#4f9fe6", "#b5dcf8", "#f3fbff"], "strips": [["peaks", 0.44, 0.25], ["pines", 0.24, 0.5], ["grass", 0.03, 1]], "sun": True, "clouds": True},
    "sunset": {"sky": ["#2b1a55", "#d9486b", "#ffb95e"], "strips": [["dusk-far", 0.30, 0.25], ["dusk-near", 0.27, 0.5], ["dusk-grass", 0.03, 1]], "low sun": True},
    "room": {"sky": ["#ffcf9a", "#ffe3c0", "#fff1dd"], "strips": [["wall", 0.48, 0.25], ["table", 0.03, 0.5]]},
    "tech": {"sky": ["#051522", "#0b3350", "#12688a"], "strips": [["circuit", 0.02, 0.5]], "sparks": "#6fe6ff"},
    "stage": {"sky": ["#22040c", "#6d0f22", "#a8203c"], "strips": [["boards", 0.03, 0]], "above": "curtain", "sparks": "#ffd27a"},
}
GROUND = {"short": 0.62, "long": 0.74}
INSIDE = ("room", "tech", "stage", "space", "deep", "desert")  # it does not rain here
WATER = ("sea", "river", "sea-dusk", "sea-night", "deep")
SHORE = {"meadow": "river", "farm": "river", "mountain": "river", "sunset": "sea-dusk", "night": "sea-night", "city-night": "sea-night"}  # a boat needs water
CALM = ["stage", "meadow", "tech", "sunset", "room", "city"]  # for words that belong nowhere: one scene after the other

BELONGS = {
    "sea": "⛵ 🚤 🛥️ 🚢 ⛴️ 🛳️ 🛶 🚣 ⚓ 🏄 🏊 🌊 🏝️ 🏖️ 🛟 🎣 🧜 🦭 ⛱️ 🦆 🦢",
    "deep": "🐟 🐠 🐡 🦈 🐙 🐳 🐋 🐬 🦑 🪼 🪸 🤿 🐚 🦀 🦞 🦐",
    "city": "🚗 🚕 🚙 🚌 🚎 🚋 🚊 🚇 🚆 🚄 🚅 🚂 🏙️ 🏢 🏬 🏦 🏨 🏪 🏥 🏫 🏭 🚦 🚥 🚥 🚓 🚑 🚒 🛵 🏍️ 🚲 🛴 🛺 🏛️ 👷 🏗️ 🚧 🗽 🗼 🚚 🚛 ⛽ 🛣️ 🌉 🏘️ 🛍️ 🛒 🏟️ 👮 🧑‍🚒 🗳️ 💼 🧑‍💼 📰 🏷️ 🗑️ 🛹 🏎️",
    "night": "🌙 🌃 🦉 🦇 😴 💤 ⭐ 🌟 🌕 🕯️ 🏕️ ⛺ 🔦 👻 🎃 🛏️ 🛌 🐺 🦊 🏮 🌠 🎆 🎇 🧛 🧟",
    "space": "🚀 🛰️ 🛸 👽 🧑‍🚀 🪐 🌍 🌎 🌏 🌐 ☄️ 🔭 🌌 📡 ⚛️",
    "desert": "🐪 🐫 🌵 🏜️ 🦂 🦎 🐍 🗿 🕌",
    "snow": "❄️ ☃️ ⛄ 🐧 🎿 ⛷️ 🏂 🛷 ⛸️ 🐻‍❄️ 🎅 🎄 🧊 🌨️ 🥶 🧣 🧤",
    "sunset": "🌅 🌄 🌇 🌋 🔥 🌴 🌞 🦖 🦕",
    "mountain": "⛰️ 🏔️ 🗻 🧗 🦅 🐐 🏞️ 🌲 🐻 🥾 🎒 🧭 🗺️ 🦌 🪨 🐉 🏰 🧳 💧 🌧️",
    "farm": "🌾 🚜 🧑‍🌾 🐄 🐂 🐃 🐑 🐖 🐓 🐔 🐴 🐎 🌽 🥕 🍎 🌻 🥔 🐐 🫏",
    "meadow": "🌳 🐘 🦁 🦒 🐝 🦋 🏡 🏠 🌈 🌸 🌷 🌹 🌼 🌺 🌱 🌿 🍃 🍂 🍁 🐕 🐈 🐇 🐿️ 🦓 🐅 🐆 🐒 🦘 🐦 🐛 🐌 🐞 🐢 🐸 🦔 🏃 🚶 ⚽ 🪁 🎈 🧒 👦 👧 ☀️ 🌬️ 🐾 🐶 🐱 🦙 🐨 🐼 🦏 🦛 🪵 🏌️ 🚴",
    "room": "☕ 🍵 🍳 📚 🪑 🛋️ 🚪 🪟 🧹 🍽️ 📺 🕰️ 👶 👵 👴 🧸 🍞 🍚 🍰 🎂 🍕 🍔 🥚 🥛 🧀 🍲 🍜 🥘 🧑‍🍳 🫖 🥤 🧂 🍬 🍫 🍪 🥐 🧑‍🏫 🧑‍🎓 ✍️ 🧮 ✏️ 🎓 👕 👗 👟 🧺 🧼 🛁 📻 🖼️ ✉️ 👩‍🍼 🪴 🍖 🍗 🍟 🍌 🍊 🍇 🍓 ⏰ 🧑‍⚕️ 💊 🩺 😷 🤒 🤕",
    "tech": "🤖 💻 🖥️ 📱 🔬 🧪 🧬 ⚗️ 🔋 💡 ⚙️ 🧠 🕹️ 🎮 🔌 🛜 ⌨️ 🖱️ 💾 📊 📈 📉 🧑‍💻 🧑‍🔬 🧲 🔧 🛠️ ⚡ 🦠 🧑‍🔧",
    "stage": "💰 💵 🪙 💎 🏆 🥇 🥈 🥉 🎵 🎶 🎤 🎉 🎊 🎁 👑 👸 🤴 💃 🕺 🎭 🎬 🎸 🎹 🎻 🥁 🎺 🎷 🎨 🧙 🪄 🎩 🎪 🧑‍🎤 🎯 ❤️ 📷 ❓",
}
# These drawings are whole little landscapes: they choose the place but do not walk on
SCENERY = set("🌃 🌅 🌄 🌇 🏙️ 🌆 🌌 🌠 🌉 🏞️ 🎑 🌁 🎆 🎇 🏜️ 🏖️ 🏝️ 🛣️ 🌊 🏕️ ⛱️ 🌫️".split())
RAIN, SNOW = set("🌧️ ⛈️ 🌦️ ☔ ☂️ 🌩️ 🌂".split()), set("❄️ 🌨️ ☃️ ⛄".split())

WAYS = {  # how it moves. Everything else hops
    "sail": "⛵ 🚤 🛥️ 🚢 ⛴️ 🛳️ 🛶 🚣 🦆 🦢 🛟 🏄 🏊",
    "swim": "🐟 🐠 🐡 🦈 🐙 🐳 🐋 🐬 🦑 🪼 🤿 🧜 🦭",
    "fly": "🐦 🦅 🦋 🐝 ✈️ 🛩️ 🚁 🕊️ 🦉 🦇 🦜 🐞 🦟 🪰 🪁 🚀 🛸 🐉 🛬 🛫 🧚 🐦‍⬛ 🐦‍🔥 🛰️ ☄️ 🪂 🎈 🧑‍🚀 👻 🪶",
    "drive": "🚗 🚕 🚙 🚌 🚎 🚋 🚊 🚇 🚆 🚄 🚅 🚂 🚓 🚑 🚒 🛵 🏍️ 🚲 🛴 🛺 🚚 🚛 🚜 🏎️ 🛻 🛹 🚴 🚵 🏇 🏃 🚶 🐎 🐆 🛷 ⛷️ 🏂 🎿 🐇 🐈 🐕 🐅 🧑‍🦽 🛼 🐌 🐢",
    "grow": "🌳 🌲 🌴 🌵 🌱 🌿 🌾 🌻 🌷 🌹 🌼 🌺 🪴 🌽 🏠 🏡 🏢 🏰 🏯 🕌 ⛪ 🛕 🕍 🏛️ 🗼 🗽 🏔️ ⛰️ 🌋 🗻 🏭 🏦 🏨 🏪 🏥 🏫 🏬 🏗️ 🏘️ 🏚️ 🏟️ 🎄 📈 📊 ⛺ 🏦 🎪 🎡 🎢 🛖 🍄 🪸 🪨",
    "float": "☁️ 🌧️ ⛈️ 🌦️ 🌩️ 🌨️ 🌤️ ⛅ 🌥️ ☀️ 🌞 🌙 🌕 ⭐ 🌟 ✨ 🌍 🌎 🌏 🌐 🪐 💡 ❤️ 💔 💕 💘 💯 💥 💢 💦 💨 💫 💬 💭 💤 🎵 🎶 🎼 ❓ ❗ ✅ ❌ ⚠️ ♻️ ♾️ ☮️ ☯️ 🛜 ➕ ➖ ⛔ 🚫 💲 🆕 🆘 📶 ⚛️ ⚡ 🔥 💧 ❄️ 🌈 🌸 🍃 🍂 🍁 🌀 🌪️ 🌬️ 🫧 🧬 🦠 🧠 🫀 🫁 👁️ 👀 👂 👃 👄 👅 🎯 ⏳ ⌛ ⏰ 🗝️ 🔑 🪙 💵 💸 💳 👣 🐾 🎊 🎉 🧊 🌟 🥇 🥈 🥉 🏅 🎖️ 📍 📌 🔔 🔍 🔎 ⚙️ 🪄 💀 👍 👎 👋 👏 🙌 🤝 🙏 💪 ✌️ 👌 ✊ 👊 🤞 👉",
}


def known_glyphs() -> set[str]:
    return SCENERY | RAIN | SNOW | {g for t in (*BELONGS.values(), *WAYS.values()) for g in t.split()} | {"☁️", "☀️", "🌕", "🪐"}


def code(glyph: str) -> str:
    return "-".join(f"{ord(c):x}" for c in glyph if c != "\ufe0f")


PLACE_OF = {code(g): p for p, t in BELONGS.items() for g in t.split()}
WAY_OF = {code(g): w for w, t in WAYS.items() for g in t.split()}
_SCENERY, _RAIN, _SNOW, _DARK = ({code(g) for g in s} for s in (SCENERY, RAIN, SNOW, ("🌙", "🌃", "🌕", "🌉")))

_SUN, _MOON = ({code(g) for g in s} for s in (("☀️", "🌞", "🌤️", "⛅"), ("🌙", "🌕")))

# ---------------------------------------------------------------- which drawing a word shows

THERE = 30  # frames before the start: long enough to have arrived
MANY = {"short": 2, "long": 3}  # drawings in one shot
CUTS = {"en": ["'s", "’s", "es", "s"], "bn": ["গুলোকে", "গুলোর", "গুলো", "গুলি", "দেরকে", "দের", "টিকে", "টির", "টার", "টি", "টা", "য়ের", "ের", "েরা", "রা", "কে", "তে", "য়", "ে", "র", "ও", "ই"]}
STARTS = {"ar": ["وال", "بال", "ال"], "he": ["וה", "ה", "ב", "ל"], "ur": [], "fa": []}


def plain(text: str) -> str:
    """Small letters and nothing but letters, their signs and digits."""
    t = unicodedata.normalize("NFC", text).lower().replace("’", "'")
    return " ".join("".join(c if unicodedata.category(c)[0] in "LMN" or c == "'" else " " for c in t).split()).strip("'")


@lru_cache(maxsize=4)
def words_of(language: str) -> dict[str, str]:
    try:
        return json.loads((ART / "words" / f"{language}.json").read_text("utf-8"))
    except OSError:
        return {}


def look_up(word: str, language: str) -> str:
    """The drawings of a word, the best first, or nothing. Endings are taken off: নৌকায়, boats, der Bootes."""
    known = words_of(language)
    if word in known:
        return known[word]
    for start in STARTS.get(language, ()):
        if word.startswith(start) and word[len(start):] in known:
            return known[word[len(start):]]
    if language in CUTS:
        for end in CUTS[language]:
            if word.endswith(end) and len(word) - len(end) >= 2 and word[:-len(end)] in known:
                return known[word[:-len(end)]]
        return known.get(word[:-3] + "y", "") if language == "en" and word.endswith("ies") else ""
    indic = any("\u0900" <= c <= "\u0dff" for c in word)
    for cut in range(1, 5 if indic else 3):
        left = word[:-cut]
        if len(left) < (3 if indic else 4 if word[-cut:] in ("s", "n", "e", "a", "o", "i") and cut == 1 else 5):
            break
        if left in known:
            return known[left]
    return ""


def drawings(words: list[str], language: str) -> list[tuple[int, str]]:
    """(number of the word, drawing) for every word of a text that can be shown."""
    clear = [plain(w) for w in words]
    gap = "" if language in ("zh", "ja", "th", "km", "lo", "my") else " "
    out, i = [], 0
    while i < len(clear):
        for many in (3, 2, 1):
            part = clear[i:i + many]
            if len(part) == many and all(part) and (hit := look_up(gap.join(part), language)):
                out.append((i, hit.split()[0]))
                i += many
                break
        else:
            i += 1
    return out


# ---------------------------------------------------------------- the plan of the film

def plan(scenes: list[dict], voice: dict, shots: list[dict], language: str, title: str, fmt: str) -> list[dict]:
    """For every shot: the place, the weather, and who appears when. Frames count from the start of the film."""
    most = MANY[fmt]
    subject = [d for _, d in drawings(title.split(), language) or (drawings(title.split(), "en") if title.isascii() else [])]
    out: list[dict] = []
    before: list[str] = []
    home = {}  # the place of each scene
    last, stayed = "", 0  # a story goes on where it was, for one more scene
    for n, shot in enumerate(shots):
        spoken = voice["scenes"][shot["scene"]]["words"]
        inside = [(i, w) for i, w in enumerate(spoken) if shot["start"] <= round(w["s"] * FPS) < shot["end"]]
        found = [(max(shot["start"], round(inside[i][1]["s"] * FPS) - 3), d) for i, d in drawings([w["t"] for _, w in inside], language)]
        first = not any(s["scene"] == shot["scene"] for s in shots[:n])
        asked = [d for q in scenes[shot["scene"]].get("search") or [] for _, d in drawings(q.split(), "en")]
        if first and asked or not found:  # the picture words of the scene are there from the start
            have = {d for _, d in found}
            found = [(shot["start"] + 3 + 8 * i, d) for i, d in enumerate(dict.fromkeys(d for d in asked if d not in have))][:1 if found else most] + found
        votes = [PLACE_OF[d] for _, d in found if d in PLACE_OF for _ in range(1 if d in asked else 2)]  # what is said counts more than what was searched for
        place = max(dict.fromkeys(votes), key=votes.count) if votes else home.get(shot["scene"])
        night = (home.get(shot["scene"]) or "").endswith("night")
        if not place and last and not stayed:
            place, stayed, night = last, 1, last.endswith("night")
        elif not place:
            place, stayed = subject and shot["scene"] % 2 == 0 and PLACE_OF.get(subject[0]) or CALM[shot["scene"] % len(CALM)], 0
        elif votes:
            stayed = 0
        weather = "rain" if any(d in _RAIN for _, d in found) else "snow" if place == "snow" or any(d in _SNOW for _, d in found) else ""
        if weather and place in INSIDE:
            place = next((o["place"] for o in reversed(out) if o["place"] not in INSIDE), "meadow")
        if (night or any(d in _DARK for _, d in found)) and place in ("city", "meadow", "farm", "mountain"):
            place = "city-night" if place == "city" else "night"
        if home.get(shot["scene"]) in ("sunset", "sea-dusk") and place in ("meadow", "farm", "mountain"):
            place = "sunset"  # an evening stays an evening until its scene is over
        if any(WAY_OF.get(d) == "sail" for _, d in found) and place not in WATER:
            place = SHORE.get(place, "sea")
        if night and place == "sea":
            place = "sea-night"
        home[shot["scene"]] = last = place
        cast: list[list] = []
        for at, d in found:
            if d not in _SCENERY and d not in [c[1] for c in cast] and len(cast) < most and shot["end"] - at > 12:
                cast.append([at, d])
        if not cast and subject and n % 3 == 1:
            cast = [[shot["start"] + 3, d] for d in subject if d not in _SCENERY][:1]
        if not cast and before and n % 3 == 2:
            cast = [[shot["start"] + 3, before[-1]]]
        host = not cast  # somebody has to be on the stage: the robot speaks
        if cast:
            cast[0][0] = min(cast[0][0], shot["start"] + 6) if n else -THERE  # the first picture of the film is never empty
        before = [d for _, d in cast] or before
        out.append({"place": place, "weather": weather, "cast": [[at - shot["start"], d, _way(d, place)] for at, d in cast], "host": host, "since": 1 if n else -THERE,
                    "talk": [[round(w["s"] * FPS) - shot["start"], round(w["e"] * FPS) - shot["start"]] for _, w in inside] if host else []})
    return out


def _way(d: str, place: str) -> str:
    way = WAY_OF.get(d, "hop")
    if place == "deep":
        return "swim" if way in ("swim", "sail", "hop", "drive", "fly") else way
    if place in WATER and way != "fly":
        return "sail" if way in ("sail", "swim") else "float"  # a cow does not stand on the sea: it comes in a bubble
    return way


# ---------------------------------------------------------------- one frame, as a list of things to draw

SPOTS = {"short": [[[0.5, 1]], [[0.27, 0.72], [0.74, 0.72]]],
         "long": [[[0.5, 1]], [[0.3, 0.88], [0.7, 0.88]], [[0.19, 0.74], [0.81, 0.74], [0.5, 0.8]]]}
SIZE = {"short": 0.66, "long": 0.57}  # of the short side


def _chance(i: int, k: int) -> float:
    """Looks like chance, but is the same every time and in the browser."""
    x = ((i + 1) * 374761393 + (k + 1) * 668265263) & 0xFFFFFFFF
    x = ((x ^ x >> 13) * 1274126177) & 0xFFFFFFFF
    return (x ^ x >> 16) % 100003 / 100003


def _spring(t: float) -> float:
    """Pops up a little too large and settles."""
    return 0.0 if t <= 0 else 1.0 if t >= 0.7 else 1 + 2 ** (-11 * t) * math.sin((t * 11 - 0.75) * math.tau / 3.4)


def frame(scene: dict, f: int, start: int, frames: int, fmt: str) -> list[list]:
    """f counts from the start of the shot, start from the start of the film: the scenery moves on from shot to shot."""
    w, h = SHAPE[fmt]
    unit, p, t, now = min(w, h), PLACES[scene["place"]], (start + f) / FPS, start + f
    ground = round(h * GROUND[fmt])
    out: list[list] = [["sky", scene["place"]]]
    here = {c[1] for c in scene["cast"]}  # never two suns or two moons
    if p.get("stars"):
        for i in range(70):
            out.append(["dot", _chance(i, 1) * w, _chance(i, 2) * ground * 0.95, 1.5 + 3 * _chance(i, 3), "#ffffff", 0.35 + 0.45 * abs(math.sin(t * (0.6 + _chance(i, 4)) + i))])
    if p.get("sun") and scene["weather"] != "rain" and not here & _SUN:
        out += [["dot", w * 0.82, h * 0.15, unit * (0.17 + 0.008 * math.sin(t * 1.3)), "#fff3b0", 0.28], ["dot", w * 0.82, h * 0.15, unit * 0.115, "#ffe27a", 0.95]]
    if p.get("low sun"):
        out += [["dot", w * 0.5, ground - unit * 0.26, unit * (0.33 + 0.01 * math.sin(t)), "#ffd98a", 0.35], ["dot", w * 0.5, ground - unit * 0.26, unit * 0.24, "#ffe9b0", 0.95]]
    if p.get("moon") and not here & _MOON:
        out += [["dot", w * 0.8, h * 0.15, unit * 0.14, "#cfd8ff", 0.16], ["img", "1f315", w * 0.8, h * 0.15, unit * 0.2, 1, 1, 0, 1]]
    if p.get("planet"):
        out.append(["img", "1fa90", w * 0.8, h * 0.17 + 8 * math.sin(t * 0.7), unit * 0.26, 1, 1, 6 * math.sin(t * 0.4), 0.95])
    if p.get("clouds"):
        for i in range(4):
            s = unit * (0.16 + 0.12 * _chance(i, 5))
            out.append(["img", "2601", (_chance(i, 6) * (w + 2 * s) + now * (0.5 + 0.5 * (i % 2))) % (w + 2 * s) - s, h * (0.07 + 0.07 * i), s, 1, 1, 0, 0.85])
    for name, up, speed in p["strips"]:
        out.append(["strip", name, now * speed, ground - up * unit])
    if p.get("above"):
        out.append(["strip", p["above"], 0, -h * 0.02])
    if c := p.get("sparks"):
        for i in range(36):
            y = ground - (_chance(i, 7) * ground + now * (0.6 + _chance(i, 8))) % ground
            out.append(["dot", (_chance(i, 9) * w + 24 * math.sin(t * 0.8 + i)) % w, y, 2 + 4 * _chance(i, 10), c, 0.15 + 0.4 * abs(math.sin(t * 1.4 + i))])
    if p.get("bubbles"):
        for i in range(30):
            y = h - (_chance(i, 7) * h + now * (1.5 + 2 * _chance(i, 8))) % h
            out.append(["dot", _chance(i, 9) * w + 18 * math.sin(t * 1.5 + i), y, 4 + 12 * _chance(i, 10), "#d8f4ff", 0.28])
    away = min(1.0, (frames - f) / 5)  # everybody leaves with a quick step
    if scene["host"]:
        out += _host(scene, f, t, w, ground, unit, fmt, away)
    spots = SPOTS[fmt][max(0, len(scene["cast"]) - 1)]
    for (at, name, way), (x, big) in zip(scene["cast"], spots):
        if f >= at:
            out += _actor(name, way, (f - at) / FPS, x * w, ground, big * SIZE[fmt] * unit, w, away)
    for name, up, speed in p.get("front", ()):
        out.append(["strip", name, now * speed, ground - up * unit])
    if scene["weather"] == "rain":
        out.append(["shade", "#0a1430", 0.22])
        for i in range(110):
            fast = 30 + 16 * _chance(i, 11)
            y = (_chance(i, 12) * (h + 120) + now * fast) % (h + 120) - 120
            x = (_chance(i, 13) * (w + 200) - y * 0.16) % (w + 200) - 100
            out.append(["line", x, y, x - fast * 0.32, y + fast * 2, 3.5, "#d6e8ff", 0.42])
    elif scene["weather"] == "snow":
        for i in range(90):
            y = (_chance(i, 12) * (h + 40) + now * (2 + 3 * _chance(i, 11))) % (h + 40) - 20
            out.append(["dot", (_chance(i, 13) * w + 40 * math.sin(t * 0.9 + i)) % w, y, 3 + 7 * _chance(i, 14), "#ffffff", 0.8])
    return out


def _actor(name: str, way: str, t: float, x: float, ground: float, s: float, w: int, away: float) -> list[list]:
    pop = _spring(t) * away
    out: list[list] = []
    if way == "float":
        y = ground - s * 0.66 + s * 0.035 * math.sin(t * 2.1)
        return [["dot", x, y, s * 0.5 * pop, "#ffffff", 0.16], ["img", name, x, y, s * 0.8, pop, pop, 4 * math.sin(t * 1.7), 1]]
    if way in ("fly", "swim"):
        come = w * 0.7 * 2 ** (-6 * t)
        y = ground - s * (0.78 if way == "fly" else 0.62) + s * 0.08 * math.sin(t * 2.6)
        return [["img", name, x + come - 22 * t, y, s * 0.9, away, away, 5 * math.sin(t * 2.6 + 1), 1]]
    if way == "sail":
        come = w * 0.7 * 2 ** (-5 * t)
        return [["img", name, x + come - 18 * t, ground - s * 0.36 + s * 0.03 * math.sin(t * 2.4), s, away, away, 4 * math.sin(t * 1.9), 1]]
    if way == "drive":
        come = w * 0.8 * 2 ** (-5 * t)
        jump = abs(math.sin(t * 9)) * s * 0.018
        out.append(["oval", x + come - 26 * t, ground + s * 0.03, s * 0.4 * away, s * 0.05, "#000000", 0.22])
        return [*out, ["img", name, x + come - 26 * t, ground - s * 0.44 * away - jump, s, away, away, -7 * 2 ** (-5 * t), 1]]
    if way == "grow":
        out.append(["oval", x, ground + s * 0.03, s * 0.42 * min(1, pop), s * 0.05, "#000000", 0.2])
        return [*out, ["img", name, x, ground - s * 0.46 * pop, s, min(1, t * 6) * away * (1 + 0.012 * math.sin(t * 2)), pop, 1.4 * math.sin(t * 1.5), 1]]
    hop = abs(math.sin(t * 3.3)) if t > 0.5 else 0  # hop: up, down, and a little flat when it lands
    flat = 0.05 * max(0.0, 1 - hop * 4) if t > 0.5 else 0
    out.append(["oval", x, ground + s * 0.03, s * (0.4 - 0.08 * hop) * min(1, pop), s * 0.05, "#000000", 0.24 - 0.08 * hop])
    return [*out, ["img", name, x, ground - s * (0.45 * pop * (1 - flat) + 0.09 * hop), s, pop * (1 + flat), pop * (1 - flat), 3 * math.sin(t * 3.3), 1]]


def _host(scene: dict, f: int, t: float, w: int, ground: float, unit: float, fmt: str, away: float) -> list[list]:
    s = unit * SIZE[fmt] * 0.95
    pop = _spring((f - scene["since"]) / FPS) * away
    x, y, turn = w / 2, ground - s * 0.56 + s * 0.025 * math.sin(t * 2.2), 3 * math.sin(t * 1.4)
    open_ = next((abs(math.sin((f - a) * 0.62 + 0.5)) for a, b in scene["talk"] if a <= f < b), 0.0)
    blink = 0.12 if now_blinks(t) else 1.0
    k = s / 32 * pop  # the drawing is 32 units wide
    parts = [["oval", x, ground + s * 0.03, s * 0.36 * min(1, pop), s * 0.045, "#000000", 0.24], ["img", "host", x, y, s, pop, pop, turn, 1]]
    a = math.radians(turn)

    def part(px: float, py: float, wide: float, tall: float, colour: str) -> list:
        dx, dy = (px - 16) * k, (py - 16) * k
        return ["pill", x + dx * math.cos(a) - dy * math.sin(a), y + dx * math.sin(a) + dy * math.cos(a), wide * k, tall * k, turn, colour, 1]
    return [*parts, part(10.2, 14.4, 2.7, 5 * blink, "#35b6ff"), part(21.8, 14.4, 2.7, 5 * blink, "#35b6ff"), part(16, 24.4, 7.6 - 2.4 * open_, 1.3 + 3.4 * open_, "#3a2350")]


def now_blinks(t: float) -> bool:
    return t % 3.7 < 0.13


def rules() -> dict:
    """Everything the website's cartoon.js needs to make the same film."""
    return {"places": PLACES, "ground": GROUND, "water": WATER, "shore": SHORE, "inside": INSIDE, "calm": CALM, "place": PLACE_OF, "way": WAY_OF, "many": MANY, "cuts": CUTS, "starts": STARTS, "spots": SPOTS, "size": SIZE, "there": THERE,
            "scenery": sorted(_SCENERY), "rain": sorted(_RAIN), "snow": sorted(_SNOW), "dark": sorted(_DARK), "sun": sorted(_SUN), "moon": sorted(_MOON), "lists": sorted(p.stem for p in (ART / "words").glob("*.json"))}


# ---------------------------------------------------------------- drawing it

_ready = threading.local()


class Board:
    """Draws the frames of one shot with Skia, the library that also draws Chrome's pages."""

    def __init__(self, fmt: str):
        import skia
        self.skia, self.fmt = skia, fmt
        self.w, self.h = SHAPE[fmt]
        self.surface = skia.Surface.MakeRasterN32Premul(self.w, self.h)
        self.images: dict = {}
        self.poses: dict = {}
        self.soft = skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kNearest)
        self.sharp = skia.SamplingOptions()

    def image(self, folder: str, name: str):
        key = (folder, name)
        if key not in self.images:
            im = self.skia.Image.MakeFromEncoded(self.skia.Data.MakeFromFileName(str(ART / folder / f"{name}.webp")))
            im = self.kept(im.width(), im.height(), lambda c: c.drawImage(im, 0, 0))
            if folder == "things":
                im = im.withDefaultMipmaps()
            self.images[key] = im
        return self.images[key]

    def kept(self, w: int, h: int, draw):
        """A picture in the form that Skia copies a hundred times faster than any other. Everything large is prepared like this once."""
        s = self.skia.Surface.MakeRasterN32Premul(w, h)
        draw(s.getCanvas())
        return s.makeImageSnapshot()

    def colour(self, text: str, alpha: float = 1) -> int:
        return self.skia.Color(int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16), round(255 * alpha))

    def turned(self, name: str, size: int, turn: float):
        """Turning a picture takes thirty times longer than copying it, so every position (a quarter of a degree) is drawn once and used again."""
        key = (name, size, turn)
        if key not in self.poses:
            im, wide = self.image("things", name), 2 * math.ceil(size * (0.5 + abs(math.sin(math.radians(turn))) / 2)) + 4

            def pose(k) -> None:
                k.translate(wide / 2, wide / 2)
                k.rotate(turn)
                k.scale(size / im.width(), size / im.height())
                k.drawImage(im, -im.width() / 2, -im.height() / 2, self.soft)
            self.poses[key] = self.kept(wide, wide, pose)
        return self.poses[key]

    def draw(self, things: list[list]) -> None:
        sk, c = self.skia, self.surface.getCanvas()
        smooth = lambda text, alpha: sk.Paint(AntiAlias=True, Color=self.colour(text, alpha))
        for kind, *a in things:
            if kind == "sky":
                c.drawImage(self.sky(a[0]), 0, 0)
            elif kind == "strip":
                name, gone, top = a
                im = self.image("scenery", name)
                x = -(gone % im.width())
                while x < self.w:
                    c.drawImage(im, x, round(top), self.soft if x % 1 else self.sharp)
                    x += im.width()
            elif kind == "img":
                name, x, y, size, sx, sy, turn, alpha = a
                if sx > 0 and sy > 0:
                    im = self.turned(name, round(size), round(turn * 4) / 4)
                    c.save()
                    c.translate(x, y)
                    c.scale(sx, sy)
                    c.drawImage(im, -im.width() / 2, -im.height() / 2, self.soft, sk.Paint(Alphaf=alpha))
                    c.restore()
            elif kind == "dot":
                self.disc(c, a[0], a[1], a[2], a[2], a[3], a[4])
            elif kind == "oval":
                self.disc(c, *a)
            elif kind == "pill":
                x, y, wide, tall, turn, colour, alpha = a
                c.save()
                c.translate(x, y)
                c.rotate(turn)
                r = min(wide, tall) / 2
                c.drawRoundRect(sk.Rect.MakeXYWH(-wide / 2, -tall / 2, wide, tall), r, r, smooth(colour, alpha))
                c.restore()
            elif kind == "line":
                dx, dy, wide = round(a[2] - a[0]), round(a[3] - a[1]), a[4]
                key = ("line", dx, dy, *a[4:])
                if key not in self.images:
                    paint = sk.Paint(AntiAlias=True, Color=self.colour(a[5], a[6]), StrokeWidth=wide, StrokeCap=sk.Paint.kRound_Cap, Style=sk.Paint.kStroke_Style)
                    left, up = max(0, -dx) + wide, max(0, -dy) + wide
                    self.images[key] = self.kept(round(abs(dx) + 2 * wide + 1), round(abs(dy) + 2 * wide + 1), lambda k: k.drawLine(left, up, left + dx, up + dy, paint))
                c.drawImage(self.images[key], round(a[0] - max(0, -dx) - wide), round(a[1] - max(0, -dy) - wide))
            elif kind == "shade":
                key = ("shade", *a)
                if key not in self.images:
                    self.images[key] = self.kept(self.w, self.h, lambda k: k.clear(self.colour(*a)))
                c.drawImage(self.images[key], 0, 0)

    def disc(self, c, x: float, y: float, rx: float, ry: float, colour: str, alpha: float) -> None:
        if rx <= 0 or ry <= 0:
            return
        sk, r = self.skia, 16 if rx < 20 else 256
        key = ("disc", colour, r)
        if key not in self.images:
            self.images[key] = self.kept(2 * r + 4, 2 * r + 4, lambda k: k.drawCircle(r + 2, r + 2, r, sk.Paint(AntiAlias=True, Color=self.colour(colour)))).withDefaultMipmaps()
        c.save()
        c.translate(x, y)
        c.scale(rx / r, ry / r)
        c.drawImage(self.images[key], -r - 2, -r - 2, self.soft, sk.Paint(Alphaf=alpha))
        c.restore()

    def sky(self, place: str):
        sk = self.skia
        if ("sky", place) not in self.images:
            colours = [self.colour(x) for x in PLACES[place]["sky"]]
            paint = sk.Paint(Dither=True, Shader=sk.GradientShader.MakeLinear([sk.Point(0, 0), sk.Point(0, self.h * GROUND[self.fmt])], colours, [0.0, 0.55, 1.0]))
            self.images["sky", place] = self.kept(self.w, self.h, lambda k: k.drawPaint(paint))
        return self.images["sky", place]


def board(fmt: str) -> Board:
    """One board for each thread, so pictures are opened only once."""
    boards = _ready.__dict__.setdefault("boards", {})
    if fmt not in boards:
        boards[fmt] = Board(fmt)
    return boards[fmt]


def frames(shot: dict, fmt: str):
    """The raw BGRA pictures of a shot, one after the other."""
    b, many = board(fmt), shot["end"] - shot["start"]
    b.poses.clear()
    for f in range(many):
        b.draw(frame(shot["cartoon"], f, shot["start"], many, fmt))
        yield b.surface.makeImageSnapshot().tobytes()


def still(shot: dict, fmt: str, files: dict[Path, float]) -> None:
    """One picture of the shot in several sizes, for the list of pictures on the page."""
    b, many = board(fmt), shot["end"] - shot["start"]
    b.draw(frame(shot["cartoon"], max(0, min(many - 8, max([c[0] for c in shot["cartoon"]["cast"]] or [0]) + 24)), shot["start"], many, fmt))
    whole = b.surface.makeImageSnapshot()
    for to, part in files.items():
        w, h = round(b.w * part), round(b.h * part)
        im = whole if part == 1 else b.kept(w, h, lambda c: c.drawImageRect(whole, b.skia.Rect.MakeWH(w, h), b.skia.SamplingOptions(b.skia.FilterMode.kLinear, b.skia.MipmapMode.kLinear)))
        write_atomic(to, bytes(im.encodeToData(b.skia.kJPEG, 88)))


def find(folder: Path, scenes: list[dict], voice: dict, shots: list[dict], fmt: str, title: str, sources: list | None, check, tick, ready: dict | None = None) -> list[dict]:
    """Plans every shot, draws a small picture of each, and writes the same files as the photo search does. ready: your own files for some shots."""
    pics = folder / "pictures"
    pics.mkdir(parents=True, exist_ok=True)
    w, h = SHAPE[fmt]

    def one(n: int, shot: dict, scene: dict) -> dict:
        if ready and n in ready:
            return pictures.prepare(pics, shot, *ready[n])
        key = digest(VERSION, scene, shot["start"], shot["end"], fmt)
        out = {**shot, "cartoon": scene, "file": f"pictures/{key}.jpg", "small": f"pictures/{key}_s.jpg", "medium": f"pictures/{key}_m.jpg", "hash": key, "size": [w, h],
               "picture": {"id": f"cartoon:{n}:{key}", "source": "TubeKarigar", "title": f"Cartoon: {scene['place']}", "author": "TubeKarigar", "licence": pictures.CARTOON, "licence_url": f"{pictures.FLUENT}/blob/main/LICENSE", "page": pictures.FLUENT}}
        if not (folder / out["medium"]).exists():
            still(out, fmt, {folder / out["file"]: 1, folder / out["small"]: 240 / h, folder / out["medium"]: min(1, 960 / h)})
        return out
    made = plan(scenes, voice, shots, voice["language"], title, fmt)
    result = side_by_side([lambda n=n, s=s, p=p: one(n, s, p) for n, (s, p) in enumerate(zip(shots, made))], 2, check, lambda n: tick(n, len(shots), "cartoon"))
    write_json(folder / "pictures.json", {"shots": result, "drawn": 0, "trouble": {}, "clips": sum("clip" in s for s in result), "ai": 0})
    write_atomic(folder / "credits.txt", pictures.credits(result, sources))
    return result
