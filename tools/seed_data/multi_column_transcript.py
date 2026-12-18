"""Port of MultiColumnTranscript.cs. Case C: a fictional graduate record laid out like many registrar printouts (monospaced, two page columns, each
column holding small tables of its own). It exists to test text extraction and parsing on that layout: attempted vs earned credits, a "Course Topic"
line under Special Topics, an in-progress thesis with 0.00 earned, and a row with no grade yet."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from reportlab.lib.pagesizes import landscape, letter
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Frame, KeepTogether, Spacer

from . import case_a_data as d
from ._pdf import P, hexcolor, table

COURIER = "Courier"


@dataclass(frozen=True, slots=True)
class GradCourse:
    subject: str
    number: str
    title: str
    attempted: Decimal
    earned: Decimal
    grade: str | None
    topic: str | None = None

    @property
    def code(self) -> str:
        return f"{self.subject} {self.number}"


@dataclass(frozen=True, slots=True)
class GradTerm:
    name: str
    courses: Sequence[GradCourse]


def _g(subject, number, title, att, earned, grade, topic=None) -> GradCourse:
    return GradCourse(subject, number, title, Decimal(att), Decimal(earned), grade, topic)


STUDENT = d.Student("Riley M. Parker", "04417823", "n/a", "Computer Science (MS)")

TERMS: list[GradTerm] = [
    GradTerm("2024 Fall", [_g("CSCI", "5110", "Network Systems", 3, 3, "B"), _g("CSCI", "5140", "Cloud Computing", 3, 3, "A-"), _g("CSCI", "7020", "Research Seminar", 3, 3, "A")]),
    GradTerm("2025 Spring", [_g("CSCI", "5300", "Special Topics", 3, 3, "A", "Applied Machine Learning"), _g("CSCI", "5210", "Software Security", 3, 3, "B+"),
                             _g("CSCI", "6310", "Distributed Systems", 3, 3, "A-")]),
    GradTerm("2025 Fall", [_g("CSCI", "5020", "Algorithms II", 3, 3, "B-"), _g("CSCI", "5410", "Data Mining", 3, 3, "B"),
                           _g("CSCI", "7430", "Master's Thesis - Comp Sci", 3, 0, "PR")]),
    GradTerm("2026 Spring", [_g("CSCI", "7430", "Master's Thesis - Comp Sci", 3, 0, None)]),
]

_POINTS = {"A": Decimal("4.0"), "A-": Decimal("3.7"), "B+": Decimal("3.3"), "B": Decimal("3.0"), "B-": Decimal("2.7"), "C+": Decimal("2.3"), "C": Decimal("2.0")}


def grade_points(grade: str | None) -> Decimal:
    return _POINTS.get(grade, Decimal(0)) if grade is not None else Decimal(0)


def graded(c: GradCourse) -> bool:
    """Only graded courses count toward GPA units and quality points; PR (in progress) and a blank grade do not."""
    return c.earned > 0 and c.grade not in (None, "PR")


def points(c: GradCourse) -> Decimal:
    return c.earned * grade_points(c.grade) if graded(c) else Decimal(0)


@dataclass(frozen=True, slots=True)
class Totals:
    attempted: Decimal
    earned: Decimal
    gpa_units: Decimal
    points: Decimal

    @property
    def gpa(self) -> Decimal:
        return Decimal(0) if self.gpa_units == 0 else self.points / self.gpa_units

    @staticmethod
    def of(cs) -> "Totals":
        cs = list(cs)
        return Totals(sum((c.attempted for c in cs), Decimal(0)), sum((c.earned for c in cs), Decimal(0)),
                      sum((c.earned for c in cs if graded(c)), Decimal(0)), sum((points(c) for c in cs), Decimal(0)))


def _style(size: float = 7.5, **kw):
    return dict(size=size, font=COURIER, color="#000000", **kw)


def _term_block(width: float, term: GradTerm, term_totals: Totals | None, cum_totals: Totals | None) -> list:
    out = [P(term.name, bold=True, align="center", **_style()), Spacer(1, 4),
           P("Program:   Fenwick College of Sciences", **_style()).__class__ and P("Program:   Fenwick College of Sciences".replace(" ", "\u00a0"), **_style()),
           P("Plan:      Computer Science (MS) Major".replace(" ", "\u00a0"), **_style()), Spacer(1, 6)]
    widths = [30, 28, width - 212, 44, 36, 30, 44]
    rows = [[P(h, underline=True, **_style()) for h in ("Course", "", "Description", "Attempted", "Earned", "Grade", "Points")]]
    spans = []
    for c in term.courses:
        rows.append([P(c.subject, **_style()), P(c.number, **_style()), P(c.title, **_style()), P(d.fmt(c.attempted, 2), align="right", **_style()),
                     P(d.fmt(c.earned, 2), align="right", **_style()), P(c.grade or "", **_style()), P(d.fmt(points(c), 3), align="right", **_style())])
        if c.topic is not None:
            rows.append([P(f"Course Topic:   {c.topic}".replace("   ", "\u00a0\u00a0\u00a0"), **_style())] + [""] * 6)
            spans.append(("SPAN", (0, len(rows) - 1), (-1, len(rows) - 1)))
            spans.append(("LEFTPADDING", (0, len(rows) - 1), (0, len(rows) - 1), 10))
    cmds = spans + [("LEFTPADDING", (5, 0), (5, -1), 4)]
    out.append(table(rows, widths, cmds))
    if term_totals is not None and cum_totals is not None:
        out += [Spacer(1, 4), _totals_block(width, term_totals, cum_totals)]
    return out


def _totals_block(width: float, term: Totals | None, cum: Totals) -> object:
    widths = [width - 154, 44, 36, 30, 44]
    nb = "\u00a0"
    rows = [[P("", **_style()), P("Attempted", underline=True, align="right", **_style()), P("Earned", underline=True, align="right", **_style()),
             [P("GPA", underline=True, align="right", **_style()), P("Units", underline=True, align="right", **_style())],
             P("Points", underline=True, align="right", **_style())]]

    def numbers(x: Totals):
        return [P(d.fmt(x.attempted, 2), align="right", **_style()), P(d.fmt(x.earned, 2), align="right", **_style()),
                P(d.fmt(x.gpa_units, 2), align="right", **_style()), P(d.fmt(x.points, 3), align="right", **_style())]
    if term is not None:
        rows.append([P(f"Term GPA:{nb * 3}{d.fmt(term.gpa, 3)} Term Totals:", **_style())] + numbers(term))
    rows.append([P(f"Cum GPA:{nb * 4}{d.fmt(cum.gpa, 3)} Cum Totals:", **_style())] + numbers(cum))
    return table(rows, widths)


def generate(path: str) -> None:
    s = STUDENT
    pw, ph = landscape(letter)
    margin = 30
    c = Canvas(path, pagesize=(pw, ph))
    inner = pw - 2 * margin
    col_w = (inner - 16) / 2

    def term_totals(i):
        return Totals.of(TERMS[i].courses)

    def cum_totals(i):
        return Totals.of(c for t in TERMS[: i + 1] for c in t.courses)

    # header lines
    y = ph - margin
    header = [P("Northfield State University Unofficial Transcript", bold=True, align="center", **_style()),
              P(f"<b>Name:  </b>{s.full_name}".replace("  ", "\u00a0\u00a0"), raw=True, align="center", **_style()),
              P(f"<b>Student ID:  </b>{s.student_id}".replace("  ", "\u00a0\u00a0"), raw=True, align="center", **_style()), Spacer(1, 8),
              P("Northfield State University", **_style()), Spacer(1, 10)]
    f = Frame(margin, margin, inner, ph - 2 * margin, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, showBoundary=0)
    c.setLineWidth(0.7)
    story = header + [_Rule(inner), Spacer(1, 6),
                      P("03/02/2026", left_indent=120, **_style()),
                      P("---------- Beginning of Graduate Record ----------", bold=True, left_indent=120, space_after=8, **_style())]
    f.addFromList(story, c)
    used_to = f._y  # remaining top of the free area after the header

    area_h = used_to - margin
    left = Frame(margin, margin, col_w, area_h, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    right = Frame(margin + col_w + 16, margin, col_w, area_h, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)

    left_story = []
    for i in (0, 1):
        left_story += _term_block(col_w, TERMS[i], term_totals(i), cum_totals(i)) + [Spacer(1, 14)]
    left_story += _term_block(col_w, TERMS[2], None, None)
    left.addFromList(left_story, c)

    right_story = [P("Warning".replace(" ", "\u00a0"), left_indent=60, **_style()), _totals_block(col_w, term_totals(2), cum_totals(2)), Spacer(1, 14)]
    right_story += _term_block(col_w, TERMS[3], term_totals(3), cum_totals(3)) + [Spacer(1, 14)]
    right_story += [P("Graduate Career Totals", bold=True, **_style()), _totals_block(col_w, None, cum_totals(3)), Spacer(1, 14),
                    P("End of Northfield State University Unofficial Transcript", **_style())]
    right.addFromList(right_story, c)
    c.showPage()
    c.save()


from reportlab.platypus import Flowable  # noqa: E402


class _Rule(Flowable):
    def __init__(self, width: float) -> None:
        super().__init__()
        self.width, self.height = width, 1

    def wrap(self, aw, ah):
        return self.width, 1

    def draw(self) -> None:
        self.canv.setLineWidth(0.7)
        self.canv.setStrokeColor(hexcolor("#000000"))
        self.canv.line(0, 0, self.width, 0)
