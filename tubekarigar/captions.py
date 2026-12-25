"""Shot timing, on-screen captions (ASS) and the subtitle file (SRT)."""
from __future__ import annotations

import unicodedata

from . import fonts
from .languages import get, joiner
from .text import _STOPS, ends_phrase

FPS = 30
SHAPE = {"short": (1080, 1920), "long": (1920, 1080)}
SHOT = {"short": (2.0, 2.7, 3.0), "long": (3.0, 4.2, 5.0)}  # shortest, ideal, longest (seconds)


# ---------------------------------------------------------------- shots

def plan_shots(voice: dict, fmt: str) -> list[dict]:
    """Cut the video into shots. Every cut lands on the start of a word."""
    low, ideal, high = SHOT[fmt] if voice["duration"] < 480 else (3.6, 5.6, 7.0) if voice["duration"] < 1500 else (5.0, 8.0, 10.0)  # calmer when it is long
    total = round(voice["duration"] * FPS)
    scenes = voice["scenes"]
    shots = []
    for i, sc in enumerate(scenes):
        a = 0 if i == 0 else round(sc["words"][0]["s"] * FPS)
        b = total if i + 1 == len(scenes) else round(scenes[i + 1]["words"][0]["s"] * FPS)
        starts = [round(w["s"] * FPS) for w in sc["words"][1:]]
        cuts, at = [a], a
        while b - at > high * FPS:
            left = b - at
            n = max(2, round(left / (ideal * FPS)))
            if left / n < low * FPS and left / (n - 1) <= high * FPS * 1.15:
                n -= 1
            if n < 2:
                break
            target = at + left / n
            options = [s for s in starts if at + low * FPS * 0.6 <= s <= min(at + high * FPS, b - low * FPS * 0.5)]
            if not options:  # one very long word: cut on time instead
                options = [round(at + min(left / n, high * FPS))]
            at = min(options, key=lambda s: abs(s - target))
            cuts.append(at)
        for x, y in zip(cuts, cuts[1:] + [b]):
            shots.append({"scene": i, "start": x, "end": y})
    return shots


# ---------------------------------------------------------------- the look of the words

STYLE = {  # em: the size of the letters in pixels, the same for every font; room: how wide a group of words may be
    "short": {"cap": 73, "cap_out": 10, "cap_y": 1452, "key": 56, "key_y": 214, "pad": 22, "wide": 900, "room": 1400, "most": 4},
    "long": {"cap": 47, "cap_out": 7, "cap_y": 944, "key": 42, "key_y": 104, "pad": 18, "wide": 1560, "room": 1250, "most": 7},
}
WHITE, INK, SPOKEN = "&H00FFFFFF", "&H00161009", "&H003CC8FF"  # ASS colours are BGR; SPOKEN is a warm yellow


class Look:
    """The font, direction and line breaks for one video."""

    def __init__(self, language: str, text: str = ""):
        info = get(language)
        self.language, self.rtl, self.joiner = language, info.right_to_left, joiner(language)
        self.most = 1 if info.spaces else 3  # without spaces, words are short: allow more of them in a group
        self.font = fonts.pick(text or info.hello, info.font)
        self.missing = sorted(self.font.missing(text))

    @classmethod
    def of(cls, voice: dict, keys: list[str]) -> "Look":
        return cls(voice.get("language", "bn"), " ".join([w["t"] for sc in voice["scenes"] for w in sc["words"]] + keys))

    def wide(self, words: list[str], em: float) -> float:
        return self.font.width(self.joiner.join(words).strip()) * em

    def lines(self, words: list[str], em: float, room: float) -> tuple[int, float]:
        """Where to break into two even lines (0: one line is enough), and how much to shrink if even that is too wide."""
        whole = self.wide(words, em)
        if whole <= room:
            return 0, 1.0
        if len(words) < 2:
            return 0, room / whole
        best = min(range(1, len(words)), key=lambda k: max(self.wide(words[:k], em), self.wide(words[k:], em)))
        return best, min(1.0, room / max(self.wide(words[:best], em), self.wide(words[best:], em)))


# ---------------------------------------------------------------- captions

def chunks(words: list[dict], fmt: str, look: Look | None = None) -> list[list[dict]]:
    """Groups of 2 to 4 words for Shorts, up to 7 for normal videos."""
    look = look or Look("bn")
    st = STYLE[fmt]
    most, room = st["most"] * look.most, st["room"]

    def size(group: list[dict]) -> float:
        return look.wide([x["t"] for x in group], st["cap"])
    groups, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        if (nxt is None or len(cur) >= most or size([*cur, nxt]) > room
                or (len(cur) >= 2 and ends_phrase(w["t"])) or nxt["s"] - w["e"] > 0.45):
            groups.append(cur)
            cur = []
    out: list[list[dict]] = []
    for g in groups:  # no lonely word on screen when it can join the group before it
        if (len(g) == 1 and out and len(out[-1]) < most and not ends_phrase(out[-1][-1]["t"]) and size(out[-1] + g) <= room * 1.15):
            out[-1] = out[-1] + g
        elif (len(g) == 1 and out and len(out[-1]) >= 3 and not ends_phrase(out[-1][-1]["t"])):
            g.insert(0, out[-1].pop())
            out.append(g)
        else:
            out.append(g)
    return out


