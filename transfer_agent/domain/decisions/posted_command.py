"""Task 7.3: Credit Evaluation staff close a case by replying "POSTED BU-TC-2026-0042" (one line per case).

Only the staff's own words count: quoted text of the posting email, which contains the same example line, is ignored.
"""
from __future__ import annotations

import re

from transfer_agent.domain.decisions import reply_parser

_LINE = re.compile(r"(?:^|\s)POSTED\s+(BU-TC-\d{4}-\d{4})\b", re.IGNORECASE | re.MULTILINE)


def parse(body: str | None, subject: str | None) -> list[str]:
    ids: list[str] = []
    for text in (reply_parser.own_text(body), subject or ""):
        for m in _LINE.finditer(text):
            ids.append(m.group(1).upper())
    return list(dict.fromkeys(ids))


def has(body: str | None, subject: str | None) -> bool:
    return len(parse(body, subject)) > 0
