"""Port of EmailPreview.cs. Previews of the emails, written as .html and .txt files so they can be opened and read. Nothing is saved to the database
and nothing is sent.
  --preview-packet <case id> [folder]   the evaluator packet(s) of a real case, exactly as they would be sent
  --preview-emails [folder]             the other emails (read-back, reminder, receipt, syllabus request and acknowledgement, status update) with sample values
Both accept  --templates <folder>  to render with template files (<key>.html / <key>.txt) instead of the ones in the database, to try a new wording
before it is saved."""
from __future__ import annotations

import dataclasses
import os
from pathlib import Path
from typing import Any

from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.mail import template_renderer


class FolderTemplates(EmailTemplateRepository):
    """Templates from a folder where a file exists, otherwise from the database."""

    def __init__(self, factory: Any, folder: str | os.PathLike) -> None:
        super().__init__(factory)
        self._folder = Path(folder)

    def get(self, key: str):
        template = super().get(key)
        html = self._folder / (key + ".html")
        text = self._folder / (key + ".txt")
        if html.is_file():
            template = dataclasses.replace(template, html_template=html.read_text(encoding="utf-8"))
        if text.is_file():
            template = dataclasses.replace(template, text_template=text.read_text(encoding="utf-8"))
        return template


def packet(stage: Any, case_id: str, folder: str | os.PathLike) -> int:
    messages = stage.preview(case_id)
    if not messages:
        print(f"{case_id}: no course with a recommendation to show (is the case id right?).")
        return 1
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for n, m in enumerate(messages, start=1):
        stem = folder / f"{case_id}-packet-{n}"
        attachments = m.attachments or []
        Path(str(stem) + ".html").write_text(m.html_body or "", encoding="utf-8")
        Path(str(stem) + ".txt").write_text(f"To: {m.to}\nSubject: {m.subject}\nAttachments: {', '.join(a.file_name for a in attachments)}\n\n{m.text_body}", encoding="utf-8")
        print(f"{stem}.html  (to {m.to}; subject: {m.subject}; {len(attachments)} attachment(s))")
    return 0


def _d(**pairs: Any) -> dict[str, Any]:
    return dict(pairs)