def _stamp(sec: float) -> str:
    cs = max(0, round(sec * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def ass_text(s: str) -> str:
    """Text can never become an ASS command."""
    return s.replace("\\", "⧵").replace("{", "(").replace("}", ")").replace("\n", " ")


def events(voice: dict, keys: list[str], fmt: str, look: Look | None = None) -> list[dict]:
    """Every caption and key fact on the whole video's timeline."""
    look = look or Look.of(voice, keys)
    out = []
    for i, sc in enumerate(voice["scenes"]):
        end = voice["scenes"][i + 1]["start"] if i + 1 < len(voice["scenes"]) else voice["duration"]
        groups = chunks(sc["words"], fmt, look)
        for g, group in enumerate(groups):
            until = groups[g + 1][0]["s"] if g + 1 < len(groups) else min(end, group[-1]["e"] + 0.35)
            until = min(until, group[-1]["e"] + 0.6)
            for k, w in enumerate(group):
                b = group[k + 1]["s"] if k + 1 < len(group) else until
                if b > w["s"]:
                    out.append({"kind": "cap", "s": w["s"], "e": b, "words": [x["t"] for x in group], "now": k})
        if keys[i]:
            out.append({"kind": "key", "s": sc["start"] + 0.12, "e": min(end, sc["start"] + 6) - 0.06, "text": keys[i]})
    return out


def ass_for_shot(evs: list[dict], start: float, end: float, fmt: str, look: Look | None = None) -> str:
    """The captions of one shot, with times counted from the start of that shot."""
    look = look or Look("bn")
    w, h = SHAPE[fmt]
    st = STYLE[fmt]
    size = {k: st[k] * look.font.tall for k in ("cap", "key")}
    way = -1 if look.rtl else 1  # -1: the renderer finds the reading direction itself
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{look.font.family},{size['cap']:.0f},{WHITE},{WHITE},{INK},&H80000000,-1,0,0,0,100,100,0,0,1,{st['cap_out']},0,5,60,60,0,{way}
Style: Key,{look.font.family},{size['key']:.0f},{INK},{INK},{SPOKEN},{SPOKEN},-1,0,0,0,100,100,0,0,3,{st['pad']},0,5,60,60,0,{way}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    def lay(words: list[str], shown: list[str], kind: str) -> str:
        cut, shrink = look.lines(words, st[kind], st["wide"])
        j = look.joiner
        text = j.join(shown[:cut]).rstrip() + "\\N" + j.join(shown[cut:]) if cut else j.join(shown)
        return (f"{{\\fs{size[kind] * shrink:.0f}}}" if shrink < 1 else "") + text.rstrip()

    lines = []
    for e in evs:
        a, b = max(e["s"], start), min(e["e"], end)
        if b - a < 0.02:
            continue
        if e["kind"] == "cap":
            shown = [("{\\c" + SPOKEN + "&}" + ass_text(t) + "{\\c" + WHITE + "&}") if k == e["now"] else ass_text(t)
                     for k, t in enumerate(e["words"])]
            text = f"{{\\pos({w // 2},{st['cap_y']})}}" + lay(e["words"], shown, "cap")
        else:
            fade_in = 160 if e["s"] >= start else 0   # a key fact that runs over a cut must not blink
            fade_out = 120 if e["e"] <= end else 0
            from .text import split_words
            words = split_words(ass_text(e["text"]), look.language)
            text = f"{{\\pos({w // 2},{st['key_y']})\\fad({fade_in},{fade_out})}}" + lay(words, words, "key")
        lines.append(f"Dialogue: {0 if e['kind'] == 'key' else 1},{_stamp(a - start)},{_stamp(b - start)},"
                     f"{'Cap' if e['kind'] == 'cap' else 'Key'},,0,0,0,,{text}")
    return head + "\n".join(lines) + "\n"


# ---------------------------------------------------------------- subtitles

def _columns(text: str) -> int:
    """Chinese, Japanese and Korean letters take two columns, vowel signs none."""
    return sum(0 if unicodedata.category(c) in ("Mn", "Me", "Cf") else 2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def srt(voice: dict) -> str:
    """Sentence-sized subtitles: at most 42 characters a line, two lines and seven seconds."""
    join = joiner(voice.get("language", "bn")).join
    cues = []
    for sc in voice["scenes"]:
        cur: list[dict] = []
        for i, w in enumerate(sc["words"]):
            cur.append(w)
            nxt = sc["words"][i + 1] if i + 1 < len(sc["words"]) else None
            size = _columns(join(x["t"] for x in cur))
            if (nxt is None or size + _columns(nxt["t"]) > 80 or nxt["e"] - cur[0]["s"] > 7
                    or w["t"].rstrip()[-1:] in tuple(_STOPS + ".") and ends_phrase(w["t"]) and size > 12 or (size > 45 and ends_phrase(w["t"]))):
                cues.append(cur)
                cur = []

    def stamp(t: float) -> str:
        ms = max(0, round(t * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"

    out = []
    for n, c in enumerate(cues):
        nxt = cues[n + 1][0]["s"] if n + 1 < len(cues) else voice["duration"]
        words = [w["t"] for w in c]
        line = join(words).strip()
        if _columns(line) > 42:
            best = min(range(1, len(words)), key=lambda k: abs(_columns(join(words[:k])) - _columns(line) / 2), default=0)
            line = join(words[:best]).rstrip() + "\n" + join(words[best:]).strip() if best else line
        out.append(f"{n + 1}\n{stamp(c[0]['s'])} --> {stamp(min(c[-1]['e'] + 0.3, nxt))}\n{line}\n")
    return "\n".join(out)
