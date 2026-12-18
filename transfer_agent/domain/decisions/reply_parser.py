"""Task 6.3: reads an evaluator's reply.

Regex first: one line per course, "C<n>: APPROVE <BU course>", "C<n>: ELECTIVE <credits>", "C<n>: DENY reason: ...",
"C<n>: INFO <question>", plus a bare CONFIRM. Nothing is ever decided from a parse alone: the decisions are read back and
only a CONFIRM makes them final.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from transfer_agent.domain.rules.credit_conversion import format_credits, try_parse_decimal


class DecisionAction(Enum):
    Approve = 0
    Elective = 1
    Deny = 2
    Info = 3


@dataclass(frozen=True, slots=True)
class ReplyLine:
    """One line of an evaluator's reply, as written: "C2: APPROVE CAS CS 112"."""

    item_no: int
    action: DecisionAction
    argument: str
    raw: str


@dataclass(frozen=True, slots=True)
class ProposedDecision:
    """What the evaluator decided for one course, after checking it against the packet and the BU catalogue."""

    item_no: int
    action: DecisionAction
    bu_course: str | None
    credits: Decimal | None
    text: str | None


@dataclass(frozen=True, slots=True)
class ParsedReply:
    lines: list[ReplyLine]
    unreadable: list[str]
    is_confirm: bool


@dataclass(frozen=True, slots=True)
class PacketItemInfo:
    item_no: int
    code: str
    title: str | None
    bu_credits: Decimal | None


@dataclass(frozen=True, slots=True)
class DecisionCheck:
    decisions: list[ProposedDecision]
    errors: list[str]


# A catalogue entry is a tuple (code, credits, bu_only).
CatalogEntry = tuple[str, "Decimal | None", bool]

_DECISION_LINE = re.compile(
    r"^\s*[\-\*•]?\s*C\s?(\d{1,2})\s*[:\-\.\)]\s*(APPROVED?|ELECTIVE|DEN(?:Y|IED)|NO CREDIT|INFO)\b\s*[:\-]?\s*(.*)$", re.IGNORECASE)
