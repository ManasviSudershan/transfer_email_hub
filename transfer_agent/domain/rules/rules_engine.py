"""Section 6.3: deterministic rules, no AI."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum, IntEnum

from transfer_agent.domain.rules import credit_converter, deadline_policy, grade_assessor
from transfer_agent.domain.rules.deadline_policy import DeadlineStatus
from transfer_agent.domain.rules.grade_assessor import GradeMeaning
from transfer_agent.domain.rules.rules_config import RulesConfig


class Eligibility(IntEnum):
    """Ranked from least to most decisive: when several rules speak, the highest rank is the outcome."""

    Eligible = 1            # meets the rules; goes on to matching
    NeedsReview = 2         # a rule cannot be applied safely (unknown scale, unconfirmed ratio): a person decides
    NotEligible = 3         # fails a rule (grade below C, deadline passed); still shown to an evaluator to confirm
    NoCredit = 4            # audit, non-credit or remedial: no transfer credit at all
    PendingFinalGrade = 5   # in progress or not yet graded: wait for the final transcript


class CourseKind(Enum):
    """TransferredIn: the issuing school accepted it from another school; ExamCredit: AP, IB, CLEP and the like."""

    Regular = 0
    Remedial = 1
    NonCredit = 2
    TransferredIn = 3
    ExamCredit = 4


@dataclass(frozen=True, slots=True)
class CourseInput:
    code: str | None
    title: str | None
    credits: Decimal | None          # the course's credit value (attempted), as printed
    credits_earned: Decimal | None
    grade: str | None
    result: str | None
    calendar: str                    # semester | quarter | trimester | other | unknown (already resolved through the format matcher)
    kind: CourseKind = CourseKind.Regular


@dataclass(frozen=True, slots=True)
class StudentInput:
    start_term: str | None


@dataclass(frozen=True, slots=True)
class CourseRuleResult:
    """Reasons are plain English for the student and evaluator emails. Notes are statements that always apply (the Hub note)."""

    eligibility: Eligibility
    bu_credits: Decimal | None
    reasons: list[str]
    notes: list[str]
    evaluator_confirms: bool         # NotEligible outcomes are still sent to an evaluator to confirm (plan section 5)
    deadline: DeadlineStatus | None


_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def _long_date(d: date) -> str:
    """MMMM d, yyyy"""
    return f"{_MONTHS[d.month - 1]} {d.day}, {d.year}"


def evaluate(course: CourseInput, student: StudentInput, today: date, config: RulesConfig) -> CourseRuleResult:
    outcomes: list[Eligibility] = []
    reasons: list[str] = []
    notes: list[str] = []

    if course.kind in (CourseKind.Remedial, CourseKind.NonCredit):
        outcomes.append(Eligibility.NoCredit)
        reasons.append("Remedial and developmental courses do not earn transfer credit." if course.kind == CourseKind.Remedial
                       else "Non-credit courses do not earn transfer credit.")

    if course.kind == CourseKind.TransferredIn:
        outcomes.append(Eligibility.NeedsReview)
        reasons.append("This course is listed as transfer credit the school accepted from another school; BU evaluates it from the original school's transcript, so a person will check it.")
    elif course.kind == CourseKind.ExamCredit:
        outcomes.append(Eligibility.NeedsReview)
        reasons.append("This is credit by examination (for example AP, IB or CLEP); BU applies its own exam-credit policy from the official score report, so a person will check it.")

    grade = grade_assessor.assess(course.grade, course.result, course.credits_earned, config)
    reasons.append(grade.reason)
    if grade.meaning == GradeMeaning.MeetsMinimum:
        outcomes.append(Eligibility.Eligible)
    elif grade.meaning == GradeMeaning.BelowMinimum:
        outcomes.append(Eligibility.NotEligible)
    elif grade.meaning in (GradeMeaning.InProgress, GradeMeaning.NotGraded):
        outcomes.append(Eligibility.PendingFinalGrade)
    elif grade.meaning == GradeMeaning.Audit:
        outcomes.append(Eligibility.NoCredit)
    else:
        outcomes.append(Eligibility.NeedsReview)  # pass/fail, transferred-in, unmapped scale

    conversion = credit_converter.convert(course.credits, course.calendar, config)
    reasons.append(conversion.reason)
    if conversion.needs_review:
        outcomes.append(Eligibility.NeedsReview)

    deadline = deadline_policy.status(student.start_term, today, config)
    if deadline is None:
        reasons.append("The student's start term is not on file, so the one-year deadline could not be checked.")
    elif deadline.passed:
        outcomes.append(Eligibility.NotEligible)
        reasons.append(f"The one-year deadline for transfer credit passed on {_long_date(deadline.deadline)}"
                       f"{' (approximately: the term start date is not confirmed)' if deadline.approximate else ''}.")
    else:
        reasons.append(f"The one-year deadline for transfer credit is {_long_date(deadline.deadline)}"
                       f"{' (approximately)' if deadline.approximate else ''}, {deadline.days_remaining} days away.")

    result = max(outcomes) if outcomes else Eligibility.Eligible
    if result != Eligibility.NoCredit:
        notes.append(config.hub_note)  # every transferred course, so the student is never surprised

    return CourseRuleResult(
        result,
        conversion.bu_credits if result in (Eligibility.Eligible, Eligibility.NeedsReview) else None,
        reasons, notes, result == Eligibility.NotEligible, deadline)
