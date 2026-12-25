"""Reads font files, so captions use a font that has every letter, and lines break where they really fit."""
from __future__ import annotations

import os
import struct
import unicodedata
from functools import lru_cache
from pathlib import Path

from .util import ASSETS

WINDOWS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
# Family name and files. All but the first come with every Windows 10 and 11, and are used in place, never handed out.
FAMILIES = {
    "siliguri": ("Hind Siliguri", ASSETS / "fonts" / "HindSiliguri-Bold.ttf"),
    "segoe": ("Segoe UI", WINDOWS / "segoeuib.ttf"),
    "nirmala": ("Nirmala UI", WINDOWS / "NirmalaB.ttf", WINDOWS / "Nirmala.ttc"),
    "leelawadee": ("Leelawadee UI", WINDOWS / "LeelaUIb.ttf", WINDOWS / "LeelawUI.ttf"),
    "myanmar": ("Myanmar Text", WINDOWS / "mmrtextb.ttf"),
    "ebrima": ("Ebrima", WINDOWS / "ebrimabd.ttf"),
    "gadugi": ("Gadugi", WINDOWS / "gadugib.ttf"),
    "yahei": ("Microsoft YaHei", WINDOWS / "msyhbd.ttc"),
    "jhenghei": ("Microsoft JhengHei", WINDOWS / "msjhbd.ttc"),
    "yugothic": ("Yu Gothic", WINDOWS / "YuGothB.ttc"),
    "malgun": ("Malgun Gothic", WINDOWS / "malgunbd.ttf"),
}
INVISIBLE = ("Cc", "Cf", "Zs", "Zl", "Zp", "Mn", "Me")


class Font:
    """Just enough of a TrueType or OpenType file: which letters it has and how wide they are."""

    def __init__(self, path: Path, family: str):
        self.path, self.family = path, family
        b = self._b = path.read_bytes()
        start = struct.unpack(">I", b[12:16])[0] if b[:4] == b"ttcf" else 0
        self._tables = {}
        for i in range(struct.unpack(">H", b[start + 4:start + 6])[0]):
            tag, _, at, size = struct.unpack(">4sIII", b[start + 12 + 16 * i:start + 28 + 16 * i])
            self._tables[tag.decode("latin1")] = (at, size)
        self.em = self._u16("head", 18)
        tall = self._u16("OS/2", 74) + self._u16("OS/2", 76)
        self.tall = tall / self.em  # the subtitle renderer counts a font's size over this height, not over its em
        self._advances = self._u16("hhea", 34)
        self._glyphs = self._read_cmap()
        self._b = b[self._tables["hmtx"][0]: sum(self._tables["hmtx"])]

    def _u16(self, table: str, at: int) -> int:
        a = self._tables[table][0] + at
        return struct.unpack(">H", self._b[a:a + 2])[0]

    def _read_cmap(self) -> dict[int, int]:
        b, base = self._b, self._tables["cmap"][0]
        subs = {}
        for i in range(struct.unpack(">H", b[base + 2:base + 4])[0]):
            platform, _, at = struct.unpack(">HHI", b[base + 4 + 8 * i:base + 12 + 8 * i])
            kind = struct.unpack(">H", b[base + at:base + at + 2])[0]
            if platform in (0, 3) and kind in (4, 12):
                subs[kind] = base + at
        out: dict[int, int] = {}
        if 4 in subs:
            at = subs[4]
            n = struct.unpack(">H", b[at + 6:at + 8])[0] // 2
            ends, starts, deltas, offsets = (struct.unpack(f">{n}H", b[p:p + 2 * n]) for p in (at + 14, at + 16 + 2 * n, at + 16 + 4 * n, at + 16 + 6 * n))
            for k in range(n):
                for c in range(starts[k], min(ends[k], 0xFFFE) + 1):
                    if offsets[k]:
                        p = at + 16 + 6 * n + 2 * k + offsets[k] + 2 * (c - starts[k])
                        g = struct.unpack(">H", b[p:p + 2])[0]
                        g = (g + deltas[k]) & 0xFFFF if g else 0
                    else:
                        g = (c + deltas[k]) & 0xFFFF
                    if g:
                        out[c] = g
        if 12 in subs:
            at = subs[12]
            for i in range(struct.unpack(">I", b[at + 12:at + 16])[0]):
                a, z, g = struct.unpack(">III", b[at + 16 + 12 * i:at + 28 + 12 * i])
                out.update({c: g + c - a for c in range(a, z + 1)})
        return out

    def missing(self, text: str) -> set[str]:
        return {c for c in text if ord(c) not in self._glyphs and unicodedata.category(c) not in ("Cc", "Cf", "Zs", "Zl", "Zp")}

    def width(self, text: str) -> float:
        """Width in em. Joined letters are usually a little narrower, so this is on the safe side."""
        total = 0
        for c in text:
            if unicodedata.category(c) in INVISIBLE and c != " ":
                continue
            g = self._glyphs.get(ord(c))
            i = 4 * min(g, self._advances - 1) if g is not None else None
            total += struct.unpack(">H", self._b[i:i + 2])[0] if i is not None else self.em * 0.7
        return total / self.em


@lru_cache(maxsize=None)
def load(name: str) -> Font | None:
    family, *files = FAMILIES[name]
    path = next((p for p in files if p.exists()), None)
    return Font(path, family) if path else None


def pick(text: str, preferred: str) -> Font:
    """The usual font of the language if it has every letter of this text, otherwise the one that misses the fewest."""
    letters = "".join(set(text))
    best, fewest = None, None
    for name in (preferred, *(f for f in FAMILIES if f != preferred)):
        font = load(name)
        if not font:
            continue
        n = len(font.missing(letters))
        if fewest is None or n < fewest:
            best, fewest = font, n
        if not n:
            break
    return best
