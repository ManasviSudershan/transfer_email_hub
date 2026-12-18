"""Port of Equivalency/BuSyllabusInfo.cs."""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from transfer_agent.domain.equivalency.equivalency_lookup import _upper, normalise


@dataclass(frozen=True, slots=True)
class BuSyllabusHeader:
    code: str | None
    title: str | None
    term: str | None
    units: Decimal | None
    version: str | None


_FILE_NAME = re.compile(r"^([A-Za-z]{2,4})[_\- ]([A-Za-z]{2,5})[_\- ](\d{2,4}[A-Za-z]?)(?:[_\- ].*)?$")
_TITLE_LINE = re.compile(r"^\s*([A-Z]{2,4}\s+[A-Z]{2,5}\s+\d{2,4}[A-Z]?)\s*:\s*(.+?)\s*$", re.MULTILINE)
_TERM_LINE = re.compile(r"Course Syllabus\s+(.+?)\s+(\d+(?:\.\d+)?)\s+Units?", re.IGNORECASE)
_VERSION_LINE = re.compile(r"Version\s+(\d+(?:\.\d+)*)", re.IGNORECASE)
_TRIM_SEPARATORS = re.compile(r"^[\W_]+|[\W_]+$")


def file_name_without_extension(path: str) -> str:
    """Path.GetFileNameWithoutExtension (both separators)."""
    name = path[max(path.rfind("/"), path.rfind("\\")) + 1:]
    i = name.rfind(".")
    return name if i < 0 else name[:i]


def code_from_file_name(file_name: str) -> str | None:
    """"CAS_CS_112_Syllabus.pdf" -> "CAS CS 112"; None when the name does not follow the pattern."""
    m = _FILE_NAME.match(file_name_without_extension(file_name.strip()))
    return f"{_upper(m.group(1))} {_upper(m.group(2))} {m.group(3)}" if m else None


def _tidy(s: str) -> str | None:
    t = _TRIM_SEPARATORS.sub("", s)
    return t if len(t) > 0 else None


def parse_header(text: str) -> BuSyllabusHeader:
    head = text[:3000] if len(text) > 3000 else text
    code = _TITLE_LINE.search(head)
    info = _TERM_LINE.search(head)
    version = _VERSION_LINE.search(head)
    units: Decimal | None = None
    if info:
        try:
            units = Decimal(info.group(2))
        except InvalidOperation:
            units = None
    return BuSyllabusHeader(
        normalise(code.group(1)) if code else None,
        code.group(2).strip() if code else None,
        _tidy(info.group(1)) if info else None,
        units,
        version.group(1) if version else None)


class BuSyllabusInfo:
    code_from_file_name = staticmethod(code_from_file_name)
    parse_header = staticmethod(parse_header)
