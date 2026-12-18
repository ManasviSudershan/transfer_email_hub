from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal as D

import pytest

from transfer_agent.domain.decisions import posted_command
from transfer_agent.domain.routing.auto_mail_detector import NORMAL
from transfer_agent.domain.routing.router import CaseTagStatus, InboundFacts, RouteAction, SenderRole, route_inbound
from transfer_agent.domain.status import status_report
from transfer_agent.domain.status.status_report import BuRequirement, CourseState, PostingRow, StatusCourse


def C(code, state, credits=None, bu=None, note=None, since=None):
    return StatusCourse(code, "Title " + code, "Lakeshore Community College", state, credits, bu, None if bu is None else "BU title", note, since)


# --- status ---

def test_courses_are_sorted_into_secured_pending_and_not_accepted_and_credit_is_added_up():
    s = status_report.build([
        C("A", CourseState.Secured, D(4), "CAS CS 111"), C("B", CourseState.Elective, D("2.66")), C("C", CourseState.Denied, note="no"),
        C("D", CourseState.NotEligible, note="grade"), C("E", CourseState.WithEvaluator), C("F", CourseState.AwaitingSyllabus),
        C("G", CourseState.NeedsStudent), C("H", CourseState.Reviewing)])
    assert len(s.secured) == 2
    assert len(s.not_accepted) == 2
    assert len(s.pending) == 4
    assert s.secured_credits == D("6.66")
    assert s.decided == 4
    assert s.total == 8
    assert not s.complete
    assert status_report.headline(s) == "4 of 8 courses decided"


def test_the_headline_says_when_everything_is_decided_or_there_is_nothing():
    assert status_report.headline(status_report.build([C("A", CourseState.Secured, D(4)), C("B", CourseState.Denied)])) == "All 2 courses decided"
    assert status_report.headline(status_report.build([])) == "No courses yet"
    assert status_report.headline(status_report.build([C("A", CourseState.WithEvaluator)])) == "0 of 1 course decided"


def test_pending_lines_say_what_is_needed_and_how_long_it_has_been():
    today = datetime(2026, 11, 10)
    assert status_report.pending_line(C("A", CourseState.AwaitingSyllabus, since=datetime(2026, 11, 1)), today) == "A Title A: waiting for your syllabus for 9 days"
    assert "with a BU faculty member since today" in status_report.pending_line(C("B", CourseState.WithEvaluator, since=today), today)
    assert "asked you a question" in status_report.pending_line(C("C", CourseState.NeedsStudent), today)
    assert "for 1 day " in status_report.pending_line(C("D", CourseState.WithEvaluator, since=today - timedelta(days=1)), today) + " "


def test_secured_lines_distinguish_a_bu_course_from_elective_credit():
    assert status_report.secured_line(
        StatusCourse("CIS 210", "Data Structures", "Lakeshore Community College", CourseState.Secured, D(4), "CAS CS 112", "BU title", None, None)
    ) == "CIS 210 Data Structures (Lakeshore Community College) -> CAS CS 112 BU title, 4 credits"
    assert status_report.secured_line(
        StatusCourse("CS 12", "Intro", "Harbor College", CourseState.Elective, D("2.66"), None, None, None, None)
    ) == "CS 12 Intro (Harbor College) -> elective credit, 2.66 credits"


# --- degree progress ---

CATALOG = [
    BuRequirement("CAS CS 111", "Intro 1", "Computer Science", "Core (Group A)"), BuRequirement("CAS CS 112", "Intro 2", "Computer Science", "Core (Group A)"),
    BuRequirement("CAS CS 320", "Languages", "Computer Science", "Group C (BU only)"), BuRequirement("CAS CS 350", "Systems", "Computer Science", "Group C (BU only)"),
    BuRequirement("CAS MA 123", "Calculus", "Mathematics", "Lower division"),
]


def test_the_degree_block_lists_satisfied_and_pending_requirements_of_the_program_and_what_must_be_taken_at_bu():
    lines = status_report.build_degree_progress("Computer Science", CATALOG, ["cas cs 112"], ["CAS CS 111"], "BU only")
    assert "CAS CS 112 Intro 2 (Core (Group A)): satisfied by transfer credit" in lines
    assert "CAS CS 111 Intro 1 (Core (Group A)): pending the faculty decision" in lines
    assert "CAS CS 320, CAS CS 350 must be taken at BU (not transferable)" in lines
    assert not any("CAS MA 123" in l for l in lines)  # another program


