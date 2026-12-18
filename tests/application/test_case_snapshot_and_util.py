from datetime import datetime
from decimal import Decimal

from transfer_agent.domain.status.status_report import CourseState
from transfer_agent.data.repositories.decision_repository import ConfirmedDecision
from transfer_agent.application._util import format_up_to_two, to_json, to_title_case
from transfer_agent.application.case_snapshot import CaseSnapshotLoader, CourseSnapshot


def snap(status="PARSED", rule="eligible", **kw) -> CourseSnapshot:
    base = dict(course_id=1, code="CS 101", title="Intro", school="Boston University", term="Fall 2025", grade="A", credits_raw=Decimal(3),
                calendar="semester", status=status, rule_outcome=rule, credits_bu=Decimal(4), bu_course="CAS CS 111", match_source="official",
                institution_id="I1", first_rule_reason=None, decision=None, requested_at=datetime(2026, 1, 2), packet_sent_at=datetime(2026, 1, 9),
                proposed_bu_course=None)
    base.update(kw)
    return CourseSnapshot(**base)


def test_state_of_every_status():
    s = CaseSnapshotLoader.state_of
    assert s(snap("MATCHED")) == CourseState.Secured and s(snap("APPROVED")) == CourseState.Secured
    assert s(snap("ELECTIVE")) == CourseState.Elective
    assert s(snap("DENIED")) == CourseState.Denied
    assert s(snap("WITH_EVALUATOR")) == CourseState.WithEvaluator
    assert s(snap("INFO_REQUESTED")) == CourseState.NeedsStudent
    assert s(snap("AWAITING_SYLLABUS")) == CourseState.AwaitingSyllabus
    assert s(snap("PARSED", "not_eligible")) == CourseState.NotEligible
    assert s(snap("MAYBE", "no_credit")) == CourseState.NotEligible
    assert s(snap("MATCH_PROPOSED")) == CourseState.Reviewing


def test_to_status_course_credits_notes_and_since():
    titles = {"CAS CS 111": "Intro to CS"}
    approved = ConfirmedDecision(1, "APPROVE", "CAS CS 111", Decimal("3.5"), None, None, "Dr X")
    c = CaseSnapshotLoader.to_status_course(snap("APPROVED", decision=approved), titles)
    assert (c.state, c.credits, c.bu_course, c.bu_title, c.note, c.since) == (CourseState.Secured, Decimal("3.5"), "CAS CS 111", "Intro to CS", None, None)

    c = CaseSnapshotLoader.to_status_course(snap("MATCHED"), titles)
    assert c.credits == Decimal(4)

    elective = CaseSnapshotLoader.to_status_course(snap("ELECTIVE"), titles)
    assert elective.bu_course is None and elective.bu_title is None and elective.credits == Decimal(4)

    denied = CaseSnapshotLoader.to_status_course(snap("DENIED", decision=ConfirmedDecision(1, "DENY", None, None, "too basic", None, "Dr X")), titles)
    assert denied.note == "the BU faculty member did not approve credit (too basic)" and denied.credits is None
    assert CaseSnapshotLoader.to_status_course(snap("DENIED"), titles).note == "the BU faculty member did not approve credit for this course"

    ne = CaseSnapshotLoader.to_status_course(snap("PARSED", "not_eligible"), titles)
    assert ne.note == "it does not meet the transfer rules"
    assert CaseSnapshotLoader.to_status_course(snap("PARSED", "not_eligible", first_rule_reason="Grade too low"), titles).note == "Grade too low"

    assert CaseSnapshotLoader.to_status_course(snap("AWAITING_SYLLABUS"), titles).since == datetime(2026, 1, 2)
    assert CaseSnapshotLoader.to_status_course(snap("WITH_EVALUATOR"), titles).since == datetime(2026, 1, 9)
    assert CaseSnapshotLoader.to_status_course(snap("INFO_REQUESTED"), titles).since == datetime(2026, 1, 9)


def test_title_case_like_dotnet():
    assert to_title_case("university of california, san diego") == "University Of California, San Diego"
    assert to_title_case("o'neil college") == "O'neil College"
    assert to_title_case("your school") == "Your School"


def test_json_shape_matches_system_text_json():
    assert to_json({"a": [Decimal("3.00"), 1.0, 0.95], "b": None}) == '{"a":[3.00,1,0.95],"b":null}'
    assert format_up_to_two(Decimal("4.00")) == "4" and format_up_to_two(Decimal("3.456")) == "3.46"
