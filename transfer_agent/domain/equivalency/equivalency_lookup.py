"""Port of Equivalency/EquivalencyLookup.cs: exact decision reuse (pure code, no AI) and CourseCode.Normalise."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum


def _upper(s: str) -> str:
    """ToUpperInvariant: simple per-character mapping (no 'ß' -> 'SS')."""
    if s.isascii():
        return s.upper()
    out = []
    for c in s:
        u = c.upper()
        out.append(u if len(u) == 1 else c)
    return "".join(out)


def format_credits(value: Decimal | None) -> str:
    """C# decimal format "0.##" (null -> empty)."""
    if value is None:
        return ""
    s = format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    if s in ("", "-0", "-"):
        s = "0"
    return s


@dataclass(frozen=True, slots=True)
class OfficialEquivalency:
    equivalency_id: int
    institution_id: str
    code_normalised: str
    credits: Decimal | None
    bu_course: str
    bu_credits: Decimal | None
    scope: str                 # reusable | one-time
    status: str                # active | revoked
    valid_from: date | None
    valid_to: date | None
    approved_by: str | None
    approved_at: datetime | None


@dataclass(frozen=True, slots=True)
class SuggestedEquivalency:
    institution_id: str
    code: str
    bu_course: str
    match_level: str | None
    notes: str | None


class LookupKind(Enum):
    Matched = 0
    NearMiss = 1
    Hint = 2
    NONE = 3


@dataclass(frozen=True, slots=True)
class LookupResult:
    kind: LookupKind
    official: OfficialEquivalency | None
    suggestions: list[SuggestedEquivalency]
    reason: str

    @property
    def applied(self) -> bool:
        return self.kind == LookupKind.Matched


_LETTER_THEN_DIGIT = re.compile(r"([A-Z])(\d)")
_DIGIT_THEN_LETTER = re.compile(r"(\d)([A-Z])")
_NOT_ALNUM = re.compile(r"[^A-Z0-9]+")


def normalise(code: str | None) -> str:
    """"math  151", "MATH151" and "Math-151" are one course; "CSCI-UA 202" -> "CSCI UA 202"."""
    if code is None or code.strip() == "":
        return ""
    spaced = _DIGIT_THEN_LETTER.sub(r"\1 \2", _LETTER_THEN_DIGIT.sub(r"\1 \2", _upper(code)))
    return " ".join(p for p in _NOT_ALNUM.sub(" ", spaced).split(" ") if p)


class CourseCode:
    normalise = staticmethod(normalise)


def _sort_time(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.min
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _in_window(o: OfficialEquivalency, today: date) -> bool:
    return (o.valid_from is None or o.valid_from <= today) and (o.valid_to is None or o.valid_to >= today)


def lookup(official: list[OfficialEquivalency], suggested: list[SuggestedEquivalency], institution_id: str,
           code: str | None, credits: Decimal | None, today: date) -> LookupResult:
    normalised = normalise(code)
    if len(normalised) == 0:
        return LookupResult(LookupKind.NONE, None, [], "The course has no code, so no earlier decision can be looked up.")

    same_course = [o for o in official if o.institution_id == institution_id and o.code_normalised == normalised]

    # Usable: approved and not revoked, reusable, and inside its validity window.
    usable = [o for o in same_course if o.status == "active" and o.scope == "reusable" and _in_window(o, today)]
    exacts = sorted((o for o in usable if o.credits == credits), key=lambda o: (_sort_time(o.approved_at), o.equivalency_id), reverse=True)
    if exacts:
        exact = exacts[0]
        return LookupResult(LookupKind.Matched, exact, [],
                            f"BU already approved {normalised} ({format_credits(credits)} credits) as {exact.bu_course}; that decision is applied.")

    hints = [s for s in suggested if s.institution_id == institution_id and normalise(s.code) == normalised]

    # The same code with different credits is not the same course: shown, never applied.
    nears = sorted(usable, key=lambda o: _sort_time(o.approved_at), reverse=True)
    if nears:
        near = nears[0]
        return LookupResult(LookupKind.NearMiss, near, hints,
                            f"BU approved {normalised} as {near.bu_course} for {format_credits(near.credits)} credits, but this transcript shows {format_credits(credits)}, so the decision is not applied automatically.")

    if hints:
        distinct = list(dict.fromkeys(h.bu_course for h in hints))
        return LookupResult(LookupKind.Hint, None, hints,
                            f"No approved decision for {normalised}; the workbook suggests {', '.join(distinct)} as a starting point for the evaluator.")

    return LookupResult(LookupKind.NONE, None, [], f"Nothing is known about {normalised} at this school yet, so a syllabus is needed.")


class EquivalencyLookup:
    lookup = staticmethod(lookup)
