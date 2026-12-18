from decimal import Decimal

import pytest

from transfer_agent.domain.parsing import content_check
from transfer_agent.domain.parsing.content_check import ContentOutcome
from transfer_agent.domain.parsing.name_matcher import NameMatch, compare, tokens
from transfer_agent.domain.parsing.parse_validator import FlagSeverity, ParseFlag, ParseReport
from transfer_agent.domain.parsing.parsed_transcript import FieldConfidence, ParsedCourse, ParsedTranscript

# ---------- NameMatcherTests ----------


@pytest.mark.parametrize("record,document", [
    ("Jordan Lee", "Jordan A. Lee"),
    ("Jordan Lee", "Lee, Jordan A."),
    ("Jordan Lee", "LEE JORDAN"),
    ("Jordan Lee", "  jordan   lee  "),
    ("Jordan Alexander Lee", "Jordan Lee"),
    ("Jordan Lee", "Jordan Alexander Lee"),
    ("Jose Garcia", "José García"),
    ("Zoe Muller", "Zoë Müller"),
    ("Anna Schmidt-Weber", "Anna Schmidt Weber"),
    ("Anna Weber", "Anna Schmidt-Weber"),
    ("Sean OBrien", "Sean O'Brien"),
    ("Jordan Lee", "Jordan Lee Jr."),
    ("Jordan Lee", "Dr. Jordan Lee"),
    ("Priya Nair", "Nair Priya"),
])
def test_the_same_person_written_differently_matches(record, document):
    assert compare(record, document) == NameMatch.Match


@pytest.mark.parametrize("record,document", [
    ("Jordan Lee", "J. Lee"),
    ("Jordan Lee", "Lee, J"),
    ("Jonathan Lee", "Jon Lee"),
    ("Jon Lee", "Jonathan Lee"),
])
def test_a_close_but_not_certain_name_is_likely_and_a_person_confirms(record, document):
    assert compare(record, document) == NameMatch.Likely


@pytest.mark.parametrize("record,document", [
    ("Jordan Lee", "Riley Parker"),
    ("Jordan Lee", "Jordan Parker"),
    ("Jordan Lee", "Anjali Lee"),
    ("Jordan Lee", "Jamie Lee"),
    ("Jordan Lee", "Jo Lee"),
    ("Jordan Alexander Lee", "Jordan Alexander Smith"),
    ("Maria Garcia Lopez", "Maria Garcia"),
])
def test_a_different_person_does_not_match(record, document):
    assert compare(record, document) == NameMatch.Mismatch


@pytest.mark.parametrize("document", [None, "", "   ", "12345"])
def test_no_name_on_the_document_is_missing(document):
    assert compare("Jordan Lee", document) == NameMatch.Missing


def test_a_single_word_record_name_must_appear_in_full():
    assert compare("Sukarno", "Sukarno") == NameMatch.Match
    assert compare("Sukarno", "Suharto") == NameMatch.Mismatch


def test_tokens_are_folded_and_ordered_first_name_first():
    assert tokens("Lee, Jordan A.") == ["jordan", "a", "lee"]
    assert tokens("José García") == ["jose", "garcia"]
    assert tokens(None) == []


# ---------- ContentCheckTests ----------

RECORD = "Jordan Lee"
SURE = FieldConfidence(0.99, 0.99, 0.99, 0.99, 0.99)


def transcript(type_="transcript", name="Jordan A. Lee", school="Lakeshore Community College", courses=2):
    return ParsedTranscript(type_, 0.99, school, 0.99, "semester", 0.95, name, 0.99, None,
                            [ParsedCourse(f"MATH {i}00", f"Course {i}", Decimal(4), "B", "Fall 2025", SURE) for i in range(1, courses + 1)])


def check(t, scanned=False, report=None, file="transcript.pdf"):
    return content_check.evaluate(file, scanned, t, report, RECORD)


def test_a_transcript_in_the_students_name_passes_with_nothing_to_say():
    v = check(transcript(), report=ParseReport([]))
    assert v.passed
    assert v.student_message == ""
    assert not v.needs_person
    assert not v.ask_student
    assert v.retain


def test_info_flags_alone_do_not_stop_a_good_transcript():
    assert check(transcript(), report=ParseReport([ParseFlag("document", None, "calendar", "unknown", FlagSeverity.Info, None)])).passed


def test_a_syllabus_sent_as_a_transcript_is_held_and_the_student_is_asked_for_the_transcript():
    v = check(transcript(type_="syllabus"), file="CS112_syllabus.pdf")
    assert v.outcome == ContentOutcome.NotATranscript
    assert v.ask_student
    assert not v.retain
    assert "\"CS112_syllabus.pdf\" looks like a course syllabus, not a transcript" in v.student_message
    assert "separately" in v.student_message


