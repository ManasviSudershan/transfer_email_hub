"""Port of CaseAData.cs: the Case A courses (plan section 10): Jordan Lee, Lakeshore CC (semester) + Harbor College (quarter)."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Sequence


@dataclass(frozen=True, slots=True)
class Course:
    subject: str
    number: str
    title: str
    credits: Decimal
    grade: str

    @property
    def code(self) -> str:
        return f"{self.subject} {self.number}"


@dataclass(frozen=True, slots=True)
class Term:
    name: str
    dates: str
    courses: Sequence[Course]


@dataclass(frozen=True, slots=True)
class Student:
    full_name: str
    student_id: str
    date_of_birth: str
    program: str


def _c(subject: str, number: str, title: str, credits: int, grade: str) -> Course:
    return Course(subject, number, title, Decimal(credits), grade)


class Grades:
    POINTS = {"A": Decimal("4.0"), "A-": Decimal("3.7"), "B+": Decimal("3.3"), "B": Decimal("3.0"), "B-": Decimal("2.7"),
              "C+": Decimal("2.3"), "C": Decimal("2.0"), "C-": Decimal("1.7"), "D": Decimal("1.0"), "F": Decimal("0")}

    @staticmethod
    def points_for(grade: str) -> Decimal:
        return Grades.POINTS[grade]

    @staticmethod
    def quality_points(c: Course) -> Decimal:
        return c.credits * Grades.points_for(c.grade)

    @staticmethod
    def gpa(courses) -> Decimal:
        lst = list(courses)
        return (sum(Grades.quality_points(c) for c in lst) / sum(c.credits for c in lst)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def fmt(value: Decimal | float | int, decimals: int) -> str:
    """The C# format '0.00' / '0.0' / '0.000' (invariant culture)."""
    return f"{Decimal(value).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP):.{decimals}f}"


LAKESHORE_STUDENT = Student("Jordan A. Lee", "LCC0048213", "03/14/2005", "Associate in Science, Computer Science")
HARBOR_STUDENT = Student("Lee, Jordan A.", "H-26-114597", "03/14/2005", "Non-degree (visiting student)")

LAKESHORE: list[Term] = [
    Term("Fall Semester 2025", "08/25/2025 - 12/12/2025", [
        _c("MATH", "151", "Calculus I", 4, "A-"),
        _c("ECON", "201", "Principles of Microeconomics", 4, "B+"),
        _c("PSYC", "101", "General Psychology", 4, "A"),
    ]),
    Term("Spring Semester 2026", "01/20/2026 - 05/08/2026", [
        _c("CIS", "210", "Data Structures", 4, "B"),
        _c("BIOL", "220", "Cell and Genetic Biology", 4, "B+"),
    ]),
]

HARBOR: list[Term] = [
    Term("Winter Quarter 2026", "01/05/2026 - 03/20/2026", [
        _c("CS", "12", "Introduction to Programming", 4, "B+"),
    ]),
]
