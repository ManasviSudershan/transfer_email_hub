"""Port of HalvorsenTranscript.cs: fictional engineering school (Halvorsen Institute of Technology, semester system). Student: Satyendra Kumar.
The layout differs from the other samples on purpose: maroon side rule, units instead of credits."""
from __future__ import annotations

from reportlab.lib.pagesizes import letter
from reportlab.platypus import HRFlowable, KeepTogether, SimpleDocTemplate, Spacer

from . import case_a_data as d
from ._pdf import P, Seal, footer_decorator, hexcolor, numbered_canvas, table

MAROON = "#6B1D2A"
GREY = "#5A5A5A"
RULE = "#C9BFC1"

SATYENDRA = d.Student("Satyendra Kumar", "HIT-2024-30817", "09/02/2004", "B.S. Computer Science and Engineering")


def _c(s, n, t, cr, g):
    return d._c(s, n, t, cr, g)


TERMS = [
    d.Term("Fall 2024", "09/03/2024 - 12/20/2024", [_c("CS", "101", "Introduction to Programming", 4, "A"), _c("MATH", "101", "Calculus I", 4, "A-"),
                                                    _c("PHYS", "101", "Mechanics", 4, "B+"), _c("ENG", "110", "Technical Writing", 3, "A")]),
    d.Term("Spring 2025", "01/21/2025 - 05/09/2025", [_c("CS", "201", "Data Structures and Algorithms", 4, "A"), _c("MATH", "102", "Calculus II", 4, "B+"),
                                                      _c("CS", "210", "Discrete Mathematics", 4, "A-"), _c("PHYS", "102", "Electricity and Magnetism", 4, "B")]),
    d.Term("Fall 2025", "09/02/2025 - 12/19/2025", [_c("CS", "301", "Design and Analysis of Algorithms", 4, "A-"), _c("CS", "310", "Computer Organization", 4, "B+"),
                                                    _c("MATH", "201", "Linear Algebra", 3, "A"), _c("STAT", "230", "Probability and Statistics", 3, "B+")]),
    d.Term("Spring 2026", "01/20/2026 - 05/08/2026", [_c("CS", "320", "Operating Systems", 4, "B+"), _c("CS", "330", "Database Systems", 4, "A"),
                                                      _c("CS", "340", "Object-Oriented Software Design", 4, "A-"), _c("ECON", "101", "Principles of Economics", 3, "B")]),
]


def generate(path: str) -> None:
    allc = [c for t in TERMS for c in t.courses]
    margin = 40
    width = letter[0] - 2 * margin
    side = table([[P(""), [P("HALVORSEN INSTITUTE OF TECHNOLOGY", 16, bold=True, color=MAROON),
                           P("Office of the Registrar  |  77 Founders Way, Halvorsen, MA 02999", 8.5, color=GREY),
                           P("ACADEMIC RECORD (TRANSCRIPT)  |  Semester calendar  |  Unit = one semester credit hour  |  Letter grades, 4.0 scale", 8, bold=True, color=GREY)]]],
                 [8, width - 8], [("BACKGROUND", (0, 0), (0, 0), hexcolor(MAROON)), ("LEFTPADDING", (1, 0), (1, 0), 10)])
    story = [side, Spacer(1, 6), HRFlowable(width="100%", thickness=0.75, color=hexcolor(MAROON), spaceAfter=10)]

    def pair(a, b, c2, dd):
        return [P(a, 8, bold=True, color=GREY), P(b), P(c2, 8, bold=True, color=GREY), P(dd)]
    s = SATYENDRA
    story += [table([pair("Name", s.full_name, "Student ID", s.student_id), pair("Date of birth", s.date_of_birth, "Program", s.program),
                     pair("Admitted", "Fall 2024", "Record issued", "05/20/2026"), pair("Status", "Undergraduate, full time", "Document no.", "HIT-TR-26-004417")],
                    [80, (width - 160) * 0.35, 80, (width - 160) * 0.65], [("TOPPADDING", (0, 1), (-1, -1), 2)]), Spacer(1, 9)]

    for term in TERMS:
        band = table([[P(term.name, 9.5, bold=True, color=MAROON), P(term.dates, 8.5, color=GREY, align="right")]], [width * 0.6, width * 0.4],
                     [("BACKGROUND", (0, 0), (-1, -1), hexcolor("#F3ECED")), ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                      ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)])
        rows = [[P(lbl, 8, bold=True, color=MAROON, align="right" if right else "left") for lbl, right in
                 (("Course", False), ("Title", False), ("Units", True), ("Grade", True), ("Points", True))]]
        for c in term.courses:
            rows.append([P(c.code), P(c.title), P(d.fmt(c.credits, 1), align="right"), P(c.grade, bold=True, align="right"),
                         P(d.fmt(d.Grades.quality_points(c), 2), align="right")])
        cmds = [("LINEBELOW", (0, 0), (-1, 0), 0.5, hexcolor(MAROON)), ("TOPPADDING", (0, 0), (-1, 0), 2), ("BOTTOMPADDING", (0, 0), (-1, 0), 2)]
        for i in range(1, len(rows)):
            cmds += [("LINEBELOW", (0, i), (-1, i), 0.25, hexcolor(RULE)), ("TOPPADDING", (0, i), (-1, i), 3), ("BOTTOMPADDING", (0, i), (-1, i), 3)]
        tbl = table(rows, [66, width - 218, 46, 46, 60], cmds)
        cr = sum(c.credits for c in term.courses)
        story += [KeepTogether([band, tbl, Spacer(1, 2),
                                P(f"Semester units {d.fmt(cr, 1)}   Semester GPA {d.fmt(d.Grades.gpa(term.courses), 2)}", 8.5, bold=True, align="right")]), Spacer(1, 9)]

    cum = table([[P("CUMULATIVE", 9.5, bold=True, color=MAROON),
                  P(f"Units attempted {d.fmt(sum(c.credits for c in allc), 1)}   Units earned {d.fmt(sum(c.credits for c in allc), 1)}   "
                    f"Cumulative GPA {d.fmt(d.Grades.gpa(allc), 2)}", 9.5, bold=True, align="right")]], [width * 0.3, width * 0.7],
                [("LINEABOVE", (0, 0), (-1, 0), 1, hexcolor(MAROON)), ("LINEBELOW", (0, 0), (-1, 0), 1, hexcolor(MAROON)),
                 ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)])
    key = [P("Grading key", 8, bold=True, color=MAROON), P("A 4.0   A- 3.7   B+ 3.3   B 3.0   B- 2.7   C+ 2.3   C 2.0   C- 1.7   D 1.0   F 0.0   (W, I, P carry no points)", 8),
           P("One unit equals one hour of instruction per week over a 14-week semester. Courses numbered 100-299 are lower division; 300 and above are upper division.",
             8, color=GREY, space_before=4)]
    story += [cum, Spacer(1, 9), P("Transfer or advanced-placement credit: none.   Standing: Good.   Degree: in progress, not yet awarded.", 8.5), Spacer(1, 9),
              KeepTogether([table([[key, Seal("HALVORSEN", "EST. 1921", MAROON, 80)]], [width - 90, 90])]), Spacer(1, 9),
              P("--- end of record ---", 8.5, align="center")]

    doc = SimpleDocTemplate(path, pagesize=letter, leftMargin=margin, rightMargin=margin, topMargin=margin, bottomMargin=margin + 12, title="Halvorsen transcript")
    doc.build(story, canvasmaker=numbered_canvas(footer_decorator("Synthetic sample document for software testing. Fictional institution. Not an official record.", 7,
                                                                    "#7A8594", letter[0], margin, y=margin - 6)))
