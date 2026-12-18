"""Port of OtherDocuments.cs. Files that are NOT transcripts, for the content check (task 3.8): a syllabus, an unrelated page and a blank page."""
from __future__ import annotations

import os

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import SimpleDocTemplate, Spacer

from ._pdf import P


def _build(path: str, story: list) -> None:
    SimpleDocTemplate(path, pagesize=letter, leftMargin=50, rightMargin=50, topMargin=50, bottomMargin=50).build(story)


def generate(directory: str) -> None:
    story = [P("CS 112: Introduction to Computer Science II", 16, bold=True, space_after=6),
             P("Northfield State University  |  Fall semester  |  4 credits  |  Prerequisite: CS 111", 10, space_after=6),
             P("Instructor: (name omitted)    Office hours: Tuesday 2 to 4 pm    Lectures: Monday and Wednesday 10:00".replace("    ", "    "), 10, space_after=6),
             Spacer(1, 8), P("Learning outcomes", 10, bold=True, space_after=6),
             P("Students will implement and analyse fundamental data structures, apply recursion, and reason about the running time of algorithms.", 10, space_after=6),
             Spacer(1, 8), P("Weekly schedule", 10, bold=True, space_after=6)]
    for week in ("Week 1: Recursion and stacks", "Week 2: Linked lists", "Week 3: Trees and traversal", "Week 4: Hash tables", "Week 5: Midterm review",
                 "Week 6: Graphs and shortest paths"):
        story.append(P(week, 10, space_after=6))
    story += [Spacer(1, 8), P("Assessment", 10, bold=True, space_after=6),
              P("Four programming assignments (40%), midterm exam (25%), final exam (35%).", 10, space_after=6),
              P("Textbook: Data Structures in Java, 6th edition.", 10)]
    _build(os.path.join(directory, "NSU_CS112_Syllabus.pdf"), story)

    story = [P("Lakeview Cafe: Weekly Lunch Menu", 16, bold=True, space_after=6)]
    for line in ("Monday: tomato soup and a cheese sandwich", "Tuesday: vegetable curry with rice", "Wednesday: chicken salad wrap", "Thursday: pasta with roasted peppers",
                 "Friday: fish tacos and a side salad", "Open 11:30 to 14:00. Coffee and tea are free with any lunch."):
        story.append(P(line, 11, space_after=6))
    _build(os.path.join(directory, "Cafe_Weekly_Menu.pdf"), story)

    # a page with no text at all
    c = Canvas(os.path.join(directory, "Blank_Page.pdf"), pagesize=letter)
    c.showPage()
    c.save()
