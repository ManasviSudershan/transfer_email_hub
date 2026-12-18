"""Port of Parsing/ContentCheck.cs (task 3.8): is this document really a transcript, and is it this student's?"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from transfer_agent.domain.parsing.name_matcher import NameMatch, compare as compare_names
from transfer_agent.domain.parsing.parse_validator import ParseReport
from transfer_agent.domain.parsing.parsed_transcript import ParsedTranscript


class ContentOutcome(Enum):
    Pass = 0
    NotATranscript = 1     # a syllabus, a receipt, a blank page, unrelated text
    NoCourses = 2                # transcript-like but nothing could be read from it
    Scanned = 3                     # a PDF with no text layer
    NotReadableYet = 4     # a Word file or a photo: no reader built yet
    SchoolUnknown = 5        # the institution is not printed in the document
    NameMissing = 6            # no student name on the document
    NameUncertain = 7        # only an initial or a prefix of the first name matches
    NameMismatch = 8          # another person's name
    NeedsLookingAt = 9     # a transcript, but some values failed their checks


@dataclass(frozen=True, slots=True)
class ContentVerdict:
    """student_message is plain English for the student and never contains anything from the admission record."""
    outcome: ContentOutcome
    student_message: str
    internal_reason: str
    needs_person: bool
    ask_student: bool
    retain: bool

    @property
    def passed(self) -> bool:
        return self.outcome == ContentOutcome.Pass


_SPLIT = re.compile(r"[\r\n\"<>]")


def _clean(name: str) -> str:
    """A file name is chosen by the sender: one line, no markup-looking characters, not too long."""
    s = " ".join(p for p in _SPLIT.split(name) if p).strip()
    return s[:80] if len(s) > 80 else s


def not_readable_yet(file_name: str) -> ContentVerdict:
    return ContentVerdict(
        ContentOutcome.NotReadableYet,
        f"\"{_clean(file_name)}\" is a type of file we cannot read automatically yet, so a person at BU will look at it. You do not need to do anything now.",
        "file type without a reader yet (Word or image)", needs_person=True, ask_student=False, retain=True)


def _ieq(a: str, b: str) -> bool:
    return a.upper() == b.upper()


def evaluate(file_name: str, looks_scanned: bool, t: ParsedTranscript | None, report: ParseReport | None, record_name: str) -> ContentVerdict:
    file = f"\"{_clean(file_name)}\""

    if looks_scanned:
        return ContentVerdict(
            ContentOutcome.Scanned,
            f"{file} looks like a scan or a photo. We cannot read those automatically yet, so a person at BU will look at it. You do not need to do anything now.",
            "no text layer; needs the scan path (3.6) or a person", needs_person=True, ask_student=False, retain=True)

    if t is None:
        return ContentVerdict(
            ContentOutcome.NoCourses, f"We could not read {file}. Please send your transcript again as a PDF or Word file.",
            "the document could not be parsed", needs_person=False, ask_student=True, retain=False)

    if not _ieq(t.document_type, "transcript"):
        msg = (f"{file} looks like a course syllabus, not a transcript. Please send your transcript. If we need a syllabus for a course later, we will ask for it separately."
               if _ieq(t.document_type, "syllabus")
               else f"{file} does not look like a transcript: we could not find courses and grades in it. Please send your transcript.")
        return ContentVerdict(ContentOutcome.NotATranscript, msg, f"document type is '{t.document_type}'",
                              needs_person=False, ask_student=True, retain=False)

    if len(t.courses) == 0:
        return ContentVerdict(
            ContentOutcome.NoCourses, f"We could not find any courses in {file}. Please check that it is the complete transcript and send it again.",
            "a transcript with no readable courses", needs_person=False, ask_student=True, retain=False)

    if t.institution is None or t.institution.strip() == "":
        return ContentVerdict(
            ContentOutcome.SchoolUnknown, f"We could not tell which school {file} is from. A person at BU will look at it.",
            "no institution name on the document", needs_person=True, ask_student=False, retain=False)

    m = compare_names(record_name, t.student_name)
    if m == NameMatch.Missing:
        return ContentVerdict(
            ContentOutcome.NameMissing,
            f"We could not find a student name on {file}. A person at BU will look at it; if you have a version that shows your name, you can send it.",
            "no student name on the document", needs_person=True, ask_student=True, retain=False)
    if m == NameMatch.Mismatch:
        return ContentVerdict(
            ContentOutcome.NameMismatch,
            f"The name on {file} ({t.student_name.strip()}) does not match the name in your admission record. If your name has changed, reply and tell us. Otherwise please send your own transcript. A person at BU will also look at this.",
            "the name on the document does not match the admission record (the name is not copied here: open the file)",
            needs_person=True, ask_student=True, retain=False)
    if m == NameMatch.Likely:
        return ContentVerdict(
            ContentOutcome.NameUncertain,
            f"The name on {file} ({t.student_name.strip()}) is close to the name in your admission record, but not the same. A person at BU will confirm it; you do not need to do anything now.",
            "only an initial or a prefix of the first name matches (the name is not copied here: open the file)",
            needs_person=True, ask_student=False, retain=False)

    # A doubt about the document itself holds the document. A doubt about one row holds only that row. When most rows fail, the reading itself is suspect.
    document_doubt = report is not None and any(f.course_index is None for f in report.review_flags)
    rows_in_doubt = len({f.course_index for f in report.review_flags if f.course_index is not None}) if report is not None else 0
    if document_doubt or rows_in_doubt * 2 > len(t.courses):
        return ContentVerdict(
            ContentOutcome.NeedsLookingAt, f"A person at BU is checking some details in {file}. You do not need to do anything now.",
            "values failed their checks: " + "; ".join(f"{f.scope} {f.field}: {f.reason}" for f in report.review_flags[:5]),
            needs_person=True, ask_student=False, retain=True)

    return ContentVerdict(ContentOutcome.Pass, "", "", needs_person=False, ask_student=False, retain=True)


class ContentCheck:
    not_readable_yet = staticmethod(not_readable_yet)
    evaluate = staticmethod(evaluate)
