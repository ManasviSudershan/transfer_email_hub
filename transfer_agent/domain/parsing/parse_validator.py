"""Port of Parsing/ParseValidator.cs: checks every extracted value against the text the model was given. Pure code, no AI."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Callable

from transfer_agent.domain.parsing.parsed_transcript import ParsedCourse, ParsedTranscript

DEFAULT_THRESHOLD = 0.8
# Credit systems differ (US 3-5, UK module 10-30, ECTS 3-30), so the bound is generous and relative to the document's own courses.
MAX_PLAUSIBLE_CREDITS = Decimal(60)
MAX_TIMES_THE_MEDIAN = Decimal(5)


class FlagSeverity(Enum):
    Info = 0
    Review = 1


@dataclass(frozen=True, slots=True)
class ParseFlag:
    """scope is "document" or "course 3" (1-based); field is the thing that is doubtful."""
    scope: str
    course_index: int | None
    field: str
    reason: str
    severity: FlagSeverity
    value: str | None


@dataclass(frozen=True, slots=True)
class ParseReport:
    flags: list[ParseFlag]

    @property
    def needs_review(self) -> bool:
        """Any Review flag sends the case to a person (rule R8). Info flags are only recorded."""
        return any(f.severity == FlagSeverity.Review for f in self.flags)

    @property
    def review_flags(self) -> list[ParseFlag]:
        return [f for f in self.flags if f.severity == FlagSeverity.Review]


_ALLOWED_GRADE_PUNCT = frozenset("0123456789+-./,% ")
_TRIM = ".,;:()"
_ATTEMPTED = re.compile(r"attempted\s*[:=]?\s*(\d+(?:\.\d+)?)", re.IGNORECASE)
_TRANSFER_GRADES = frozenset(["T", "TR", "TC", "TRF", "EX", "CR", "AP"])
_NUMBER = re.compile(r"([+-]?)([0-9][0-9,]*)?(?:\.([0-9]*))?([+-]?)")


def _grade_shape(s: str) -> bool:
    """^[\\p{L}0-9+\\-./,% ]{1,15}$"""
    if not (1 <= len(s) <= 15):
        return False
    return all(c in _ALLOWED_GRADE_PUNCT or unicodedata.category(c)[0] == "L" for c in s)


def _try_number(s: str) -> Decimal | None:
    """decimal.TryParse(s, NumberStyles.Number, InvariantCulture)."""
    s = s.strip()
    m = _NUMBER.fullmatch(s)
    if not m:
        return None
    lead, ints, frac, trail = m.groups()
    if lead and trail:
        return None
    if not ints and not frac:
        return None
    digits = (ints or "").replace(",", "") or "0"
    value = Decimal(digits + ("." + frac if frac else ""))
    return -value if (lead == "-" or trail == "-") else value


def _is_ws(c: str) -> bool:
    return c.isspace() and c not in "\x1c\x1d\x1e\x1f"


def _normalize(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    out: list[str] = []
    space = False
    for ch in s:
        if ch in "–—−":
            c = "-"
        elif ch in "‘’":
            c = "'"
        elif ch in "“”":
            c = '"'
        else:
            c = ch
        if _is_ws(c):
            space = True
            continue
        if space and out:
            out.append(" ")
        space = False
        l = c.lower()
        out.append(l if len(l) == 1 else c)
    return "".join(out)


def _tokens(s: str) -> list[str]:
    return [t for t in re.split(r"[ \t\r]+", s) if t]


def _is_letter_or_digit(c: str) -> bool:
    cat = unicodedata.category(c)
    return cat[0] == "L" or cat == "Nd"


class _SourceText:
    """The document text, normalised once, with the lookups the checks need."""

    def __init__(self, raw: str) -> None:
        self._flat = _normalize(raw)
        self._lines = [t for t in (_tokens(l) for l in raw.split("\n")) if len(t) > 0]
        self._rows = [(_normalize(" ".join(l)), [_normalize(t) for t in l]) for l in self._lines]
        self._tokens = {_normalize(t) for l in self._lines for t in l}
        self._words = {w.strip(_TRIM) for w in self._tokens}
        self._numbers: list[Decimal] = []
        for token in self._tokens:
            d = _try_number(token.strip(_TRIM))
            if d is not None:
                self._numbers.append(d)

    def contains(self, value: str) -> bool:
        return _normalize(value) in self._flat

    def contains_all_words(self, value: str) -> bool:
        """"Lee, Jordan A." is grounded when every word of it is in the text, in any order."""
        return all(_normalize(w) in self._flat for w in (w.strip(".,") for w in _tokens(value)) if len(w) > 0)

    def contains_code(self, value: str) -> bool:
        """Some documents print "CS 12" as two columns ("CS   12"), so the parts only need to follow each other on one line."""
        parts = _tokens(value)
        return len(parts) > 0 and any(self._in_order(line, parts) for line in self._lines)

    def contains_wrapped(self, value: str) -> bool:
        """Grounded when each word is a whole word somewhere in the document (word by word, so an invented word is still caught)."""
        words = [w for w in (_normalize(w).strip(_TRIM) for w in _tokens(value)) if len(w) > 0 and any(_is_letter_or_digit(c) for c in w)]
        return len(words) >= 2 and all(w in self._words for w in words)

    def contains_token(self, value: str) -> bool:
        return _normalize(value) in self._tokens

    def rows(self, anchor: str) -> list[list[str]]:
        """The tokens of every line that holds the anchor text (a course title)."""
        needle = _normalize(anchor)
        return [toks for flat, toks in self._rows if needle in flat]

    @staticmethod
    def row_has_token(row: list[str], value: str) -> bool:
        return _normalize(value) in row

    @staticmethod
    def row_has_number(row: list[str], value: Decimal) -> bool:
        for t in row:
            d = _try_number(t.strip(_TRIM))
            if d is not None and d == value:
                return True
        return False

    def contains_number(self, value: Decimal) -> bool:
        return value in self._numbers

    @staticmethod
    def _in_order(line: list[str], parts: list[str]) -> bool:
        at = -1
        for part in parts:
            found = -1
            for i in range(at + 1, len(line)):
                if line[i].upper() == part.upper():
                    found = i
                    break
            if found < 0:
                return False
            at = found
        return True


def _check_text(field: str, value: str | None, confidence: float, in_source: Callable[[str], bool],
                flag: Callable[..., None], threshold: float, required: bool) -> None:
    if value is None or value.strip() == "":
        flag(field, "not found on the document", FlagSeverity.Review if required else FlagSeverity.Info, None)
        return
    if not in_source(value):
        flag(field, "this text does not appear in the document", FlagSeverity.Review, value)
    if confidence < threshold:
        flag(field, f"model confidence {confidence:.2f} is below {threshold:.2f}", FlagSeverity.Review, value)


def _transferred(c: ParsedCourse) -> bool:
    return c.source in ("transfer", "exam") or (c.grade is not None and c.grade.strip().upper() in _TRANSFER_GRADES)


def _check_totals(t: ParsedTranscript, source_text: str, flags: list[ParseFlag]) -> None:
    """The credits we extracted must add up to what the document says it attempted."""
    printed = [Decimal(m.group(1)) for m in _ATTEMPTED.finditer(source_text)]
    if len(printed) == 0 or len(t.courses) == 0:
        return

    with_transfer = sum((c.credits for c in t.courses if c.credits is not None), Decimal(0))
    without_transfer = sum((c.credits for c in t.courses if c.credits is not None and not _transferred(c)), Decimal(0))
    mx = max(printed)
    total = sum(printed, Decimal(0))

    def adds(s: Decimal) -> bool:
        return s == mx or s == total - mx or s == total

    matches = adds(with_transfer) or adds(without_transfer)
    extracted = without_transfer if (without_transfer != with_transfer and adds(without_transfer)) else with_transfer
    if not matches:
        distinct = list(dict.fromkeys(printed))
        flags.append(ParseFlag("document", None, "credit_totals",
                               f"the extracted credits add up to {extracted}, but the document's own totals say {' / '.join(str(p) for p in distinct)}",
                               FlagSeverity.Review, str(extracted)))


def validate(t: ParsedTranscript, source_text: str, threshold: float = DEFAULT_THRESHOLD) -> ParseReport:
    flags: list[ParseFlag] = []
    text = _SourceText(source_text)

    def doc(field: str, reason: str, severity: FlagSeverity, value: str | None = None) -> None:
        flags.append(ParseFlag("document", None, field, reason, severity, value))

    if t.document_type.upper() != "TRANSCRIPT":
        doc("document_type", f"the document looks like a {t.document_type}, not a transcript", FlagSeverity.Review, t.document_type)
    elif t.document_type_confidence < threshold:
        doc("document_type", f"confidence {t.document_type_confidence:.2f} that this is a transcript is below {threshold:.2f}", FlagSeverity.Review)

    _check_text("institution", t.institution, t.institution_confidence, text.contains, doc, threshold, True)
    _check_text("student_name", t.student_name, t.student_name_confidence, text.contains_all_words, doc, threshold, True)
    if t.calendar.upper() == "UNKNOWN":
        doc("calendar", "the document does not say whether credits are semester or quarter", FlagSeverity.Info)
    elif t.calendar_confidence < threshold:
        doc("calendar", f"confidence {t.calendar_confidence:.2f} in the calendar type is below {threshold:.2f}", FlagSeverity.Review, t.calendar)

    if len(t.courses) == 0:
        doc("courses", "no courses were found", FlagSeverity.Review)

    positive = sorted(c.credits for c in t.courses if c.credits is not None and c.credits > 0)
    median: Decimal | None = positive[len(positive) // 2] if len(positive) >= 4 else None

    for i, c in enumerate(t.courses):
        n = i + 1

        def course(field: str, reason: str, severity: FlagSeverity, value: str | None = None, _n: int = n) -> None:
            flags.append(ParseFlag(f"course {_n}", _n, field, reason, severity, value))

        # The row the title sits on. Grade and credits must be on that row. The same course can be printed in two terms,
        # so every line that holds the title is a candidate row.
        rows = [] if (c.title is None or c.title.strip() == "") else text.rows(c.title)
        row = rows[0] if rows else None

        def on_a_row(test: Callable[[list[str]], bool], _rows: list[list[str]] = rows) -> bool:
            return any(test(r) for r in _rows)

        _check_text("code", c.code, c.confidence.code, text.contains_code, course, threshold, True)
        _check_text("title", c.title, c.confidence.title, lambda v: text.contains(v) or text.contains_wrapped(v), course, threshold, True)
        _check_text("grade", c.grade, c.confidence.grade,
                    lambda v, _row=row: text.contains_token(v) if _row is None else on_a_row(lambda r: _SourceText.row_has_token(r, v)),
                    course, threshold, False)
        _check_text("term", c.term, c.confidence.term, text.contains, course, threshold, False)
        # Letters, digits and + - . , % / cover letter, percentage, 10-point and pass/fail scales.
        if c.grade is not None and c.grade.strip() != "" and not _grade_shape(c.grade.strip()):
            course("grade", "the grade contains characters that are not part of any grading scale (smudged or garbled?)", FlagSeverity.Review, c.grade)

        if (c.result is not None and c.result.strip() != "" and c.result.strip().lower() not in ("repeated", "excluded")
                and row is not None and not on_a_row(lambda r: _SourceText.row_has_token(r, c.result))):
            course("result", "this result word is not on the same row as the course title", FlagSeverity.Review, c.result)
        if c.credits_earned is not None and row is not None and not on_a_row(lambda r: _SourceText.row_has_number(r, c.credits_earned)):
            course("credits_earned", "this number is not on the same row as the course title", FlagSeverity.Review, str(c.credits_earned))
        if c.credits is None:
            course("credits", "not found on the document", FlagSeverity.Review)
        else:
            if c.credits <= 0 or c.credits > MAX_PLAUSIBLE_CREDITS:
                course("credits", f"{c.credits} credits is outside the plausible range (0 to {MAX_PLAUSIBLE_CREDITS})", FlagSeverity.Review, str(c.credits))
            elif median is not None and c.credits > median * MAX_TIMES_THE_MEDIAN:
                course("credits", f"{c.credits} credits is more than {MAX_TIMES_THE_MEDIAN}x the typical {median} on this document", FlagSeverity.Review, str(c.credits))
            elif not (text.contains_number(c.credits) if row is None else on_a_row(lambda r: _SourceText.row_has_number(r, c.credits))):
                course("credits", "this number does not appear in the document" if row is None else "this number is not on the same row as the course title",
                       FlagSeverity.Review, str(c.credits))
            if c.confidence.credits < threshold:
                course("credits", f"model confidence {c.confidence.credits:.2f} is below {threshold:.2f}", FlagSeverity.Review, str(c.credits))

    _check_totals(t, source_text, flags)

    # The same code in the same term twice is odd but possible: record it, do not block.
    groups: dict[tuple[str, str], list[int]] = {}
    for i, c in enumerate(t.courses):
        if c.code is not None:
            groups.setdefault((_normalize(c.code), _normalize(c.term or "")), []).append(i + 1)
    for (code, _term), rows_ in groups.items():
        if len(rows_) > 1:
            flags.append(ParseFlag("document", None, "courses",
                                   f"{code} appears {len(rows_)} times in the same term (rows {', '.join(str(r) for r in rows_)})", FlagSeverity.Info, None))

    return ParseReport(flags)


class ParseValidator:
    DEFAULT_THRESHOLD = DEFAULT_THRESHOLD
    MAX_PLAUSIBLE_CREDITS = MAX_PLAUSIBLE_CREDITS
    MAX_TIMES_THE_MEDIAN = MAX_TIMES_THE_MEDIAN
    validate = staticmethod(validate)
