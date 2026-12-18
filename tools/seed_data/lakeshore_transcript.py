"""Port of LakeshoreTranscript.cs: semester-system community college. Layout: navy letterhead band, boxed student block, per-term tables."""
from __future__ import annotations

from reportlab.lib.pagesizes import letter
from reportlab.platypus import KeepTogether, SimpleDocTemplate, Spacer

from . import case_a_data as d
from ._pdf import P, Seal, Signature, footer_decorator, hexcolor, numbered_canvas, table

NAVY = "#1F3A5F"
LIGHT = "#EEF2F7"
RULE = "#B8C2CF"
GREY = "#55606E"


def generate(path: str) -> None:
    terms = d.LAKESHORE
    allc = [c for t in terms for c in t.courses]
    s = d.LAKESHORE_STUDENT
    margin = 36
    width = letter[0] - 2 * margin
    story = []

    head = table([[[P("LAKESHORE COMMUNITY COLLEGE", 17, bold=True, color="#FFFFFF"),
                    P("Office of the Registrar  |  200 College Drive, Lakeshore, MA 02000  |  (555) 010-4120", 8.5, color="#D6DEE9")],
                   P("OFFICIAL ACADEMIC TRANSCRIPT", 9.5, bold=True, color="#FFFFFF", align="right")]],
                 [width - 150, 150], [("BACKGROUND", (0, 0), (-1, -1), hexcolor(NAVY)), ("VALIGN", (1, 0), (1, 0), "MIDDLE"),
                                      ("LEFTPADDING", (0, 0), (-1, -1), 14), ("RIGHTPADDING", (0, 0), (-1, -1), 14),
                                      ("TOPPADDING", (0, 0), (-1, -1), 14), ("BOTTOMPADDING", (0, 0), (-1, -1), 14)])
    story += [head, Spacer(1, 4),
              P("Calendar: Semester  |  Credit unit: semester credit hour  |  Letter grades, 4.0 scale", 8, color=GREY), Spacer(1, 10)]

    def pair(a, b, c2, dd):
        return [P(a, 8, bold=True, color=GREY), P(b), P(c2, 8, bold=True, color=GREY), P(dd)]
    block = table([pair("STUDENT NAME", s.full_name, "STUDENT ID", s.student_id), pair("DATE OF BIRTH", s.date_of_birth, "PROGRAM", s.program),
                   pair("ADMIT TERM", "Fall Semester 2025", "ENROLLMENT", "Part-time, matriculated"),
                   pair("DATE ISSUED", "08/11/2026", "TRANSCRIPT NO.", "LCC-T-2026-061233")],
                  [92, (width - 190) * 0.4, 98, (width - 190) * 0.6],
                  [("BACKGROUND", (0, 0), (-1, -1), hexcolor(LIGHT)), ("BOX", (0, 0), (-1, -1), 0.75, hexcolor(RULE)),
                   ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, 0), 10),
                   ("BOTTOMPADDING", (0, -1), (-1, -1), 10), ("TOPPADDING", (0, 1), (-1, -1), 2)])
    story += [block, Spacer(1, 10)]

    for term in terms:
        band = table([[P(term.name.upper(), 9.5, bold=True, color="#FFFFFF"), P(term.dates, 8.5, color="#D6DEE9", align="right")]],
                     [width * 0.6, width * 0.4], [("BACKGROUND", (0, 0), (-1, -1), hexcolor(NAVY)), ("LEFTPADDING", (0, 0), (-1, -1), 8),
                                                  ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)])
        rows = [[P(lbl, 8, bold=True, color=NAVY, align="right" if right else "left")
                 for lbl, right in (("COURSE", False), ("TITLE", False), ("CREDITS", True), ("GRADE", True), ("GRADE PTS", True), ("QUAL PTS", True))]]
        for c in term.courses:
            rows.append([P(c.code), P(c.title), P(d.fmt(c.credits, 2), align="right"), P(c.grade, bold=True, align="right"),
                         P(d.fmt(d.Grades.points_for(c.grade), 1), align="right"), P(d.fmt(d.Grades.quality_points(c), 2), align="right")])
        cmds = [("LINEBELOW", (0, 0), (-1, 0), 0.75, hexcolor(NAVY)), ("TOPPADDING", (0, 0), (-1, 0), 3), ("BOTTOMPADDING", (0, 0), (-1, 0), 3)]
        for i in range(1, len(rows)):
            cmds += [("LINEBELOW", (0, i), (-1, i), 0.25, hexcolor(RULE)), ("TOPPADDING", (0, i), (-1, i), 4), ("BOTTOMPADDING", (0, i), (-1, i), 4)]
        tbl = table(rows, [70, width - 282, 52, 44, 56, 60], cmds)
        cr = sum(c.credits for c in term.courses)
        summary = P(f"Term:  Attempted {d.fmt(cr, 2)}   Earned {d.fmt(cr, 2)}   Quality Points {d.fmt(sum(d.Grades.quality_points(c) for c in term.courses), 2)}"
                    f"   GPA {d.fmt(d.Grades.gpa(term.courses), 2)}", 8.5, bold=True, align="right")
        story += [KeepTogether([band, tbl, Spacer(1, 3), summary]), Spacer(1, 10)]

    cum = table([[P("CUMULATIVE (LAKESHORE COMMUNITY COLLEGE)", 9.5, bold=True, color=NAVY),
                  P(f"Attempted {d.fmt(sum(c.credits for c in allc), 2)}   Earned {d.fmt(sum(c.credits for c in allc), 2)}   Cumulative GPA {d.fmt(d.Grades.gpa(allc), 2)}",
                    9.5, bold=True, align="right")]],
                [width * 0.5, width * 0.5], [("BOX", (0, 0), (-1, -1), 0.75, hexcolor(NAVY)), ("LEFTPADDING", (0, 0), (-1, -1), 8),
                                             ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)])
    story += [cum, Spacer(1, 10),
              P("Transfer credit accepted from other institutions: none.   Academic standing: Good standing.", 8.5), Spacer(1, 10)]

    key = [P("GRADING KEY", 8, bold=True, color=NAVY),
           P("A 4.0   A- 3.7   B+ 3.3   B 3.0   B- 2.7   C+ 2.3   C 2.0   C- 1.7   D 1.0   F 0.0", 8),
           P("W Withdrawal   I Incomplete   P Pass   AU Audit. W, I, P and AU carry no grade points.", 8),
           P("One semester credit hour represents one hour of classroom instruction per week over a 15-week semester. Course numbers 100-299 are college-level.",
             8, color=GREY, space_before=6)]
    sig = [Signature(120, 34), table([[P("College Registrar", 8)]], [150], [("LINEABOVE", (0, 0), (-1, 0), 0.5, hexcolor("#000000"))]),
           P("Dana R. Whitfield", 8, color=GREY)]
    story += [KeepTogether([table([[key, sig, Seal("LAKESHORE", "EST. 1968", NAVY, 76)]], [width - 246, 160, 86], [("LEFTPADDING", (1, 0), (1, 0), 10)])]), Spacer(1, 10),
              P("*** END OF TRANSCRIPT ***", 8.5, bold=True, align="center")]

    doc = SimpleDocTemplate(path, pagesize=letter, leftMargin=margin, rightMargin=margin, topMargin=margin, bottomMargin=margin + 14,
                            title="Lakeshore transcript")
    doc.build(story, canvasmaker=numbered_canvas(footer_decorator("Synthetic sample document for software testing. Not an official record.", 7,
                                                                    "#7A8594", letter[0], margin, rule_color=RULE, y=margin - 4)))
