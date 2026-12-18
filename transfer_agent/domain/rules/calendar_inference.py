"""Infers semester calendars from term names when the document is silent.

Many transcripts never say "semester" or "quarter". When the document is silent and no staff-verified format exists,
the terms themselves are strong evidence: a school that prints Fall AND Spring terms but never a Winter term, a quarter
or trimester number, is on semesters. Anything less clear stays "unknown" (a person decides), so this never guesses on
thin evidence. The result is always disclosed to the evaluator as an assumption.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import Decimal

_SEASON = re.compile(r"\b(fall|autumn|spring|summer|winter)\b|\b(fa|sp|su|wi)\s?-?\d{2}\b", re.IGNORECASE)
_NOT_SEMESTER = re.compile(r"quarter|trimester|\bq[1-4]\b|\b(term|trimester)\s*[1-3]\b|\bwinter\b|\bwi\s?-?\d{2}\b", re.IGNORECASE)

MIN_TERMS = 3
MAX_CREDITS = Decimal(6)


def infer(terms: Iterable[str | None], credits: Iterable[Decimal | None]) -> tuple[str | None, str]:
    """Returns (calendar or None, reason). The reason is empty when nothing was inferred."""
    distinct = list(dict.fromkeys(t.strip().lower() for t in terms if t is not None and t.strip() != ""))
    if len(distinct) < MIN_TERMS:
        return None, ""
    if any(_NOT_SEMESTER.search(t) for t in distinct):
        return None, ""

    seasons = {
        (m.group(1) if m.group(1) is not None else m.group(2)).lower()[:2]
        for t in distinct for m in _SEASON.finditer(t)
    }
    if not ("fa" in seasons or "au" in seasons) or "sp" not in seasons:
        return None, ""
    if any(c is not None and (c > MAX_CREDITS or c <= 0) for c in credits):
        return None, ""

    reason = (f"The transcript does not say whether its credits are semester or quarter. Its {len(distinct)} terms are Fall and Spring"
              + (" (with Summer)" if "su" in seasons else "")
              + " with no Winter term or quarter numbering, so semester credits are assumed (staff can correct this).")
    return "semester", reason