def test_unrelated_text_is_not_a_transcript():
    v = check(transcript(type_="other", courses=0))
    assert v.outcome == ContentOutcome.NotATranscript
    assert "does not look like a transcript" in v.student_message


def test_a_transcript_with_no_readable_courses_is_reported_as_such():
    v = check(transcript(courses=0))
    assert v.outcome == ContentOutcome.NoCourses
    assert v.ask_student


def test_a_document_that_could_not_be_parsed_at_all_asks_for_a_resend():
    v = check(None)
    assert v.outcome == ContentOutcome.NoCourses
    assert "send your transcript again" in v.student_message


def test_another_persons_transcript_is_held_for_a_person_and_its_data_is_not_kept():
    v = check(transcript(name="Riley M. Parker"))
    assert v.outcome == ContentOutcome.NameMismatch
    assert v.needs_person
    assert v.ask_student
    assert not v.retain
    assert "Riley M. Parker" in v.student_message
    assert "does not match the name in your admission record" in v.student_message
    assert "If your name has changed" in v.student_message


def test_the_message_to_the_student_never_reveals_the_name_in_the_record():
    for name in ["Riley M. Parker", None, "J. Lee"]:
        v = check(transcript(name=name))
        assert "Jordan" not in v.student_message
        assert "Lee" not in v.student_message.replace("J. Lee", "")


def test_a_document_without_a_name_goes_to_a_person():
    v = check(transcript(name=None))
    assert v.outcome == ContentOutcome.NameMissing
    assert v.needs_person


def test_an_initial_only_match_is_confirmed_by_a_person_without_bothering_the_student():
    v = check(transcript(name="J. Lee"))
    assert v.outcome == ContentOutcome.NameUncertain
    assert v.needs_person
    assert not v.ask_student


def test_a_scan_goes_to_a_person_until_the_scan_path_exists():
    v = check(None, scanned=True)
    assert v.outcome == ContentOutcome.Scanned
    assert v.needs_person
    assert not v.ask_student
    assert v.retain


def test_a_word_file_or_photo_is_kept_for_a_person_and_the_student_is_not_asked_to_resend():
    v = content_check.not_readable_yet("transcript.docx")
    assert v.outcome == ContentOutcome.NotReadableYet
    assert v.needs_person
    assert not v.ask_student
    assert v.retain
    assert "\"transcript.docx\"" in v.student_message


def test_internal_reasons_never_copy_a_name_from_the_document():
    assert "Riley" not in check(transcript(name="Riley M. Parker")).internal_reason
    assert "Lee" not in check(transcript(name="J. Lee")).internal_reason


def test_a_document_with_no_school_goes_to_a_person():
    assert check(transcript(school=None)).outcome == ContentOutcome.SchoolUnknown


def test_a_failed_value_on_one_row_holds_only_that_row_not_the_document():
    report = ParseReport([ParseFlag("course 2", 2, "grade", "this text does not appear in the document", FlagSeverity.Review, "A")])
    assert check(transcript(courses=4), report=report).outcome == ContentOutcome.Pass


def test_a_document_level_doubt_holds_the_document():
    report = ParseReport([ParseFlag("document", None, "credit_totals", "the extracted credits add up to 7, but the document's own totals say 8", FlagSeverity.Review, "7")])
    assert check(transcript(), report=report).outcome == ContentOutcome.NeedsLookingAt


def test_failed_checks_on_most_rows_go_to_a_person_and_the_reasons_are_kept_for_staff():
    report = ParseReport([ParseFlag("course 2", 2, "grade", "this text does not appear in the document", FlagSeverity.Review, "A")])
    v = check(transcript(courses=1), report=report)
    assert v.outcome == ContentOutcome.NeedsLookingAt
    assert "course 2 grade" in v.internal_reason
    assert "grade" not in v.student_message   # the student only hears that someone is looking


def test_a_wrong_document_type_is_reported_before_the_name_is_looked_at():
    assert check(transcript(type_="syllabus", name="Someone Else")).outcome == ContentOutcome.NotATranscript


def test_a_name_mismatch_wins_over_failed_value_checks():
    report = ParseReport([ParseFlag("document", None, "credit_totals", "x", FlagSeverity.Review, None)])
    assert check(transcript(name="Riley Parker"), report=report).outcome == ContentOutcome.NameMismatch


def test_a_scan_is_judged_before_anything_else():
    assert check(transcript(type_="syllabus"), scanned=True).outcome == ContentOutcome.Scanned


def test_a_hostile_file_name_cannot_inject_lines_or_markup_into_the_message():
    v = check(transcript(type_="syllabus"), file="x.pdf\r\nBcc: victim@test.invalid <script>\"")
    assert "\r" not in v.student_message
    assert "\n" not in v.student_message
    assert "<" not in v.student_message


def test_a_very_long_file_name_is_shortened():
    v = check(transcript(type_="syllabus"), file="a" * 500 + ".pdf")
    assert len(v.student_message) < 300
