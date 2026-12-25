"""Encrypts keys with Windows' own data protection (DPAPI), tied to this Windows user."""
from __future__ import annotations

import base64
import sys

PREFIX = "dpapi:"


def _crypt(data: bytes, encrypt: bool) -> bytes | None:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if encrypt else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):  # never show a window
        return None
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(out.data, ctypes.c_void_p))


def protect(value: str) -> str:
    if sys.platform != "win32":
        return value
    sealed = _crypt(value.encode("utf-8"), True)
    if sealed is None:
        raise OSError("Windows could not encrypt the key.")
    return PREFIX + base64.b64encode(sealed).decode("ascii")


def unprotect(value: str) -> str | None:
    """The original text, or None if this Windows user cannot open it."""
    if not value.startswith(PREFIX):
        return value
    if sys.platform != "win32":
        return None
    try:
        plain = _crypt(base64.b64decode(value[len(PREFIX):]), False)
    except ValueError:
        return None
    return plain.decode("utf-8") if plain is not None else None
