"""Port of Formats/FormatMatcher.cs: fingerprinting, sanitising what the model reports about a template, recognising a known format."""
from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass, replace
from typing import Iterable

from transfer_agent.domain.formats.format_signature import FormatHints, FormatSignature, FormatStatus, StoredFormat

MAX_HEADERS = 15
MIN_HEADERS = 3
MAX_LABEL_LENGTH = 40
MAX_FREE_TEXT_LENGTH = 120
MIN_HEADER_MATCH = 0.8

# Letters, digits, spaces and light punctuation only (no quotes, brackets, angle brackets or braces).
_ALLOWED_PUNCT = frozenset(" .#%/&()-:,")


@dataclass(frozen=True, slots=True)
class SanitizedSignature:
    signature: FormatSignature | None
    issues: list[str]


def _is_ws(c: str) -> bool:
    return c.isspace() and c not in "\x1c\x1d\x1e\x1f"


def _lower_char(c: str) -> str:
    l = c.lower()
    return l if len(l) == 1 else c


def normalize(s: str | None) -> str:
    if s is None or s.strip() == "":
        return ""
    out: list[str] = []
    space = False
    for ch in s:
        c = "-" if ch in "–—−" else ch
        if _is_ws(c):
            space = True
            continue
        if space and out:
            out.append(" ")
        space = False
        out.append(_lower_char(c))
    return "".join(out)


def _plain(s: str, max_len: int) -> bool:
    if len(s) > max_len or len(s) == 0:
        return False
    for c in s:
        if c in _ALLOWED_PUNCT:
            continue
        cat = unicodedata.category(c)
        if cat[0] == "L" or cat[0] == "N":
            continue
        return False
    return True


def _clip(s: str) -> str:
    return s if len(s) <= 30 else s[:30] + "..."


def fingerprint(institution: str, s: FormatSignature) -> str:
    parts = [normalize(institution), "|".join(sorted(normalize(h) for h in s.column_headers)), normalize(s.credit_label)]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest().lower()


def sanitize(raw: FormatSignature | None, institution: str, document_text: str) -> SanitizedSignature:
    issues: list[str] = []
    if raw is None:
        return SanitizedSignature(None, ["the model returned no format description"])

    text = normalize(document_text)
    if institution is None or institution.strip() == "" or normalize(institution) not in text:
        return SanitizedSignature(None, ["the institution name does not appear in the document"])

    headers: list[str] = []
    for h in (((x or "").strip()) for x in raw.column_headers):
        if len(h) == 0:
            continue
        if len(headers) >= MAX_HEADERS:
            issues.append(f"more than {MAX_HEADERS} headings; the rest were ignored")
            break
        if not _plain(h, MAX_LABEL_LENGTH):
            issues.append(f'heading "{_clip(h)}" was dropped (too long or has unusual characters)')
            continue
        if normalize(h) not in text:
            issues.append(f'heading "{h}" was dropped (not printed in the document)')
            continue
        if any(normalize(x) == normalize(h) for x in headers):
            continue
        headers.append(h)
    if len(headers) < MIN_HEADERS:
        issues.append(f"only {len(headers)} usable headings; at least {MIN_HEADERS} are needed to recognise a template")
        return SanitizedSignature(None, issues)

    def grounded(value: str | None, what: str) -> str | None:
        if value is None or value.strip() == "":
            return None
        if not _plain(value.strip(), MAX_LABEL_LENGTH):
            issues.append(f"{what} was dropped (too long or has unusual characters)")
            return None
        if normalize(value) not in text:
            issues.append(f'{what} "{value}" was dropped (not printed in the document)')
            return None
        return value.strip()

    def described(value: str | None, what: str, max_len: int) -> str | None:
        if value is None or value.strip() == "":
            return None
        if not _plain(value.strip(), max_len):
            issues.append(f"{what} was dropped (too long or has unusual characters)")
            return None
        return value.strip()

    signature = FormatSignature(
        headers,
        grounded(raw.credit_label, "credit label"),
        grounded(raw.term_style, "term example"),
        described(raw.grade_style, "grade style", MAX_FREE_TEXT_LENGTH),
        max(1, min(3, raw.page_columns)),
        raw.multi_page,
        described(raw.notes, "notes", MAX_FREE_TEXT_LENGTH))
    return SanitizedSignature(signature, issues)


def match(known: Iterable[StoredFormat], document_text: str) -> StoredFormat | None:
    """A format is recognised when its institution name is printed in the text and at least 80% of its headings are too."""
    text = normalize(document_text)
    best: StoredFormat | None = None
    best_score = 0.0
    for f in known:
        if f.status == FormatStatus.RETIRED:
            continue
        if normalize(f.institution_name) not in text:
            continue
        headers = f.signature.column_headers
        if len(headers) < MIN_HEADERS:
            continue
        share = sum(1 for h in headers if normalize(h) in text) / float(len(headers))
        if share < MIN_HEADER_MATCH:
            continue
        score = share + len(headers) / 1000.0   # among equals, the more detailed template wins
        if score > best_score:
            best, best_score = f, score
    return best


def to_hints(f: StoredFormat | None) -> FormatHints | None:
    if f is None:
        return None
    return FormatHints(f.institution_name, f.calendar if f.verified else None, f.signature.column_headers,
                       f.signature.credit_label, f.signature.term_style, f.signature.grade_style, f.signature.notes)


def effective_calendar(parsed_calendar: str, matched: StoredFormat | None) -> str:
    """The document's own calendar wins; a remembered one fills in only when the document is silent AND the format is verified."""
    if parsed_calendar.upper() != "UNKNOWN":
        return parsed_calendar
    if matched is not None and matched.verified and matched.calendar is not None and len(matched.calendar) > 0:
        return matched.calendar
    return "unknown"


class FormatMatcher:
    MAX_HEADERS = MAX_HEADERS
    MIN_HEADERS = MIN_HEADERS
    MAX_LABEL_LENGTH = MAX_LABEL_LENGTH
    MAX_FREE_TEXT_LENGTH = MAX_FREE_TEXT_LENGTH
    MIN_HEADER_MATCH = MIN_HEADER_MATCH
    normalize = staticmethod(normalize)
    fingerprint = staticmethod(fingerprint)
    sanitize = staticmethod(sanitize)
    match = staticmethod(match)
    to_hints = staticmethod(to_hints)
    effective_calendar = staticmethod(effective_calendar)
