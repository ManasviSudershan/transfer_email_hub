"""Port of ContentEval.cs. Task 3.8 evaluation with the real model (6 parser calls): the genuine transcripts must pass, and each kind of wrong document must
be held with a clear message. The roster name is what the admission record says, passed in separately for each case. Run with: --content-test"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from transfer_agent.domain.files import file_hash
from transfer_agent.domain.parsing import content_check
from transfer_agent.domain.parsing.content_check import ContentOutcome
from transfer_agent.cli.diagnostics._common import Checker, attr, enum_is, exit_code, require_repo_root


def run_checks(analyzer: Any, directory: str | Path) -> bool:
    t = Checker()
    check = t.check
    directory = Path(directory)

    def verdict(file: str, roster: str):
        data = (directory / file).read_bytes()
        a = analyzer.analyze(data, file, file_hash.sha256_hex(data))
        if enum_is(a.kind, "Unsupported"):
            return content_check.not_readable_yet(file)
        return content_check.evaluate(file, enum_is(a.kind, "Scanned"), a.transcript, a.report, roster)

    print("-- genuine transcripts, in the student's own name, pass untouched")
    lakeshore = verdict("Lakeshore_CC_Transcript_Jordan_Lee.pdf", "Jordan Lee")
    check(lakeshore.passed, "Lakeshore transcript for Jordan Lee", f"{lakeshore.outcome.name}: {lakeshore.internal_reason}")
    harbor = verdict("Harbor_College_Transcript_Jordan_Lee.pdf", "Jordan Lee")
    check(harbor.passed, 'Harbor transcript, printed as "Lee, Jordan A.", for Jordan Lee', f"{harbor.outcome.name}: {harbor.internal_reason}")

    print("-- someone else's transcript is held for a person")
    riley = verdict("Northfield_State_Transcript_Riley_Parker.pdf", "Jordan Lee")
    check(riley.outcome == ContentOutcome.NameMismatch and riley.needs_person and riley.ask_student and not riley.retain,
          "Riley Parker's transcript sent by Jordan Lee", riley.outcome.name)
    check("Riley" in riley.student_message and "Jordan" not in riley.student_message and "If your name has changed" in riley.student_message,
          "the student is told whose name is on it, not what the record says, and that a changed name is a valid reason")
    print(f"   the student reads: {riley.student_message}")
    swapped = verdict("Lakeshore_CC_Transcript_Jordan_Lee.pdf", "Priya Nair")
    check(swapped.outcome == ContentOutcome.NameMismatch, "Jordan Lee's transcript sent by Priya Nair", swapped.outcome.name)

    print("-- documents that are not transcripts")
    syllabus = verdict("NSU_CS112_Syllabus.pdf", "Jordan Lee")
    check(syllabus.outcome == ContentOutcome.NotATranscript and syllabus.ask_student and "course syllabus" in syllabus.student_message,
          "a course syllabus sent as a transcript", syllabus.outcome.name)
    print(f"   the student reads: {syllabus.student_message}")
    menu = verdict("Cafe_Weekly_Menu.pdf", "Jordan Lee")
    check(menu.outcome in (ContentOutcome.NotATranscript, ContentOutcome.NoCourses) and menu.ask_student, "an unrelated page (a cafe menu)", menu.outcome.name)
    blank = verdict("Blank_Page.pdf", "Jordan Lee")
    check(blank.outcome == ContentOutcome.Scanned and blank.needs_person, "a blank page has no text, so a person looks at it", blank.outcome.name)

    print("-- files the system cannot read yet are kept for a person, never rejected")
    scan = verdict("Lakeshore_CC_Transcript_Jordan_Lee_SCAN.pdf", "Jordan Lee")
    check(scan.outcome == ContentOutcome.Scanned and scan.needs_person and not scan.ask_student and scan.retain,
          "a photographed transcript (a PDF that is only a picture)", scan.outcome.name)
    word = content_check.not_readable_yet("transcript.docx")
    check(word.needs_person and not word.ask_student, "a Word file")

    print("ALL PASS" if t.failures == 0 else f"{t.failures} FAILED")
    return t.failures == 0


def run(container: Any, args: list[str]) -> int:
    attr(container, "schema_migrator").apply()
    root = require_repo_root()
    if root is None:
        return 0
    analyzer = attr(container, "document_analyzer", "live_document_analyzer")
    return exit_code(run_checks(analyzer, root / "data" / "synthetic" / "transcripts"))
