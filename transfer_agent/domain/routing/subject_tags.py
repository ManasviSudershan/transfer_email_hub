"""Case tag [BU-TC-2026-0042] is added to every subject we send; decision tag [DEC-...] marks an evaluator reply."""
from __future__ import annotations

import re

_CASE = re.compile(r"\[(BU-TC-\d{4}-\d{4})\]", re.IGNORECASE)
_DECISION = re.compile(r"\[(DEC-[A-Za-z0-9_.\-]+)\]", re.IGNORECASE)


def find_case_id(subject: str) -> str | None:
    m = _CASE.search(subject)
    return m.group(1).upper() if m else None


def find_decision_token(subject: str) -> str | None:
    m = _DECISION.search(subject)
    return m.group(1) if m else None
