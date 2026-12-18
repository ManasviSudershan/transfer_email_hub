"""The grade floor of the brief: C or higher transfers. Anything this does not know how to read goes to a person, never a guess."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from transfer_agent.domain.rules.rules_config import RulesConfig


class GradeMeaning(Enum):
    MeetsMinimum = 0    # a letter at or above the floor (C)
    BelowMinimum = 1    # C-, D, F, W, I, NR, or a result the institution records as failed
    InProgress = 2      # IP, PR, "in progress": no final grade yet
    NotGraded = 3       # nothing printed
    PassFail = 4        # P, S, CR: BU's policy for pass/fail grades is not known
    Transfer = 5        # T, TR: itself transferred in from another school
    Audit = 6           # AU: no credit
    Unmapped = 7        # a numeric or other scale that has not been mapped to the C-or-higher rule


@dataclass(frozen=True, slots=True)
class GradeAssessment:
    meaning: GradeMeaning
    reason: str


_LETTERS = ["A+", "A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D+", "D", "D-", "F"]
_PASS_FAIL = frozenset({"P", "PASS", "PASSED", "S", "SAT", "CR", "CREDIT", "NP", "U", "UNSAT"})
_TRANSFER_GRADES = frozenset({"T", "TR", "TC", "TRF", "TRANSFER"})
_IN_PROGRESS = frozenset({"IP", "PR", "IN PROGRESS", "CE", "CURRENTLY ENROLLED"})
_FAILURES = frozenset({"W", "WD", "WF", "WP", "I", "INC", "NR", "NC", "NG", "X"})


def _index(items: list[str], value: str) -> int:
    try:
        return items.index(value)
    except ValueError:
        return -1


def _normalise(grade: str | None) -> str:
    return (grade or "").strip().upper().replace("−", "-").replace("–", "-").replace(" ", " ")


def assess(grade: str | None, result: str | None, credits_earned: Decimal | None, config: RulesConfig) -> GradeAssessment:
    # Where an institution prints a mark AND a result word, a recorded failure settles it; a "Pass" does not say whether the mark is a C.
    has_result = result is not None and result.strip() != ""
    if has_result and result.strip().lower() in ("fail", "failed", "not passed", "nicht bestanden"):
        return GradeAssessment(GradeMeaning.BelowMinimum, f'The institution records this course as "{result.strip()}".')

    # A repeated attempt that the school no longer counts, or a row it excludes from credit: the counted attempt is another row.
    if has_result and result.strip().lower() in ("repeated", "excluded"):
        return GradeAssessment(
            GradeMeaning.BelowMinimum,
            "The school marks this attempt as repeated and no longer counted; the later attempt is evaluated instead."
            if result.strip().lower() == "repeated" else "The school marks this course as excluded from credit.")

    g = _normalise(grade)
    shown = (grade or "").strip()
    if len(g) == 0:
        if credits_earned is not None and credits_earned == 0:
            return GradeAssessment(GradeMeaning.InProgress, "There is no grade yet and no credit earned, so the course looks unfinished.")
        return GradeAssessment(GradeMeaning.NotGraded, "No grade is printed for this course.")

    if g in _IN_PROGRESS:
        return GradeAssessment(GradeMeaning.InProgress, f'The grade is "{shown}" (in progress), so the course cannot be evaluated until the final grade is on a transcript.')
    if g == "AU" or g == "AUDIT":
        return GradeAssessment(GradeMeaning.Audit, "Audited courses do not earn transfer credit.")
    if g in _TRANSFER_GRADES:
        return GradeAssessment(GradeMeaning.Transfer, "This course was itself transferred in from another school; the original school's transcript is needed.")
    if g in _PASS_FAIL:
        return GradeAssessment(GradeMeaning.PassFail, f'The grade is "{shown}" (pass/fail); whether that earns credit needs a person to decide.')
    if g in _FAILURES:
        if g in ("W", "WD", "WF", "WP"):
            text = "The course was withdrawn from, so it earns no credit."
        elif g in ("I", "INC"):
            text = "The course is marked incomplete, so it earns no credit yet."
        else:
            text = f'The grade "{shown}" earns no credit.'
        return GradeAssessment(GradeMeaning.BelowMinimum, text)

    rank = _index(_LETTERS, g)
    floor = _index(_LETTERS, config.minimum_grade)
    if rank >= 0 and floor >= 0:
        if rank <= floor:
            return GradeAssessment(GradeMeaning.MeetsMinimum, f"The grade {g} is {config.minimum_grade} or higher.")
        return GradeAssessment(GradeMeaning.BelowMinimum, f"The grade {g} is below {config.minimum_grade}; BU accepts {config.minimum_grade} or higher.")

    return GradeAssessment(GradeMeaning.Unmapped, f'The grade "{shown}" is not on the US letter scale, and the rule for this grading scale has not been set, so a person will check it.')
