from datetime import date, datetime
from decimal import Decimal

import pytest

from transfer_agent.domain.equivalency.equivalency_lookup import (
    LookupKind, OfficialEquivalency, SuggestedEquivalency, lookup, normalise)

D = Decimal


@pytest.mark.parametrize("raw,expected", [
    ("MATH 151", "MATH 151"),
    ("math  151", "MATH 151"),
    ("MATH151", "MATH 151"),
    ("Math-151", "MATH 151"),
    ("  math.151  ", "MATH 151"),
    ("CSCI-UA 202", "CSCI UA 202"),
    ("MATH-UA 233", "MATH UA 233"),
    ("CS 12", "CS 12"),
    ("CAS CS 112", "CAS CS 112"),
    ("CIS 210R", "CIS 210 R"),
])
def test_one_course_has_one_normal_form(raw, expected):
    assert normalise(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "   ", "---"])
def test_no_code_is_empty(raw):
    assert normalise(raw) == ""


def test_different_courses_stay_different():
    assert normalise("MATH 151") != normalise("MATH 1510")
    assert normalise("CS 12") != normalise("CS 120")


TODAY = date(2026, 10, 29)
LAKESHORE = "I-lake"
NEU = "NEU"


def official(code="MATH 151", credits=D(4), bu="CAS MA 123", scope="reusable", status="active", from_=None, to=None,
             inst=LAKESHORE, id_=1, approved=None):
    return OfficialEquivalency(id_, inst, code, credits, bu, D(4), scope, status, from_, to, "Credit Evaluation", approved or datetime(2025, 9, 1))


def look(o, code="MATH 151", credits=D(4), inst=LAKESHORE, s=None):
    return lookup(o, s or [], inst, code, credits, TODAY)


def test_an_approved_decision_for_exactly_this_course_is_applied():
    r = look([official()])
    assert r.kind == LookupKind.Matched
    assert r.applied
    assert r.official.bu_course == "CAS MA 123"
    assert "MATH 151" in r.reason
    assert "CAS MA 123" in r.reason


@pytest.mark.parametrize("printed", ["math 151", "MATH151", "Math-151"])
def test_the_code_is_matched_however_it_is_written(printed):
    assert look([official()], printed).kind == LookupKind.Matched


def test_credits_of_4_and_4_00_are_the_same():
    assert look([official(credits=D("4.00"))], credits=D(4)).kind == LookupKind.Matched


def test_another_school_never_matches():
    assert look([official()], inst="I-other").kind == LookupKind.NONE


def test_the_same_code_with_other_credits_is_a_near_miss_and_is_never_applied():
    r = look([official(credits=D(4))], credits=D(3))
    assert r.kind == LookupKind.NearMiss
    assert not r.applied
    assert r.official.bu_course == "CAS MA 123"
    assert "not applied automatically" in r.reason


def test_a_revoked_decision_is_not_used():
    assert look([official(status="revoked")]).kind == LookupKind.NONE


def test_a_one_time_decision_belongs_to_one_student_and_is_not_reused():
    assert look([official(scope="one-time")]).kind == LookupKind.NONE


def test_a_decision_outside_its_validity_window_is_not_used():
    assert look([official(to=date(2026, 6, 30))]).kind == LookupKind.NONE      # expired
    assert look([official(from_=date(2027, 1, 1))]).kind == LookupKind.NONE    # not yet valid


def test_the_window_is_inclusive_on_both_ends():
    assert look([official(to=TODAY)]).kind == LookupKind.Matched
    assert look([official(from_=TODAY)]).kind == LookupKind.Matched


def test_a_course_with_no_code_cannot_be_looked_up():
    r = look([official()], code="")
    assert r.kind == LookupKind.NONE
    assert "no code" in r.reason


def hint(code="CS 4400", bu="CAS CS 320", level="Must be taken at BU", inst=NEU):
    return SuggestedEquivalency(inst, code, bu, level, "Group C")


def test_a_workbook_suggestion_is_only_a_hint():
    r = look([], "CS 2510", D(4), NEU, [hint("CS 2510", "CAS CS 112", "Likely equivalent")])
    assert r.kind == LookupKind.Hint
    assert not r.applied
    assert len(r.suggestions) == 1 and r.suggestions[0].bu_course == "CAS CS 112"
    assert "starting point" in r.reason


def test_hints_are_matched_on_the_normalised_code_and_the_school():
    assert look([], "cs4400", D(4), NEU, [hint("CS 4400")]).kind == LookupKind.Hint
    assert look([], "CS 4400", D(4), "NYU", [hint("CS 4400")]).kind == LookupKind.NONE
    assert look([], "CSCI UA 202", D(4), "NYU", [hint("CSCI-UA 202", inst="NYU", bu="CAS CS 350")]).kind == LookupKind.Hint


def test_an_official_decision_beats_a_hint():
    r = look([official("CS 2510", D(4), "CAS CS 112", inst=NEU)], "CS 2510", D(4), NEU, [hint("CS 2510", "CAS CS 111", "Partial - syllabus review")])
    assert r.kind == LookupKind.Matched
    assert r.official.bu_course == "CAS CS 112"


def test_a_near_miss_still_carries_the_hints_for_the_evaluator():
    r = look([official("CS 2510", D(4), "CAS CS 112", inst=NEU)], "CS 2510", D(5), NEU, [hint("CS 2510", "CAS CS 112", "Likely equivalent")])
    assert r.kind == LookupKind.NearMiss
    assert len(r.suggestions) == 1


def test_nothing_known_means_a_syllabus_is_needed():
    r = look([], "CIS 210")
    assert r.kind == LookupKind.NONE
    assert "syllabus is needed" in r.reason


def test_the_most_recent_of_several_matching_decisions_wins():
    older = official(bu="CAS MA 123", id_=1, approved=datetime(2024, 1, 1))
    newer = official(bu="CAS MA 124", id_=2, approved=datetime(2025, 9, 1))
    assert look([older, newer]).official.bu_course == "CAS MA 124"
    assert look([newer, older]).official.bu_course == "CAS MA 124"


def test_a_usable_decision_wins_over_a_revoked_one():
    revoked = official(bu="CAS MA 999", id_=1, status="revoked", approved=datetime(2026, 1, 1))
    active = official(bu="CAS MA 123", id_=2, approved=datetime(2025, 1, 1))
    assert look([revoked, active]).official.bu_course == "CAS MA 123"


def test_the_same_input_always_gives_the_same_answer():
    rows = [official(), official("PSYC 101", D(4), "CAS PS 101", id_=2)]
    assert look(rows).reason == look(rows).reason
    assert look(rows, "PSYC 101").official.bu_course == look(rows, "PSYC 101").official.bu_course
