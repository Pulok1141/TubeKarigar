"""Text rules: words, sentences and scenes in every language, and Bangla numbers written as words."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

from .languages import get

BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_N = ("শূন্য এক দুই তিন চার পাঁচ ছয় সাত আট নয় দশ এগারো বারো তেরো চৌদ্দ পনেরো ষোলো সতেরো আঠারো উনিশ "
      "বিশ একুশ বাইশ তেইশ চব্বিশ পঁচিশ ছাব্বিশ সাতাশ আটাশ ঊনত্রিশ "
      "ত্রিশ একত্রিশ বত্রিশ তেত্রিশ চৌত্রিশ পঁয়ত্রিশ ছত্রিশ সাঁইত্রিশ আটত্রিশ ঊনচল্লিশ "
      "চল্লিশ একচল্লিশ বিয়াল্লিশ তেতাল্লিশ চুয়াল্লিশ পঁয়তাল্লিশ ছেচল্লিশ সাতচল্লিশ আটচল্লিশ ঊনপঞ্চাশ "
      "পঞ্চাশ একান্ন বায়ান্ন তিপ্পান্ন চুয়ান্ন পঞ্চান্ন ছাপ্পান্ন সাতান্ন আটান্ন ঊনষাট "
      "ষাট একষট্টি বাষট্টি তেষট্টি চৌষট্টি পঁয়ষট্টি ছেষট্টি সাতষট্টি আটষট্টি ঊনসত্তর "
      "সত্তর একাত্তর বাহাত্তর তিয়াত্তর চুয়াত্তর পঁচাত্তর ছিয়াত্তর সাতাত্তর আটাত্তর ঊনআশি "
      "আশি একাশি বিরাশি তিরাশি চুরাশি পঁচাশি ছিয়াশি সাতাশি অষ্টাশি ঊননব্বই "
      "নব্বই একানব্বই বিরানব্বই তিরানব্বই চুরানব্বই পঁচানব্বই ছিয়ানব্বই সাতানব্বই আটানব্বই নিরানব্বই")


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


BN_NUMBERS = tuple(nfc(_N).split())
assert len(BN_NUMBERS) == 100

_LETTERS = dict(zip("abcdefghijklmnopqrstuvwxyz", nfc(
    "এ বি সি ডি ই এফ জি এইচ আই জে কে এল এম এন ও পি কিউ আর এস টি ইউ ভি ডব্লিউ এক্স ওয়াই জেড").split()))
_WORDS = {k: nfc(v) for k, v in {
    "youtube": "ইউটিউব", "facebook": "ফেসবুক", "google": "গুগল", "nasa": "নাসা", "unesco": "ইউনেস্কো",
    "internet": "ইন্টারনেট", "computer": "কম্পিউটার", "mobile": "মোবাইল", "video": "ভিডিও", "km": "কিলোমিটার",
    "kg": "কেজি", "cm": "সেন্টিমিটার", "m": "মিটার", "covid": "কোভিড", "robot": "রোবট", "online": "অনলাইন",
}.items()}
_YEAR_NEXT = re.compile(nfc(r"^(সাল|খ্রিস্টাব্দ|খ্রিষ্টাব্দ)"))


def bn_int(n: int) -> str:
    """A whole number in Bangla words, using lakh and crore."""
    if n < 0:
        return "মাইনাস " + bn_int(-n)
    if n < 100:
        return BN_NUMBERS[n]
    parts = []
    if n >= 10_000_000:
        parts.append(bn_int(n // 10_000_000) + " কোটি")
        n %= 10_000_000
    for size, name in ((100_000, "লাখ"), (1000, "হাজার")):
        if n >= size:
            parts.append(f"{BN_NUMBERS[n // size]} {name}")
            n %= size
    if n >= 100:
        parts.append(("একশো" if n // 100 == 1 else BN_NUMBERS[n // 100] + "শো"))
        n %= 100
    if n:
        parts.append(BN_NUMBERS[n])
    return " ".join(parts)


def bn_year(n: int) -> str:
    """1971 is read “উনিশশো একাত্তর”, not “এক হাজার নয়শো একাত্তর”."""
    if 1100 <= n <= 1999:
        rest = n % 100
        return BN_NUMBERS[n // 100] + "শো" + (f" {BN_NUMBERS[rest]}" if rest else "")
    return bn_int(n)


def _number(token: str, year: bool) -> str:
    whole, _, frac = token.replace(",", "").partition(".")
    n = int(whole)
    if frac:
        return bn_int(n) + " দশমিক " + " ".join(BN_NUMBERS[int(d)] for d in frac)
    if len(whole) > 1 and whole.startswith("0") or len(whole) > 11:  # phone numbers and codes
        return " ".join(BN_NUMBERS[int(d)] for d in whole)
    return bn_year(n) if year else bn_int(n)


_TOKEN = re.compile(r"[$৳]?\d[\d,]*(?:\.\d+)?%?|[A-Za-z]+|[^\dA-Za-z]+")


def speak_bn(word: str, following: str = "", spell: bool = True) -> str:
    """How one written word is said aloud, using only Bangla letters. The natural voices know Latin words: spell=False leaves those."""
    out = []
    for t in _TOKEN.findall(nfc(word).translate(BN_DIGITS)):
        if re.match(r"[$৳]?\d", t):
            money, percent = t[0] if t[0] in "$৳" else "", t.endswith("%")
            core = t.strip("$৳%")
            tail = ""
            while core.endswith(","):
                core, tail = core[:-1], ","
            year = bool(re.fullmatch(r"\d{4}", core)) and bool(_YEAR_NEXT.match(nfc(following)))
            s = _number(core, year)
            s += {"৳": " টাকা", "$": " ডলার"}.get(money, "") + (" শতাংশ" if percent else "")
            out.append(s + tail)
        elif t.isascii() and t.isalpha():
            w = _WORDS.get(t.lower())
            out.append(w if w else " ".join(_LETTERS[c] for c in t.lower()) if spell else t)
        else:
            out.append(t.replace("%", " শতাংশ").replace("৳", " টাকা ").replace("&", " এবং "))
    s = "".join(out)  # a case ending such as “১০টি” stays joined to its number
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- words, in every script

class _Windows:
    """Windows' own word splitter (ICU). It knows Thai, Lao, Khmer, Burmese, Chinese and Japanese words."""

    def __init__(self):
        import ctypes
        self._c = ctypes
        dll = ctypes.WinDLL("icu.dll")
        self._open, self._next, self._close = dll.ubrk_open, dll.ubrk_next, dll.ubrk_close
        self._open.restype = ctypes.c_void_p
        self._open.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int32, ctypes.POINTER(ctypes.c_int)]
        self._next.restype, self._next.argtypes = ctypes.c_int32, [ctypes.c_void_p]
        self._close.argtypes = [ctypes.c_void_p]

    def split(self, text: str, language: str) -> list[str]:
        raw = text.encode("utf-16-le")
        memory = self._c.create_string_buffer(raw + b"\0\0")  # must stay alive until the splitter is closed
        status = self._c.c_int(0)
        it = self._open(1, language.encode(), memory, len(raw) // 2, self._c.byref(status))
        if status.value > 0 or not it:
            raise OSError(f"ICU error {status.value}")
        try:
            out, a = [], 0
            while (b := self._next(it)) != -1:
                out.append(raw[2 * a:2 * b].decode("utf-16-le"))
                a = b
            return out
        finally:
            self._close(it)


@lru_cache(maxsize=1)
def _splitter():
    try:
        return _Windows()
    except (ImportError, AttributeError, OSError):
        return None


# Without that splitter: whole letters with their vowel signs, whole numbers and whole Latin words.
_PIECE = re.compile(r"[0-9A-Za-z][0-9A-Za-z.,]*|\s+|.[\u0300-\u036f\u0e31\u0e34-\u0e3a\u0e47-\u0e4e\u0eb1\u0eb4-\u0ebc\u0ec8-\u0ecd\u17b4-\u17d3\u102b-\u103e\u200d]*", re.S)
_OPENS = "「『（《〈【“‘([{«"


def split_words(text: str, language: str = "bn") -> list[str]:
    """Words as shown on screen. A lone dash or quote mark stays with its neighbour.
    Where words are written without spaces, a word may carry the space that follows it."""
    text = nfc(text)
    if get(language).spaces:
        out: list[str] = []
        for w in text.split():
            if out and not re.search(r"\w", w):
                out[-1] += " " + w
            else:
                out.append(w)
        return out
    icu = _splitter()
    text = " ".join(text.split())
    out, opening = [], ""
    for p in icu.split(text, language) if icu else _PIECE.findall(text):
        if p.isspace():
            if out:
                out[-1] += " "
        elif p in _OPENS:
            opening += p
        elif out and not opening and not re.search(r"\w", p):
            out[-1] = out[-1].rstrip() + p
        else:
            out.append(opening + p)
            opening = ""
    if out:
        out[-1] = out[-1].rstrip() + opening
    return out


def spoken_words(text: str, language: str) -> list[str]:
    words = split_words(text, language)
    if language != "bn":
        return words
    return [speak_bn(w, words[i + 1] if i + 1 < len(words) else "") for i, w in enumerate(words)]


# ---------------------------------------------------------------- sentences

_STOPS = "।॥?!。！？؟۔።။។։…"
_PAUSES = ",;:—–،؛、，；：፣၊"
_CLOSES = "\"'”’»)]）」』"
_SHORT = {"mr", "mrs", "ms", "dr", "prof", "st", "vs", "no", "jr", "sr", "etc", "e.g", "i.e", "approx", "sra", "dra", "z.b", "ca", "bzw", "nr", "ডা", "মো", "মোঃ", "ড"}


def split_sentences(text: str) -> list[str]:
    """Sentences in any language. A full stop inside a number, a web address or after “Dr” does not end one."""
    text, out, a, i = nfc(text), [], 0, 0
    while i < len(text):
        c, end = text[i], False
        if c in _STOPS:
            end = True
        elif c == ".":
            before = re.search(r"[\w.]*$", text[a:i])[0].lower()
            after = text[i + 1:].lstrip(_CLOSES + ".")
            end = (not after or after[0].isspace()) and before not in _SHORT and not (len(before) == 1 and before.isalpha()) \
                and not after.lstrip()[:1].islower() and not (len(before) < 3 and before.isdecimal() and after.strip())  # “am 6. Mai”, “1. Mix”
        i += 1
        if end:
            while i < len(text) and text[i] in _STOPS + _CLOSES + ".":
                i += 1
            out.append(text[a:i])
            a = i
    return [s.strip() for s in [*out, text[a:]] if s.strip()]


def ends_phrase(word: str) -> bool:
    return bool(word) and word.rstrip().rstrip(_CLOSES)[-1:] in tuple(_STOPS + _PAUSES + ".")


# ---------------------------------------------------------------- your own words, turned into scenes

_PICTOGRAM = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\u2190-\u21ff\ufe0f\u20e3\U000e0020-\U000e007f]\u200d?")
MOST_LETTERS = 100_000  # about two hours


