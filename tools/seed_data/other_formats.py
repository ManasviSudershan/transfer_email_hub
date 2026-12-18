"""Port of OtherFormats.cs. Layouts that differ on purpose from Case A (term-grouped tables) and Case C (two monospaced page columns): a UK academic-year
layout with percentage marks and a resit, a German ECTS layout with a 1.0-is-best scale and decimal commas, and a flat multi-page list with the term as a
column, a repeating page header and a transfer-credit section."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import HRFlowable, PageBreak, SimpleDocTemplate, Spacer

from ._pdf import P, hexcolor, numbered_canvas, table

MARGIN = 40
WIDTH = A4[0] - 2 * MARGIN


@dataclass(frozen=True, slots=True)
class PrintedCourse:
    """Printed exactly as the document shows it (credits as text, grades as text), because that is what a parser must return."""
    code: str
    title: str
    credits: str
    grade: str
    term: str | None
    result: str | None = None


@dataclass(frozen=True, slots=True)
class PrintedTranscript:
    file_name: str
    answer_key: str
    institution: str
    student_name: str
    courses: Sequence[PrintedCourse]


UK = PrintedTranscript("Thornbury_University_Transcript_Amelia_Whitcombe.pdf", "Case_D_expected.json", "Thornbury University", "Amelia J. Whitcombe", [
    PrintedCourse("CS1010", "Programming Fundamentals", "20", "72", "2023/24", "Pass"),
    PrintedCourse("MA1020", "Discrete Mathematics", "20", "65", "2023/24", "Pass"),
    PrintedCourse("CS1030", "Computer Systems", "20", "58", "2023/24", "Pass"),
    PrintedCourse("PH1040", "Academic and Professional Skills", "10", "81", "2023/24", "Pass"),
    PrintedCourse("CS2010", "Algorithms and Data Structures", "20", "61", "2024/25", "Pass"),
    PrintedCourse("CS2020", "Database Systems", "20", "49", "2024/25", "Pass"),
    PrintedCourse("CS2030", "Software Engineering", "20", "70", "2024/25", "Pass"),
    PrintedCourse("CS2040", "Web Technologies", "20", "38", "2024/25", "Fail"),
    PrintedCourse("CS2040R", "Web Technologies (resit)", "20", "40", "2025/26", "Pass"),
])

ECTS = PrintedTranscript("TH_Rheinfeld_Transcript_Lukas_Brandt.pdf", "Case_E_expected.json", "Technische Hochschule Rheinfeld", "Lukas Brandt", [
    PrintedCourse("INF-101", "Introduction to Programming", "6", "1,7", "Wintersemester 2023/24"),
    PrintedCourse("INF-102", "Linear Algebra", "6", "2,3", "Wintersemester 2023/24"),
    PrintedCourse("INF-103", "Computer Architecture", "5", "2,0", "Wintersemester 2023/24"),
    PrintedCourse("INF-201", "Data Structures and Algorithms", "6", "1,3", "Sommersemester 2024"),
    PrintedCourse("INF-202", "Databases", "5", "2,7", "Sommersemester 2024"),
    PrintedCourse("INF-203", "Statistics for Computer Scientists", "5", "3,0", "Sommersemester 2024"),
    PrintedCourse("INF-301", "Operating Systems", "6", "2,0", "Wintersemester 2024/25"),
    PrintedCourse("INF-302", "Software Engineering Project", "9", "1,0", "Wintersemester 2024/25"),
])

FLAT = PrintedTranscript("Cedar_Valley_Transcript_Marcus_Okoye.pdf", "Case_F_expected.json", "Cedar Valley University", "Marcus T. Okoye", [
    PrintedCourse("BIO 101", "Principles of Biology I", "4.00", "B+", "FA22"),
    PrintedCourse("CHEM 110", "General Chemistry I", "4.00", "B", "FA22"),
    PrintedCourse("MATH 120", "Calculus I", "4.00", "A-", "FA22"),
    PrintedCourse("ENGL 100", "College Writing", "3.00", "A", "FA22"),
    PrintedCourse("BIO 102", "Principles of Biology II", "4.00", "B", "SP23"),
    PrintedCourse("CHEM 111", "General Chemistry II", "4.00", "C+", "SP23"),
    PrintedCourse("MATH 121", "Calculus II", "4.00", "B-", "SP23"),
    PrintedCourse("PSYC 100", "Introduction to Psychology", "3.00", "A-", "SP23"),
    PrintedCourse("BIO 210", "Genetics", "4.00", "B+", "FA23"),
    PrintedCourse("BIO 215", "Cell Biology", "4.00", "A-", "FA23"),
    PrintedCourse("CHEM 210", "Organic Chemistry I", "4.00", "C", "FA23"),
    PrintedCourse("STAT 200", "Statistics for the Sciences", "3.00", "B", "FA23"),
    PrintedCourse("BIO 220", "Ecology", "4.00", "A", "SP24"),
    PrintedCourse("BIO 230", "Microbiology", "4.00", "B+", "SP24"),
    PrintedCourse("CHEM 211", "Organic Chemistry II", "4.00", "C+", "SP24"),
    PrintedCourse("PHIL 210", "Bioethics", "3.00", "A", "SP24"),
    PrintedCourse("MATH 101", "College Algebra", "3.00", "T", None),
    PrintedCourse("ENGL 101", "English Composition", "3.00", "T", None),
])


def _p(text, size=9.5, **kw):
    return P(text, size, **kw)


def _header_row(labels, aligns=None, size=8):
    return [P(lbl, size, bold=True, align=(aligns[i] if aligns else "left")) for i, lbl in enumerate(labels)]


def _grid(rows, widths, header_rows=1, aligns=None):
    """A table whose header row has a bottom rule and whose body rows have 2pt vertical padding."""
    cmds = [("LINEBELOW", (0, 0), (-1, header_rows - 1), 0.5, hexcolor("#000000")), ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
    return table(rows, widths, cmds)


def _build(path: str, story: list, top_margin: float = MARGIN, canvasmaker=None) -> None:
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=top_margin, bottomMargin=MARGIN)
    if canvasmaker is None:
        doc.build(story)
    else:
        doc.build(story, canvasmaker=canvasmaker)


def generate_uk(path: str) -> None:
    story = [_p("THORNBURY UNIVERSITY", 18, bold=True), Spacer(1, 8),
             _p("Registry  |  Academic Transcript  |  Programme: BSc (Hons) Computer Science", 9), Spacer(1, 8),
             HRFlowable(width="100%", thickness=1, color=hexcolor("#000000")), Spacer(1, 8),
             _p("Student:  Amelia J. Whitcombe        Student number:  230-418-77        Date of issue:  14/02/2026".replace("  ", "  "), 9), Spacer(1, 8),
             _p("Date of birth:  09/05/2004        Mode of study:  Full time        Entry:  September 2023".replace("  ", "  "), 9)]
    for year in ("2023/24", "2024/25", "2025/26"):
        rows = [c for c in UK.courses if c.term == year]
        data = [_header_row(["Module", "Title", "Credits", "Mark %", "Result"])]
        for r in rows:
            data.append([_p(r.code), _p(r.title), _p(r.credits, align="right"), _p(r.grade, align="right"), _p(r.result or "", align="right")])
        story += [Spacer(1, 14), _p(f"Academic Year {year}", bold=True), Spacer(1, 8), _grid(data, [60, WIDTH - 210, 50, 50, 50])]
    story += [Spacer(1, 16), _p("UK credits: 120 credits per year of full-time study. Pass mark 40%. Marks shown are first-attempt marks unless the module is marked as a "
                                "resit; a resit mark is capped at 40%.", 8), Spacer(1, 8),
              _p("Credits passed to date: 180      Progression: eligible to continue      Classification: not yet awarded".replace("  ", "  "), 9), Spacer(1, 8),
              _p("-- End of transcript --", 8, align="center")]
    _build(path, story)


def generate_ects(path: str) -> None:
    head = table([[[_p("Technische Hochschule Rheinfeld", 16, bold=True), _p("Transcript of Records  /  Notenspiegel", 10)]]], [WIDTH],
                 [("BACKGROUND", (0, 0), (-1, -1), hexcolor("#E8EEF4")), ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 8),
                  ("BOTTOMPADDING", (0, 0), (-1, -1), 8)])
    story = [head, Spacer(1, 8),
             _p("Name: Lukas Brandt     Matriculation no.: 4471920     Date of birth: 17.08.2003     Degree programme: B.Sc. Informatik".replace("  ", "  "), 9), Spacer(1, 8),
             _p("Issued: 03.03.2026     Language of instruction: English".replace("  ", "  "), 9)]
    terms = []
    for c in ECTS.courses:
        if c.term not in terms:
            terms.append(c.term)
    for term in terms:
        data = [_header_row(["Module no.", "Module", "ECTS", "Grade", "Exam date"])]
        for n, r in enumerate([c for c in ECTS.courses if c.term == term]):
            date = f"{10 + n * 3:02d}.0{'2' if term.startswith('Winter') else '7'}.2024"
            data.append([_p(r.code), _p(r.title), _p(r.credits, align="right"), _p(r.grade, align="right"), _p(date, align="right")])
        story += [Spacer(1, 14), _p(term, bold=True), Spacer(1, 8), _grid(data, [60, WIDTH - 210, 40, 40, 70])]
    story += [Spacer(1, 16), _p("Grading scale: 1,0 (very good) to 4,0 (sufficient); 5,0 = not passed. ECTS credits: 30 per semester.", 8), Spacer(1, 8),
              _p("Total ECTS credits earned: 48      Average grade: 1,9".replace("  ", "  "), 9)]
    _build(path, story)


def generate_flat(path: str) -> None:
    term_names = {"FA22": "Fall 2022", "SP23": "Spring 2023", "FA23": "Fall 2023", "SP24": "Spring 2024"}  # noqa: F841 (kept from the C# source)
    regular = [c for c in FLAT.courses if c.term is not None]

    def flat_table(rows):
        data = [_header_row(["Term", "Subj", "Cat#", "Course title", "Credits", "Grade"], ["left", "left", "left", "left", "right", "right"])]
        for r in rows:
            parts = r.code.split(" ")
            data.append([_p(r.term), _p(parts[0]), _p(parts[1]), _p(r.title), _p(r.credits, align="right"), _p(r.grade, align="right")])
        return _grid(data, [40, 44, 40, WIDTH - 208, 48, 36])

    story = [_p("Degree sought: B.S. Biology        Admitted: Fall 2022        Printed: 02-Mar-2026".replace("  ", "  "), 8), Spacer(1, 6),
             flat_table(regular[:9]), PageBreak(), _p("(continued)", 8, italic=True), flat_table(regular[9:]), Spacer(1, 10),
             _p("Transfer Credit Accepted", bold=True), _p("Lakeview Community College (articulated 2022)", 8)]
    data = []
    for r in [c for c in FLAT.courses if c.term is None]:
        parts = r.code.split(" ")
        data.append([_p(""), _p(parts[0]), _p(f"{parts[1]}  {r.title}".replace("  ", "  ")), _p(r.credits, align="right"), _p(r.grade, align="right")])
    story += [table(data, [60, 60, WIDTH - 210, 50, 40]), Spacer(1, 8),
              _p("Cumulative: Attempted 60.00  Earned 60.00  GPA 3.12  (transfer credit is not included in GPA)", 8), Spacer(1, 4),
              _p("*** End of record ***", 8, align="center")]

    def decorate(c: Canvas, page: int, total: int) -> None:
        """Repeats on every page, like a real registrar printout."""
        top = A4[1] - MARGIN
        c.saveState()
        c.setFont("Helvetica-Bold", 11)
        c.drawString(MARGIN, top - 11, "CEDAR VALLEY UNIVERSITY  -  OFFICIAL TRANSCRIPT")
        c.setFont("Helvetica", 8)
        c.drawString(MARGIN, top - 25, f"Student: Marcus T. Okoye   ID: 1000-5521-88   Level: Undergraduate   Page {page} of {total}")
        c.setLineWidth(0.5)
        c.line(MARGIN, top - 31, A4[0] - MARGIN, top - 31)
        c.restoreState()

    _build(path, story, top_margin=MARGIN + 42, canvasmaker=numbered_canvas(decorate))
