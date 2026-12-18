"""Tasks 7.1, 7.2 and 7.6: the plain-language picture of a case, the degree progress block and the posting CSV.

Built by code from the stored states. No model is involved, so a routine update costs no tokens.
"""
from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from transfer_agent.domain.decisions.reply_parser import normalise_course_code
from transfer_agent.domain.rules.credit_conversion import format_credits, format_fixed2, try_parse_decimal


class CourseState(Enum):
    Secured = 0
    Elective = 1
    Denied = 2
    NotEligible = 3
    WithEvaluator = 4
    AwaitingSyllabus = 5
    NeedsStudent = 6
    Reviewing = 7


@dataclass(frozen=True, slots=True)
class StatusCourse:
    """One transfer course as the student sees it. credits = BU credits secured (Secured and Elective only)."""

    code: str
    title: str | None
    school: str
    state: CourseState
    credits: Decimal | None
    bu_course: str | None
    bu_title: str | None
    note: str | None
    since: datetime | None


@dataclass(frozen=True, slots=True)
class StatusSummary:
    secured: list[StatusCourse]
    pending: list[StatusCourse]
    not_accepted: list[StatusCourse]
    secured_credits: Decimal
    decided: int
    total: int

    @property
    def complete(self) -> bool:
        return len(self.pending) == 0


def _s(value: object) -> str:
    """C# string interpolation prints null as an empty string."""
    return "" if value is None else str(value)


def build(courses: Sequence[StatusCourse]) -> StatusSummary:
    secured = [c for c in courses if c.state in (CourseState.Secured, CourseState.Elective)]
    not_accepted = [c for c in courses if c.state in (CourseState.Denied, CourseState.NotEligible)]
    pending = [c for c in courses if c.state in (CourseState.WithEvaluator, CourseState.AwaitingSyllabus, CourseState.NeedsStudent, CourseState.Reviewing)]
    total_credits = sum((c.credits if c.credits is not None else Decimal(0) for c in secured), Decimal(0))
    return StatusSummary(secured, pending, not_accepted, total_credits, len(secured) + len(not_accepted), len(courses))


def headline(s: StatusSummary) -> str:
    if s.total == 0:
        return "No courses yet"
    if s.complete:
        return f"All {s.total} courses decided"
    return f"{s.decided} of {s.total} course{'' if s.total == 1 else 's'} decided"


def credits(c: Decimal) -> str:
    return format_credits(c)


def secured_line(c: StatusCourse) -> str:
    amount = credits(c.credits if c.credits is not None else Decimal(0))
    if c.state == CourseState.Elective:
        return f"{_s(c.code)} {_s(c.title)} ({_s(c.school)}) -> elective credit, {amount} credits"
    return f"{_s(c.code)} {_s(c.title)} ({_s(c.school)}) -> {_s(c.bu_course)} {_s(c.bu_title)}, {amount} credits".replace("  ", " ")


def pending_line(c: StatusCourse, today: datetime | date) -> str:
    today_date = today.date() if isinstance(today, datetime) else today
    days: int | None = None
    if c.since is not None:
        since_date = c.since.date() if isinstance(c.since, datetime) else c.since
        days = int(max(0, (today_date - since_date).days))
    if days is None:
        since = ""
    elif days == 0:
        since = " since today"
    else:
        since = f" for {days} day{'' if days == 1 else 's'}"
    code, title = _s(c.code), _s(c.title)
    if c.state == CourseState.AwaitingSyllabus:
        return f"{code} {title}: waiting for your syllabus{since}"
    if c.state == CourseState.NeedsStudent:
        return f"{code} {title}: a BU faculty member asked you a question{since}; please reply to the earlier email"
    if c.state == CourseState.WithEvaluator:
        return f"{code} {title}: with a BU faculty member{since} (usually about 5 working days)"
    return f"{code} {title}: being prepared for a BU faculty member"


def not_accepted_line(c: StatusCourse) -> str:
    return f"{_s(c.code)} {_s(c.title)} ({_s(c.school)}): {_s(c.note)}"


@dataclass(frozen=True, slots=True)
class BuRequirement:
    code: str
    title: str
    program: str | None
    requirement_type: str | None


def build_degree_progress(student_program: str | None, catalog: Sequence[BuRequirement], satisfied_bu_courses: Collection[str],
                          pending_bu_courses: Collection[str], bu_only_marker: str) -> list[str]:
    """"What this means for your degree": which requirements of the student's program the decided courses satisfy.
    Informational only, never an official audit."""
    lines: list[str] = []
    if student_program is None or student_program.strip() == "":
        return lines
    program = [c for c in catalog if c.program is not None and c.program.lower() == student_program.lower()]
    done = {normalise_course_code(s) for s in satisfied_bu_courses}
    wait = {normalise_course_code(s) for s in pending_bu_courses}

    def req(c: BuRequirement) -> str:
        return c.requirement_type if c.requirement_type is not None else "requirement"

    for c in sorted((c for c in program if normalise_course_code(c.code) in done), key=lambda c: c.code):
        lines.append(f"{c.code} {c.title} ({req(c)}): satisfied by transfer credit")
    for c in sorted((c for c in program if normalise_course_code(c.code) not in done and normalise_course_code(c.code) in wait), key=lambda c: c.code):
        lines.append(f"{c.code} {c.title} ({req(c)}): pending the faculty decision")
    bu_only = [] if len(bu_only_marker) == 0 else sorted(
        (c for c in program if bu_only_marker.lower() in (c.requirement_type or "").lower()), key=lambda c: c.code)
    if len(bu_only) > 0:
        lines.append(f"{', '.join(c.code for c in bu_only)} must be taken at BU (not transferable)")
    return lines


@dataclass(frozen=True, slots=True)
class PostingRow:
    """Task 7.2: the posting-ready list for Credit Evaluation staff."""

    bu_id: str
    student_name: str
    case_id: str
    school: str
    course: str
    title: str | None
    term: str | None
    transfer_credits: Decimal | None
    bu_course: str
    bu_title: str | None
    bu_credits_awarded: Decimal
    grade: str
    approver: str
    decision_date: datetime | None
    source: str


POSTING_HEADER = ["bu_id", "student_name", "case_id", "transfer_school", "transfer_course", "transfer_title", "term", "transfer_credits",
                  "bu_course", "bu_title", "bu_credits_awarded", "grade", "approved_by", "decision_date", "decision_source"]


def posting_csv(rows: Iterable[PostingRow]) -> str:
    """CSV (RFC 4180), UTF-8. A cell that starts like a spreadsheet formula is neutralised, because course titles and names come from outside."""
    out = [",".join(POSTING_HEADER), "\r\n"]
    for r in rows:
        cells = [
            r.bu_id, r.student_name, r.case_id, r.school, r.course, r.title or "", r.term or "",
            format_credits(r.transfer_credits) if r.transfer_credits is not None else "",
            r.bu_course, r.bu_title or "", format_fixed2(r.bu_credits_awarded), r.grade, r.approver,
            r.decision_date.strftime("%Y-%m-%d") if r.decision_date is not None else "", r.source,
        ]
        out.append(",".join(cell(c) for c in cells))
        out.append("\r\n")
    return "".join(out)


def cell(value: str | None) -> str:
    v = (value or "").replace("\r", " ").replace("\n", " ").strip()
    if len(v) > 0 and v[0] in "=+-@\t" and try_parse_decimal(v) is None:
        v = "'" + v
    return '"' + v.replace('"', '""') + '"' if ("," in v or '"' in v) else v