_LOOKS_LIKE_ITEM = re.compile(r"^\s*[\-\*•]?\s*C\s?\d{1,2}\s*[:\-\.\)]", re.IGNORECASE)
_CONFIRM_WORD = re.compile(r"^\s*(?:yes[,.]?\s*)?confirm(?:ed)?\b", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_CUTOFF = re.compile(r"^(On .+ wrote:|-{2,}\s*(Original Message|Forwarded message)|From:\s.+|_{5,})", re.IGNORECASE)

_LETTER_THEN_DIGIT = re.compile(r"([A-Z])(\d)")
_DIGIT_THEN_LETTER = re.compile(r"(\d)([A-Z])")
_NOT_ALNUM = re.compile(r"[^A-Z0-9]+")


def normalise_course_code(code: str | None) -> str:
    """"math  151", "MATH151" and "Math-151" are one course; "CSCI-UA 202" -> "CSCI UA 202" (the C# CourseCode.Normalise)."""
    if code is None or code.strip() == "":
        return ""
    spaced = _DIGIT_THEN_LETTER.sub(r"\1 \2", _LETTER_THEN_DIGIT.sub(r"\1 \2", code.upper()))
    return " ".join(p for p in _NOT_ALNUM.sub(" ", spaced).split(" ") if p != "")


def own_text(body: str | None) -> str:
    """The evaluator's own words only: quoted text of the packet (lines starting with ">", and everything below
    "On ... wrote:" or a forwarded header) is dropped."""
    if body is None or body.strip() == "":
        return ""
    kept: list[str] = []
    for raw in body.replace("\r", "").split("\n"):
        line = raw.rstrip()
        if _CUTOFF.search(line):
            break
        if line.lstrip().startswith(">"):
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def parse(body: str | None) -> ParsedReply:
    own = own_text(body)
    lines: list[ReplyLine] = []
    unreadable: list[str] = []
    for raw in own.split("\n"):
        text = raw.strip()
        if len(text) == 0:
            continue
        m = _DECISION_LINE.search(text)
        if m is not None:
            word = m.group(2).upper()
            if word in ("APPROVE", "APPROVED"):
                action = DecisionAction.Approve
            elif word == "ELECTIVE":
                action = DecisionAction.Elective
            elif word in ("DENY", "DENIED", "NO CREDIT"):
                action = DecisionAction.Deny
            else:
                action = DecisionAction.Info
            lines.append(ReplyLine(int(m.group(1)), action, m.group(3).strip(), text))
        elif _LOOKS_LIKE_ITEM.search(text):
            unreadable.append(text)  # starts like "C2: ..." but says something we do not know
    confirm = len(lines) == 0 and len(unreadable) == 0 and _CONFIRM_WORD.search(own) is not None
    return ParsedReply(lines, unreadable, confirm)


def validate(lines: Sequence[ReplyLine], items: Sequence[PacketItemInfo], catalog: Sequence[CatalogEntry]) -> DecisionCheck:
    """Checks each line against the packet and the BU catalogue. Errors are written for the evaluator, who sees them in the read-back."""
    decisions: dict[int, ProposedDecision] = {}
    errors: list[str] = []
    for line in lines:
        item = next((i for i in items if i.item_no == line.item_no), None)
        if item is None:
            errors.append(f"C{line.item_no}: there is no C{line.item_no} in this packet.")
            continue
        if line.action == DecisionAction.Approve:
            resolved, problem = _resolve(line.argument, catalog)
            if resolved is None:
                errors.append(f"C{line.item_no}: {problem}")
                continue
            code, _credits, bu_only = resolved
            if bu_only:
                errors.append(f"C{line.item_no}: {code} can only be taken at BU, so it cannot be approved as a transfer.")
                continue
            decisions[line.item_no] = ProposedDecision(line.item_no, DecisionAction.Approve, code, item.bu_credits, None)
        elif line.action == DecisionAction.Elective:
            credits = _first_number(line.argument)
            if credits is None:
                credits = item.bu_credits
            if credits is None or credits <= 0:
                errors.append(f'C{line.item_no}: say how many elective credits, for example "C{line.item_no}: ELECTIVE 4".')
                continue
            cap = item.bu_credits
            if cap is not None and credits > cap:
                errors.append(f"C{line.item_no}: {format_credits(credits)} elective credits is more than the {format_credits(cap)} BU credits this course earns.")
                continue
            decisions[line.item_no] = ProposedDecision(line.item_no, DecisionAction.Elective, None, credits, None)
        elif line.action == DecisionAction.Deny:
            decisions[line.item_no] = ProposedDecision(line.item_no, DecisionAction.Deny, None, None, _strip_label(line.argument, "reason"))
        else:
            question = line.argument.strip()
            if len(question) == 0:
                errors.append(f"C{line.item_no}: INFO needs your question for the student.")
                continue
            decisions[line.item_no] = ProposedDecision(line.item_no, DecisionAction.Info, None, None, question)
    return DecisionCheck(sorted(decisions.values(), key=lambda d: d.item_no), errors)


def _resolve(argument: str, catalog: Sequence[CatalogEntry]) -> tuple[CatalogEntry | None, str]:
    """"CAS CS 112", "cs112" or "CS 112" (when only one BU course ends that way) -> the catalogue code."""
    wanted = normalise_course_code(argument)
    if len(wanted) == 0:
        return None, 'say which BU course, for example "APPROVE CAS CS 112".'
    exact = [c for c in catalog if normalise_course_code(c[0]) == wanted]
    if len(exact) == 1:
        return exact[0], ""
    tail = [c for c in catalog if normalise_course_code(c[0]).endswith(" " + wanted)]
    if len(tail) == 1:
        return tail[0], ""
    if len(tail) > 1:
        return None, f'"{argument.strip()}" fits more than one BU course ({", ".join(t[0] for t in tail)}); write the full code.'
    return None, f'"{argument.strip()}" is not a BU course in our catalogue.'


def _first_number(s: str) -> Decimal | None:
    m = _NUMBER.search(s)
    return try_parse_decimal(m.group(0)) if m else None


def _strip_label(s: str, label: str) -> str:
    t = s.strip()
    return t[len(label):].lstrip(" :-") if t.lower().startswith(label.lower()) else t