def test_a_course_that_is_both_satisfied_and_pending_is_shown_once_as_satisfied_and_no_program_means_no_block():
    lines = status_report.build_degree_progress("Computer Science", CATALOG, ["CAS CS 112"], ["CAS CS 112"], "BU only")
    assert len([l for l in lines if "CAS CS 112" in l]) == 1
    assert status_report.build_degree_progress(None, CATALOG, ["CAS CS 112"], [], "BU only") == []
    assert status_report.build_degree_progress("  ", CATALOG, [], [], "BU only") == []


# --- posting CSV ---

def Row(title="Data Structures", student="Jordan Lee"):
    return PostingRow("U10000001", student, "BU-TC-2026-0001", "Lakeshore Community College", "CIS 210", title, "Spring Semester 2026", D(4),
                      "CAS CS 112", "Intro 2", D(4), "T", "dr@bu.edu", datetime(2026, 11, 3), "evaluator decision")


def test_the_csv_has_a_header_and_one_line_per_course_with_the_agreed_columns():
    csv = status_report.posting_csv([Row()])
    lines = [l for l in csv.split("\r\n") if l != ""]
    assert len(lines) == 2
    assert lines[0] == "bu_id,student_name,case_id,transfer_school,transfer_course,transfer_title,term,transfer_credits,bu_course,bu_title,bu_credits_awarded,grade,approved_by,decision_date,decision_source"
    assert lines[1] == "U10000001,Jordan Lee,BU-TC-2026-0001,Lakeshore Community College,CIS 210,Data Structures,Spring Semester 2026,4,CAS CS 112,Intro 2,4.00,T,dr@bu.edu,2026-11-03,evaluator decision"


@pytest.mark.parametrize("value,expected", [
    ('=HYPERLINK("http://x")', '"\'=HYPERLINK(""http://x"")"'),
    ("+cmd|' /C calc'!A0", "'+cmd|' /C calc'!A0"),
    ("@SUM(A1)", "'@SUM(A1)"),
    ("-2+3", "'-2+3"),
    ("Plain, with comma", '"Plain, with comma"'),
    ('say "hi"', '"say ""hi"""'),
    ("two\nlines", "two lines"),
    ("-5", "-5"),
    ("", ""),
    (None, ""),
])
def test_a_cell_can_not_run_as_a_spreadsheet_formula_and_is_quoted_when_needed(value, expected):
    assert status_report.cell(value) == expected


def test_a_hostile_course_title_or_name_is_neutralised_in_the_file():
    csv = status_report.posting_csv([Row(title="=1+1", student="@evil")])
    assert ",'=1+1," in csv
    assert ",'@evil," in csv


# --- POSTED command ---

def test_posted_lines_are_read_from_the_staff_words_only_in_any_letter_case():
    ids = posted_command.parse("POSTED BU-TC-2026-0042\nposted bu-tc-2026-0043\nThanks\n\nOn Mon the system wrote:\n> POSTED BU-TC-2026-0099", None)
    assert ids == ["BU-TC-2026-0042", "BU-TC-2026-0043"]
    assert posted_command.parse("", "POSTED BU-TC-2026-0050") == ["BU-TC-2026-0050"]
    assert posted_command.parse("POSTED BU-TC-2026-0042 POSTED BU-TC-2026-0042", None) == ["BU-TC-2026-0042"]


@pytest.mark.parametrize("body", ["I have not POSTED yet", "posted BU-TC-26-1", "> POSTED BU-TC-2026-0042", "We POSTED-BU-TC-2026-0042", "", None])
def test_other_text_is_not_a_posted_command(body):
    assert not posted_command.has(body, None)


# --- routing ---

def Facts(posted, staff, evaluator=False, auth_passed=True, tag=CaseTagStatus.NONE):
    return InboundFacts(NORMAL, auth_passed, False, False, False, SenderRole.Evaluator if evaluator else SenderRole.Unknown, False, False, tag, False, posted, staff)


def test_a_posted_reply_from_staff_closes_and_from_anyone_else_is_quarantined():
    ok = route_inbound(Facts(posted=True, staff=True))
    assert ok.rule == "R11" and ok.action == RouteAction.ClosePosted and ok.status_key == "closed"
    forged = route_inbound(Facts(posted=True, staff=False))
    assert forged.rule == "R11b" and forged.status_key == "quarantine"
    # a staff address that is also an evaluator still works: the staff fact decides, not the role
    assert route_inbound(Facts(posted=True, staff=True, evaluator=True)).rule == "R11"


def test_failed_authentication_still_comes_first_and_ordinary_mail_is_not_affected():
    assert route_inbound(Facts(posted=True, staff=True, auth_passed=False)).rule == "R2"
    assert route_inbound(Facts(posted=False, staff=True)).rule != "R11"