def tidy(text: str) -> str:
    """What was pasted, without emoji, hidden control letters and formatting stars, which can be neither spoken nor drawn."""
    text = _PICTOGRAM.sub("", nfc(text.replace("\r\n", "\n").replace("\r", "\n")))
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Co", "Cs", "Cn"))
    text = re.sub(r"[*`~]+|(?<!\w)_+|_+(?!\w)", "", text.replace("\u200b", "").replace("\ufeff", ""))
    return "\n".join(" ".join(line.split()) for line in text.split("\n")).strip()


def parse_script(text: str, language: str) -> list[dict]:
    """Scenes from plain text. Two extra marks are understood, each on its own line:
    [old boat, river]   what the pictures should show from here on
    # Life on the river   words shown at the top of the screen for the next scene"""
    scenes: list[dict] = []
    room = 170 if get(language).spaces else 75
    search: list[str] = []
    key = ""
    for block in re.split(r"\n\s*\n|\n(?=[\[#])|(?<=\])\n", tidy(text)):
        lines = []
        for line in block.split("\n"):
            if m := re.fullmatch(r"\[(.+)\]", line):
                search = [w.strip() for w in re.split(r"[,،、，;]", m[1]) if w.strip()][:6]
            elif line.startswith("#"):
                key = line.lstrip("# ").strip()[:60]
            else:
                lines.append(line)
        now = ""
        said = []
        for sentence in [s for line in lines for s in split_sentences(line)]:
            for piece in _shorten(sentence, room * 2, language):
                if now and len(now) + len(piece) > room:
                    said.append(now)
                    now = piece
                else:
                    now = f"{now} {piece}".strip()
        for say in [*said, now]:
            if any(c.isalnum() for c in say):
                scenes.append({"say": say, "key": key, "search": search})
                key = ""
    return scenes


