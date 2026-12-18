"""Section 6.3, rules that depend on the BU course a transfer course is mapped to, and on the student's program.

They look at the whole case at once, because caps and residency count courses together. Plain code, no AI.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum, IntEnum

from transfer_agent.domain.rules.credit_conversion import format_credits
from transfer_agent.domain.rules.rules_config import ProgramRulesConfig, RulesConfig


@dataclass(frozen=True, slots=True)
class BuCourse:
    """A BU course as listed in the catalog (catalog_courses), e.g. code "CAS BI 203"."""

    code: str
    program: str | None
    requirement_type: str | None
    credits: Decimal | None


@dataclass(frozen=True, slots=True)
class MappedCourse:
    """One proposed mapping of a transfer course to a BU course. credits_awarded is the converted value from credit_converter."""

    transfer_code: str
    bu: BuCourse
    credits_awarded: Decimal | None
    after_matriculation: bool | None = None


class ProgramSeverity(IntEnum):
    Info = 0
    Warn = 1
    Block = 2


class ProgramFlagKind(Enum):
    BuOnlyCourse = 0
    CapReached = 1
    CapExceeded = 2
    ResidencyCheck = 3
    ResidencyBreach = 4
    CreditMismatch = 5


@dataclass(frozen=True, slots=True)
class ProgramFlag:
    """Block: this mapping cannot stand (the course may still be elective credit; an evaluator confirms).
    Warn: an evaluator must look. Info: worth knowing, nothing to decide."""

    kind: ProgramFlagKind
    transfer_code: str
    bu_code: str
    severity: ProgramSeverity
    message: str


@dataclass(frozen=True, slots=True)
class ProgramRuleResult:
    flags: Sequence[ProgramFlag]

    def for_(self, transfer_code: str, bu_code: str) -> list[ProgramFlag]:
        return [f for f in self.flags if f.transfer_code == transfer_code and f.bu_code == bu_code]

    def blocks(self, transfer_code: str, bu_code: str) -> bool:
        return any(f.severity == ProgramSeverity.Block for f in self.for_(transfer_code, bu_code))

    @property
    def needs_evaluator(self) -> bool:
        return any(f.severity >= ProgramSeverity.Warn for f in self.flags)


_NUMBER = re.compile(r"(\d{3})\s*$")
_DEPT = re.compile(r"\b([A-Z]{2,4})\s+(\d{3})\s*$", re.IGNORECASE)


def _same(a: str | None, b: str | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return a.strip().lower() == b.strip().lower()


def evaluate(student_program: str, mappings: Sequence[MappedCourse], config: RulesConfig) -> ProgramRuleResult:
    p = config.programs
    flags: list[ProgramFlag] = []

    # ---- Group C: BU only. Data-driven: the catalog marks these courses, so a new one is covered without a code change. ----
    for m in mappings:
        if m.bu.requirement_type is not None and p.bu_only_marker.lower() in m.bu.requirement_type.lower():
            flags.append(ProgramFlag(
                ProgramFlagKind.BuOnlyCourse, m.transfer_code, m.bu.code, ProgramSeverity.Block,
                f"{m.bu.code} must be taken at BU and cannot be transferred, even if {m.transfer_code} looks similar. "
                "The course can still be considered as elective credit; an evaluator confirms."))

    # ---- Economics: at most N courses at 200 level or above, counted across the whole case ----
    if _same(student_program, p.economics_program):
        upper = [m for m in mappings
                 if _same(m.bu.program, p.economics_program) and level(m.bu.code) >= p.economics_upper_level_from
                 and m.after_matriculation is not False]
        for i, m in enumerate(upper):
            if i + 1 == p.economics_upper_transfer_max:
                flags.append(ProgramFlag(
                    ProgramFlagKind.CapReached, m.transfer_code, m.bu.code, ProgramSeverity.Info,
                    f"This is course {i + 1} of the {p.economics_upper_transfer_max} that Economics allows at "
                    f"{p.economics_upper_level_from} level or above, so it reaches the limit."))
            elif i + 1 > p.economics_upper_transfer_max:
                flags.append(ProgramFlag(
                    ProgramFlagKind.CapExceeded, m.transfer_code, m.bu.code, ProgramSeverity.Warn,
                    f"Economics allows at most {p.economics_upper_transfer_max} transferred courses at "
                    f"{p.economics_upper_level_from} level or above; this would be number {i + 1}, so it may not count."))

    # ---- Biology: at least N BI courses beyond the intro pair must be taken at BU ----
    if _same(student_program, p.biology_program):
        beyond = [m for m in mappings if _is_biology_beyond_intro(m.bu.code, p)]
        intro = "/".join(p.biology_intro_courses)
        for m in beyond:
            total = p.biology_beyond_intro_total
            breach = total is not None and len(beyond) > total - p.biology_beyond_intro_min_at_bu
            if breach:
                flags.append(ProgramFlag(
                    ProgramFlagKind.ResidencyBreach, m.transfer_code, m.bu.code, ProgramSeverity.Warn,
                    f"{len(beyond)} Biology courses beyond {intro} are being transferred, but at least "
                    f"{p.biology_beyond_intro_min_at_bu} of the {total} must be taken at BU, so this would breach the residency rule."))
            else:
                flags.append(ProgramFlag(
                    ProgramFlagKind.ResidencyCheck, m.transfer_code, m.bu.code, ProgramSeverity.Warn,
                    f"{len(beyond)} Biology course(s) beyond {intro} are being transferred. At least "
                    f"{p.biology_beyond_intro_min_at_bu} such courses must be taken at BU, so an evaluator should check the residency requirement."))

    # ---- Credit mismatch: show both numbers, never reject ----
    for m in mappings:
        if m.credits_awarded is not None and m.bu.credits is not None and m.credits_awarded != m.bu.credits:
            flags.append(ProgramFlag(
                ProgramFlagKind.CreditMismatch, m.transfer_code, m.bu.code, ProgramSeverity.Warn,
                f"{m.transfer_code} is worth {format_credits(m.credits_awarded)} BU credits after conversion, but {m.bu.code} is worth "
                f"{format_credits(m.bu.credits)}. The difference is not rejected automatically; an evaluator decides how it is handled."))

    return ProgramRuleResult(flags)


def level(bu_code: str) -> int:
    """"CAS EC 201" -> 201. Anything without a three-digit number has no level (0), so it never counts as upper level."""
    m = _NUMBER.search(bu_code)
    return int(m.group(1)) if m else 0


def _is_biology_beyond_intro(bu_code: str, p: ProgramRulesConfig) -> bool:
    """"CAS BI 203" -> True; "CAS BI 107" -> False (intro pair); "CAS CH 203" -> False (not BI)."""
    parts = _DEPT.search(bu_code)
    if parts is None or parts.group(1).lower() != "bi":
        return False
    normalised = f"BI {parts.group(2)}"
    return not any(c.lower() == normalised.lower() for c in p.biology_intro_courses)
