"""Turns a name chosen by a stranger into one that is safe to use on our disk: no folders, no traversal, no device names."""
from __future__ import annotations

import unicodedata

_MAX_LENGTH = 100

_RESERVED_WINDOWS_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
})

# <>:"|?* plus the right-to-left override and the left/right marks.
_BAD = frozenset('<>:"|?*‮‎‏')


def _get_extension(name: str) -> str:
    i = name.rfind(".")
    return "" if i < 0 or i == len(name) - 1 else name[i:]


def clean(name: str | None) -> str:
    # Keep only the last path segment, whichever slash style was used.
    leaf = (name or "").replace("\\", "/").split("/")[-1]

    chars = ["_" if (unicodedata.category(c) == "Cc" or c in _BAD) else c for c in leaf]
    cleaned = "".join(chars).strip().strip(". ")
    if len(cleaned) == 0:
        return "file"

    ext = _get_extension(cleaned)
    stem = cleaned[:len(cleaned) - len(ext)]
    if stem.upper() in _RESERVED_WINDOWS_NAMES:
        stem = "_" + stem

    if len(stem) + len(ext) > _MAX_LENGTH:
        stem = stem[:max(1, _MAX_LENGTH - len(ext))]
    return stem + ext
