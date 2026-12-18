"""Small helpers shared by the stage modules (title casing, compact JSON, number formats) that keep the .NET output format."""
from __future__ import annotations

import dataclasses
import json
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import Any


def to_title_case(text: str) -> str:
    """Like .NET TextInfo.ToTitleCase on an already lower-cased string: the first letter of every word is upper-cased.
    A word ends at white space or punctuation, except an apostrophe, which stays inside the word."""
    out: list[str] = []
    at_start = True
    for ch in text:
        if ch in "'’":
            out.append(ch)
            at_start = False
            continue
        if ch.isalpha():
            out.append(ch.upper() if at_start else ch)
            at_start = False
        elif ch.isdigit() or unicodedata.category(ch).startswith("M"):
            out.append(ch)
            at_start = False
        else:
            out.append(ch)
            at_start = True
    return "".join(out)


def _plain(value: Any) -> Any:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_plain(v) for v in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


class _Encoder(json.JSONEncoder):
    def default(self, o: Any) -> Any:  # pragma: no cover - only Decimal and similar reach here
        if isinstance(o, Decimal):
            return float(o)
        return str(o)


def to_json(value: Any) -> str:
    """Compact JSON like System.Text.Json (dataclass fields are already snake_case; enums become their numbers).
    A Decimal keeps its scale (3.00 stays 3.00), as a .NET decimal does."""
    text = json.dumps(_plain(_decimals_marked(value)), separators=(",", ":"), cls=_Encoder)
    return _restore_decimals(text)


# Decimals are written through unique string markers so their scale survives json.dumps.
_MARK = "\u0001DEC:"


def _decimals_marked(value: Any) -> Any:
    if isinstance(value, Decimal):
        return f"{_MARK}{value}\u0002"
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _decimals_marked(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {k: _decimals_marked(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_decimals_marked(v) for v in value]
    return value


def _restore_decimals(text: str) -> str:
    import re

    return re.sub(r'"\\u0001DEC:([^"\\]*)\\u0002"', lambda m: m.group(1), text)


def format_fixed(value: Decimal, places: int) -> str:
    """Decimal.ToString("0.00")-style formatting: rounds half away from zero."""
    q = Decimal(1).scaleb(-places)
    return str(value.quantize(q, rounding=ROUND_HALF_UP)) if places > 0 else str(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def format_up_to_two(value: Decimal) -> str:
    """The .NET "0.##" format."""
    s = format_fixed(value, 2)
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def format_float_places(value: float, places: int) -> str:
    """double.ToString("0") / ("0.0"): round half away from zero on the exact value."""
    return format_fixed(Decimal(value), places)


def split_spaces(text: str | None) -> list[str]:
    """string.Split(' ', RemoveEmptyEntries)"""
    return [p for p in (text or "").split(" ") if p]