def samples(templates: Any, folder: str | os.PathLike) -> int:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)

    def write(name: str, key: str, model: dict[str, Any]) -> None:
        t = templates.get(key)
        r = template_renderer.render(t.subject_template, t.text_template, t.html_template, model)
        (folder / (name + ".html")).write_text(r.html or "", encoding="utf-8")
        (folder / (name + ".txt")).write_text(f"Subject: {r.subject}\n\n{r.text}", encoding="utf-8")
        print(f"{folder / name}.html  ({r.subject})")

    def line(label: str, course: str, text: str, tone: str) -> dict[str, Any]:
        return _d(label=label, course=course, text=text, tone=tone)

    mailto = "mailto:bu.transfer.intake@gmail.com?subject=Re%3A%20%5BBU-TC-2026-0088%5D&body=CONFIRM"

    # the evaluator's read-back, final note, and "could not read" help
    lines = [line("C1", "CIS 210 Data Structures", "APPROVE CAS CS 112 (4 BU credits)", "green"),
             line("C2", "MATH 150 Calculus", "ELECTIVE credit, 3 credits, no BU equivalent", "amber"),
             line("C3", "ART 100 Drawing", "NO CREDIT (reason: content does not match a BU course)", "red")]
    write("readback", "decision_confirm", _d(subject="Re: [BU-TC-2026-0088][DEC-1.1.abc] Decision needed", evaluator_name="Dr. Casey Morgan", case_id="BU-TC-2026-0088",
                                              decisions=lines, errors=["C4: APPROVE (no BU course given)"], waiting=["C5: BIOL 220 Cell and Genetic Biology"],
                                              final=False, from_text=False, notes=[], mailto_confirm=mailto))
    write("recorded", "decision_confirm", _d(subject="Re: [BU-TC-2026-0088] Decision needed", evaluator_name="Dr. Casey Morgan", case_id="BU-TC-2026-0088", decisions=lines,
                                              errors=[], waiting=[], final=True, from_text=False, notes=["The student has been told."], mailto_confirm=""))

    write("reminder", "evaluator_reminder", _d(
        case_id="BU-TC-2026-0088", token="DEC-1.1.abc", student_name="Jordan A. Lee", department="Biology", evaluator_name="Dr. Casey Morgan", days=3, final=False,
        original_subject="[BU-TC-2026-0088][DEC-1.1.abc] Decision needed: Jordan A. Lee, Biology (2 courses)",
        waiting=[_d(label="C1", code="BIOL 220", title="Cell and Genetic Biology"), _d(label="C2", code="BIOL 240", title="Genetics Laboratory")]))

    # student emails
    write("receipt", "receipt", _d(first_name="Jordan", case_id="BU-TC-2026-0088", received_date="October 30, 2026",
                                    files=[_d(name="Lakeshore_CC_Transcript_Jordan_Lee.pdf", size="212 KB"), _d(name="Harbor_College_Transcript_Jordan_Lee.pdf", size="187 KB")],
                                    skipped_files=[_d(name="notes.exe", reason="programs are not accepted")]))
    school = "Lakeshore Community College"
    write("syllabus-request", "syllabus_request", _d(
        subject="[BU-TC-2026-0088] Transfer credit evaluation", first_name="Jordan", case_id="BU-TC-2026-0088", example="BIOL 220", any_new_school=False, new_schools="",
        matched=[_d(code="MATH 151", title="Calculus I", school=school, bu_course="CAS MA 123", bu_title="Calculus I", bu_credits="4")],
        groups=[_d(school=school, courses=[_d(code="BIOL 220", title="Cell and Genetic Biology", term="Spring 2026"), _d(code="CIS 210", title="Data Structures", term="Fall 2025")])]))

    def course(code: str, title: str) -> dict[str, Any]:
        return _d(code=code, title=title, school=school)

    write("syllabus-received-partial", "syllabus_received", _d(
        subject="Re: [BU-TC-2026-0088]", first_name="Jordan", case_id="BU-TC-2026-0088", example="CIS 210",
        received=[_d(code="BIOL 220", title="Cell and Genetic Biology", school=school, what="the file BIOL 220.pdf")],
        unmatched=[_d(name="syllabus_final.pdf")], loose_links=[], skipped=[], missing=[course("CIS 210", "Data Structures")]))
    write("syllabus-received-complete", "syllabus_received", _d(
        subject="Re: [BU-TC-2026-0088]", first_name="Jordan", case_id="BU-TC-2026-0088", example="CIS 210",
        received=[_d(code="BIOL 220", title="Cell and Genetic Biology", school=school, what="the file BIOL 220.pdf"),
                  _d(code="CIS 210", title="Data Structures", school=school, what="the file CIS 210.pdf")],
        unmatched=[], loose_links=[], skipped=[], missing=[]))
    write("status-update", "status_update", _d(
        subject="[BU-TC-2026-0088] Transfer credit evaluation", first_name="Jordan", case_id="BU-TC-2026-0088", intro="a BU faculty member has decided some of your courses.",
        headline="2 of 5 courses decided", secured_credits="7", program="Computer Science",
        deadline_line="BU's one-year deadline for transfer credit is September 1, 2027, 306 days away.",
        secured=["CIS 210 Data Structures (Lakeshore Community College) -> CAS CS 112 Introduction to Computer Science 2, 4 credits",
                 "MATH 150 Calculus (Lakeshore Community College) -> elective credit, 3 credits"],
        pending=["BIOL 220 Cell and Genetic Biology: with a BU faculty member for 2 days (usually about 5 working days)",
                 "ENGL 101 Composition: waiting for your syllabus for 3 days"],
        not_accepted=["ART 100 Drawing (Lakeshore Community College): the BU faculty member did not approve credit (content does not match a BU course)"],
        progress=["CAS CS 112 Introduction to Computer Science 2 (core requirement): satisfied by transfer credit", "CAS CS 330 must be taken at BU (not transferable)"]))
    return 0


def _arg(args: list[str], flag: str, offset: int) -> str | None:
    if flag not in args:
        return None
    i = args.index(flag) + offset
    v = args[i] if 0 <= i < len(args) else None
    return v if v and not v.startswith("--") else None


def run(container: Any, args: list[str]) -> int:
    """--preview-packet <case id> [folder] / --preview-emails [folder] (the --templates override is applied when the container is built)."""
    import tempfile

    default_folder = os.path.join(tempfile.gettempdir(), "bu-email-preview")
    if "--preview-emails" in args:
        return samples(container.email_template_repository, _arg(args, "--preview-emails", 1) or default_folder)
    case_id = _arg(args, "--preview-packet", 1)
    if case_id is None:
        print("Usage: --preview-packet <case id> [folder] [--templates <folder>]")
        return 0
    return packet(container.packet_stage, case_id, _arg(args, "--preview-packet", 2) or default_folder)