def _shorten(sentence: str, most: int, language: str) -> list[str]:
    """A very long sentence is spoken in parts, cut at a comma where possible."""
    if len(sentence) <= most:
        return [sentence]
    gap = " " if get(language).spaces else ""
    out, now = [], ""
    for w in split_words(sentence, language):
        if now and (len(now) + len(w) > most or (len(now) > most * 0.6 and ends_phrase(now))):
            out.append(now.strip())
            now = ""
        now += (gap if now else "") + w
    return [*out, now.strip()]


def write_script(scenes: list[dict]) -> str:
    """The same text form, for editing. parse_script reads it back."""
    out, before = [], None
    for s in scenes:
        lines = []
        if s.get("search") and s["search"] != before:
            lines.append(f"[{', '.join(s['search'])}]")
            before = s["search"]
        if s.get("key"):
            lines.append(f"# {s['key']}")
        out.append("\n".join([*lines, s["say"]]))
    return "\n\n".join(out)


_SCRIPTS = {}


def written_in(text: str, language: str) -> float:
    """How much of a text uses the letters of this language, from 0 to 1."""
    def script(c: str) -> str:
        if c not in _SCRIPTS:
            _SCRIPTS[c] = unicodedata.name(c, "?").split()[0].replace("HIRAGANA", "CJK").replace("KATAKANA", "CJK")
        return _SCRIPTS[c]
    wanted = {script(c) for c in get(language).hello + get(language).native if c.isalpha()}
    letters = [c for c in text if c.isalpha()]
    return sum(script(c) in wanted for c in letters) / len(letters) if letters else 0.0
