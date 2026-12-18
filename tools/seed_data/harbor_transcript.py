"""Port of HarborTranscript.cs: quarter-system college. Deliberately a different layout and vocabulary (Quarter Units, Subj/Crs No.)
so the parser cannot rely on one template."""
from __future__ import annotations

from reportlab.lib.pagesizes import letter
from reportlab.platypus import HRFlowable, KeepTogether, SimpleDocTemplate, Spacer

from . import case_a_data as d
from ._pdf import P, Seal, Signature, footer_decorator, hexcolor, numbered_canvas, table

MAROON = "#6B1F2B"
CREAM = "#FAF5EE"
RULE = "#C9B8A8"
TR = "Times-Roman"


def generate(path: str) -> None:
    terms = d.HARBOR
    allc = [c for t in terms for c in t.courses]
    s = d.HARBOR_STUDENT
    margin = 40
    width = letter[0] - 2 * margin
    story = [
        P("HARBOR COLLEGE", 22, bold=True, color=MAROON, align="center", font=TR),
        P("Admissions & Records", 11, italic=True, align="center", font=TR, color="#222222"),
        P("910 Harbor View Road, Port Haven, WA 98000   |   Tel (555) 010-7788   |   Records Fax (555) 010-7789", 8.5, align="center", font=TR, color="#222222"),
        Spacer(1, 6), HRFlowable(width="100%", thickness=2, color=hexcolor(MAROON), spaceAfter=1, spaceBefore=0),
        HRFlowable(width="100%", thickness=0.5, color=hexcolor(MAROON), spaceAfter=6, spaceBefore=0),
        P("STUDENT ACADEMIC RECORD - OFFICIAL COPY", 11, bold=True, align="center", font=TR, color="#222222"), Spacer(1, 12),
    ]

    def lab(label, value):
        return P(f"<b>{label}  </b>" + value.replace("&", "&amp;"), 10.5, font=TR, color="#222222", raw=True)
    info = table([[lab("NAME:", s.full_name), lab("STUDENT NO.:", s.student_id)], [lab("BIRTH DATE:", "14 Mar 2005"), lab("CLASS:", s.program)],
                  [lab("FIRST ATTENDED:", "Winter Quarter 2026"), lab("RECORD PRINTED:", "07 Aug 2026")]],
                 [width / 2, width / 2], [("BACKGROUND", (0, 0), (-1, -1), hexcolor(CREAM)), ("BOX", (0, 0), (-1, -1), 0.5, hexcolor(RULE)),
                                          ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
                                          ("TOPPADDING", (0, 0), (-1, 0), 10), ("BOTTOMPADDING", (0, -1), (-1, -1), 10)])
    story += [info, Spacer(1, 12)]

    for term in terms:
        head = table([[P(term.name.upper(), 10.5, bold=True, color=MAROON, font=TR), P(f"Quarter dates: {term.dates}", 9, italic=True, align="right", font=TR, color="#222222")]],
                     [width * 0.6, width * 0.4])
        rows = [[P(lbl, 8.5, bold=True, align="right" if right else "left", font=TR, color="#222222")
                 for lbl, right in (("SUBJ", False), ("CRS NO.", False), ("COURSE TITLE", False), ("QTR UNITS", True), ("GRADE", True), ("GRD PTS", True))]]
        for c in term.courses:
            rows.append([P(c.subject, 10.5, font=TR, color="#222222"), P(c.number, 10.5, font=TR, color="#222222"), P(c.title, 10.5, font=TR, color="#222222"),
                         P(d.fmt(c.credits, 1), 10.5, font=TR, color="#222222", align="right"), P(c.grade, 10.5, bold=True, font=TR, color="#222222", align="right"),
                         P(d.fmt(d.Grades.quality_points(c), 1), 10.5, font=TR, color="#222222", align="right")])
        cmds = [("LINEABOVE", (0, 0), (-1, 0), 1, hexcolor(MAROON)), ("LINEBELOW", (0, 0), (-1, 0), 1, hexcolor(MAROON)),
                ("TOPPADDING", (0, 0), (-1, 0), 3), ("BOTTOMPADDING", (0, 0), (-1, 0), 3)]
        for i in range(1, len(rows)):
            cmds += [("TOPPADDING", (0, i), (-1, i), 4), ("BOTTOMPADDING", (0, i), (-1, i), 4)]
        tbl = table(rows, [44, 54, width - 256, 58, 44, 56], cmds)
        u = sum(c.credits for c in term.courses)
        foot = table([[P(f"Quarter GPA {d.fmt(d.Grades.gpa(term.courses), 2)}    Units attempted {d.fmt(u, 1)}    Units earned {d.fmt(u, 1)}    "
                         f"Grade points {d.fmt(sum(d.Grades.quality_points(c) for c in term.courses), 1)}", 9.5, align="right", font=TR, color="#222222")]],
                     [width], [("LINEABOVE", (0, 0), (-1, 0), 0.5, hexcolor(RULE)), ("TOPPADDING", (0, 0), (-1, 0), 3)])
        story += [KeepTogether([head, Spacer(1, 2), tbl, Spacer(1, 4), foot]), Spacer(1, 12)]

    cum = table([[P(f"<b>CUMULATIVE TOTALS (HARBOR COLLEGE):  </b>Quarter units attempted {d.fmt(sum(c.credits for c in allc), 1)}  |  "
                    f"Quarter units earned {d.fmt(sum(c.credits for c in allc), 1)}  |  Cumulative GPA {d.fmt(d.Grades.gpa(allc), 2)}", 10.5, font=TR, color="#222222", raw=True)]],
                [width], [("BACKGROUND", (0, 0), (-1, -1), hexcolor(CREAM)), ("BOX", (0, 0), (-1, -1), 0.5, hexcolor(RULE)),
                          ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)])
    story += [cum, Spacer(1, 12),
              P("Transfer work recorded: none.   Standing: Satisfactory.   No holds on this record.", 9.5, font=TR, color="#222222"), Spacer(1, 12)]

    expl = [P("EXPLANATION OF RECORD", 9, bold=True, font=TR, color="#222222"),
            P("Harbor College operates on the quarter system (three 11-week quarters plus summer). Credit is expressed in quarter units. Grades: A 4.0, A- 3.7, "
              "B+ 3.3, B 3.0, B- 2.7, C+ 2.3, C 2.0, C- 1.7, D 1.0, F 0.0. W = withdrawal, no grade points. Computer Science courses numbered 1-99 are "
              "college-level and transferable.", 8.5, font=TR, color="#222222")]
    sig = [Signature(120, 34), table([[P("Registrar, Admissions & Records", 8.5, font=TR, color="#222222")]], [150], [("LINEABOVE", (0, 0), (-1, 0), 0.5, hexcolor("#000000"))]),
           P("M. Okafor", 8, font=TR, color="#55606E")]
    story += [table([[expl, sig, Seal("HARBOR", "EST. 1962", MAROON, 76)]], [width - 246, 160, 86], [("LEFTPADDING", (1, 0), (1, 0), 10)]), Spacer(1, 12),
              P("- - - - End of Record - - - -", 9, italic=True, align="center", font=TR, color="#222222")]

    doc = SimpleDocTemplate(path, pagesize=letter, leftMargin=margin, rightMargin=margin, topMargin=margin, bottomMargin=margin + 14, title="Harbor transcript")
    doc.build(story, canvasmaker=numbered_canvas(footer_decorator("Synthetic sample document for software testing. Not an official record.", 7.5, "#7A6F66",
                                                                    letter[0], margin, extra="Record 114597-W26   |   ", rule_color=RULE, y=margin - 6)))
