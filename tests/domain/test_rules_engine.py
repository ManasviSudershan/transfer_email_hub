from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from transfer_agent.domain.rules import credit_conversion, credit_converter, deadline_policy, grade_assessor, rules_config, rules_engine
from transfer_agent.domain.rules.grade_assessor import GradeMeaning
from transfer_agent.domain.rules.rules_config import CreditRatio, CreditRounding, RulesConfig, TermStart
from transfer_agent.domain.rules.rules_engine import CourseInput, CourseKind, Eligibility, StudentInput

CFG = RulesConfig.DEFAULT


# ======================= CreditConverter =======================

def test_the_brief_example_four_quarter_credits_are_2_66():
    r = credit_converter.convert(D(4), "quarter", CFG)
    assert r.bu_credits == D("2.66")
    assert not r.needs_review
    assert "2.66" in r.reason
    assert "two-thirds of a semester credit" in r.reason


@pytest.mark.parametrize("quarter,expected", [(1, "0.66"), (2, "1.33"), (3, "2.00"), (4, "2.66"), (5, "3.33"), (6, "4.00"),
                                              (7, "4.66"), (8, "5.33"), (9, "6.00"), (12, "8.00")])
def test_quarter_credits_are_truncated_never_rounded_up(quarter, expected):
    assert credit_converter.convert(D(quarter), "quarter", CFG).bu_credits == D(expected)


@pytest.mark.parametrize("quarter,expected", [("1.5", "1.00"), ("4.5", "3.00"), ("0.5", "0.33")])
def test_fractional_quarter_credits_use_the_same_rule(quarter, expected):
    assert credit_converter.convert(D(quarter), "quarter", CFG).bu_credits == D(expected)


def test_rounding_can_be_switched_on_in_the_settings_and_then_gives_2_67():
    rnd = replace(CFG, rounding=CreditRounding.Round)
    assert credit_converter.convert(D(4), "quarter", rnd).bu_credits == D("2.67")
    assert credit_converter.convert(D(4), "quarter", CFG).bu_credits == D("2.66")


def test_semester_credits_count_one_for_one():
    r = credit_converter.convert(D(4), "semester", CFG)
    assert r.bu_credits == D(4)
    assert not r.needs_review
    assert "one for one" in r.reason


def test_the_calendar_name_is_case_and_space_insensitive():
    assert credit_converter.convert(D(4), "  Quarter ", CFG).bu_credits == D("2.66")


def test_an_unconfirmed_ratio_converts_but_always_goes_to_a_person():
    r = credit_converter.convert(D(3), "trimester", CFG)
    assert r.bu_credits == D("2.00")
    assert r.needs_review
    assert "not been confirmed with BU" in r.reason


@pytest.mark.parametrize("calendar", ["unknown", "other", "", "year-long"])
def test_an_unknown_calendar_is_never_converted_on_a_guess(calendar):
    r = credit_converter.convert(D(4), calendar, CFG)
    assert r.bu_credits is None
    assert r.needs_review


@pytest.mark.parametrize("credits", [None, D(0), D(-3)])
def test_no_usable_credit_value_goes_to_a_person(credits):
    r = credit_converter.convert(credits, "semester", CFG)
    assert r.bu_credits is None
    assert r.needs_review


def test_the_original_helper_still_gives_the_same_answer():
    assert credit_conversion.quarter_to_semester(D(4)) == D("2.66")


# ======================= GradeAssessor =======================

def A(grade, result=None, earned=None, cfg=None):
    return grade_assessor.assess(grade, result, earned, cfg or CFG)


@pytest.mark.parametrize("grade", ["A+", "A", "A-", "B+", "B", "B-", "C+", "C"])
def test_c_or_higher_meets_the_floor(grade):
    assert A(grade).meaning == GradeMeaning.MeetsMinimum


@pytest.mark.parametrize("grade", ["C-", "D+", "D", "D-", "F"])
def test_below_c_does_not(grade):
    r = A(grade)
    assert r.meaning == GradeMeaning.BelowMinimum
    assert "below C" in r.reason


@pytest.mark.parametrize("grade,phrase", [("W", "withdrawn"), ("WF", "withdrawn"), ("I", "incomplete"), ("NR", "earns no credit"), ("NC", "earns no credit")])
def test_withdrawals_incompletes_and_non_reports_earn_nothing(grade, phrase):
    r = A(grade)
    assert r.meaning == GradeMeaning.BelowMinimum
    assert phrase in r.reason


@pytest.mark.parametrize("grade", ["b+", "  B+ ", "A−"])  # the last is a Unicode minus sign
def test_case_spacing_and_the_unicode_minus_are_understood(grade):
    assert A(grade).meaning == GradeMeaning.MeetsMinimum


def test_a_unicode_minus_c_is_still_below_the_floor():
    assert A("C−").meaning == GradeMeaning.BelowMinimum


@pytest.mark.parametrize("grade", ["P", "Pass", "S", "CR", "NP"])
def test_pass_fail_grades_go_to_a_person_because_the_policy_is_not_known(grade):
    assert A(grade).meaning == GradeMeaning.PassFail


@pytest.mark.parametrize("grade", ["T", "TR", "tc"])
def test_a_transferred_in_course_needs_the_original_transcript(grade):
    assert A(grade).meaning == GradeMeaning.Transfer


@pytest.mark.parametrize("grade", ["IP", "PR", "In Progress", "CE"])
def test_an_unfinished_course_waits_for_its_final_grade(grade):
    assert A(grade).meaning == GradeMeaning.InProgress


def test_an_audited_course_earns_no_credit():
    assert A("AU").meaning == GradeMeaning.Audit


def test_no_grade_with_zero_earned_credits_looks_unfinished():
    assert A(None, None, D(0)).meaning == GradeMeaning.InProgress


@pytest.mark.parametrize("grade", [None, "", "   "])
def test_no_grade_at_all_is_not_graded(grade):
    assert A(grade).meaning == GradeMeaning.NotGraded


@pytest.mark.parametrize("grade", ["72", "85.5", "1,7", "Distinction", "2:1"])
def test_other_scales_are_never_guessed_they_go_to_a_person(grade):
    r = A(grade)
    assert r.meaning == GradeMeaning.Unmapped
    assert "has not been set" in r.reason


@pytest.mark.parametrize("result", ["Fail", "failed", "Not passed"])
def test_a_recorded_failure_settles_it_whatever_the_mark(result):
    assert A("38", result).meaning == GradeMeaning.BelowMinimum


def test_a_pass_word_does_not_say_the_mark_is_a_c():
    assert A("72", "Pass").meaning == GradeMeaning.Unmapped


def test_the_floor_comes_from_the_settings():
    b = replace(CFG, minimum_grade="B")
    assert A("B-", cfg=b).meaning == GradeMeaning.BelowMinimum
    assert A("B", cfg=b).meaning == GradeMeaning.MeetsMinimum


# ======================= DeadlinePolicy =======================

@pytest.mark.parametrize("term,y,m,d", [
    ("Fall 2026", 2026, 9, 1), ("fall semester 2026", 2026, 9, 1), ("2026 Fall", 2026, 9, 1),
    ("Spring 2027", 2027, 1, 15), ("Summer 2026", 2026, 5, 15), ("Winter 2027", 2027, 1, 1),
])
def test_start_terms_are_understood_in_either_order(term, y, m, d):
    assert deadline_policy.term_start_date(term, CFG)[0] == date(y, m, d)


@pytest.mark.parametrize("term", [None, "", "September 2026", "TBD", "Fall", "Fall 1066"])
def test_anything_else_gives_no_deadline_rather_than_an_invented_one(term):
    assert deadline_policy.status(term, date(2026, 10, 29), CFG) is None


def test_the_deadline_is_one_year_after_the_start_term():
    s = deadline_policy.status("Fall 2026", date(2026, 10, 29), CFG)
    assert s.deadline == date(2027, 9, 1)
    assert s.days_remaining == (date(2027, 9, 1) - date(2026, 10, 29)).days
    assert not s.passed


def test_the_deadline_day_itself_is_still_open_and_the_next_day_is_not():
    assert not deadline_policy.status("Fall 2026", date(2027, 9, 1), CFG).passed
    assert deadline_policy.status("Fall 2026", date(2027, 9, 2), CFG).passed
    assert deadline_policy.status("Fall 2026", date(2027, 9, 1), CFG).days_remaining == 0
    assert deadline_policy.status("Fall 2026", date(2027, 9, 2), CFG).days_remaining == -1


def test_reminders_fall_60_30_and_7_days_before_the_deadline_earliest_first():
    s = deadline_policy.status("Fall 2026", date(2026, 10, 29), CFG)
    assert s.reminder_dates == [date(2027, 7, 3), date(2027, 8, 2), date(2027, 8, 25)]


def test_a_deadline_from_an_unconfirmed_start_date_says_so():
    assert deadline_policy.status("Fall 2026", date(2026, 10, 29), CFG).approximate
    confirmed = replace(CFG, term_starts={"fall": TermStart(9, 2, True)})
    assert not deadline_policy.status("Fall 2026", date(2026, 10, 29), confirmed).approximate


def test_the_length_of_the_window_comes_from_the_settings():
    eighteen = replace(CFG, deadline_months=18)
    assert deadline_policy.status("Fall 2026", date(2026, 10, 29), eighteen).deadline == date(2028, 3, 1)


# ======================= RulesEngine =======================

TODAY = date(2026, 10, 29)
JORDAN = StudentInput("Fall 2026")


def course(grade="B+", credits=D(4), calendar="semester", result=None, earned=None, kind=CourseKind.Regular):
    return CourseInput("MATH 151", "Calculus I", credits, earned if earned is not None else credits, grade, result, calendar, kind)


def run(c, s=None, today=None):
    return rules_engine.evaluate(c, s or JORDAN, today or TODAY, CFG)


@pytest.mark.parametrize("kind,said", [(CourseKind.TransferredIn, "transfer credit"), (CourseKind.ExamCredit, "credit by examination")])
def test_transfer_and_exam_credit_go_to_a_person_even_with_a_good_grade(kind, said):
    r = run(course("A", kind=kind))
    assert r.eligibility == Eligibility.NeedsReview
    assert any(said in x for x in r.reasons)


def test_a_repeated_attempt_no_longer_counted_earns_nothing_even_with_a_good_grade():
    r = run(course("B", result="Repeated"))
    assert r.eligibility == Eligibility.NotEligible
    assert any("later attempt" in x for x in r.reasons)


def test_an_unfinished_thesis_with_pr_or_no_grade_waits_for_the_final_grade():
    assert run(course("PR", D(3), earned=D(0))).eligibility == Eligibility.PendingFinalGrade
    assert run(CourseInput("COMP 7430", "Master's Thesis - Comp Sci", D(3), D(0), None, None, "semester")).eligibility == Eligibility.PendingFinalGrade


def test_a_semester_course_with_a_good_grade_is_eligible_at_its_own_credits():
    r = run(course("A-"))
    assert r.eligibility == Eligibility.Eligible
    assert r.bu_credits == D(4)
    assert not r.evaluator_confirms
    assert any("one-year deadline" in x and "September 1, 2027" in x for x in r.reasons)


def test_a_four_credit_quarter_course_is_eligible_at_2_66_with_the_explanation():
    r = run(course("B+", D(4), "quarter"))
    assert r.eligibility == Eligibility.Eligible
    assert r.bu_credits == D("2.66")
    assert any("2.66" in x and "two-thirds" in x for x in r.reasons)


def test_every_transferred_course_carries_the_hub_note():
    assert len(run(course("A")).notes) == 1 and "Hub units" in run(course("A")).notes[0]
    assert len(run(course("D")).notes) == 1  # also when it fails, so the student is never surprised
    assert len(run(course("P")).notes) == 1


@pytest.mark.parametrize("grade", ["C-", "D", "F", "W", "I", "NR"])
def test_a_grade_below_c_is_not_eligible_but_an_evaluator_still_confirms(grade):
    r = run(course(grade))
    assert r.eligibility == Eligibility.NotEligible
    assert r.bu_credits is None
    assert r.evaluator_confirms


def test_c_exactly_is_enough():
    assert run(course("C")).eligibility == Eligibility.Eligible


@pytest.mark.parametrize("grade", ["P", "CR", "T", "72", "1,7"])
def test_pass_fail_transferred_in_and_unmapped_grades_need_review(grade):
    r = run(course(grade))
    assert r.eligibility == Eligibility.NeedsReview
    assert not r.evaluator_confirms


@pytest.mark.parametrize("calendar", ["unknown", "other"])
def test_a_good_grade_with_an_unknown_calendar_needs_review_and_is_not_converted(calendar):
    r = run(course("A", D(4), calendar))
    assert r.eligibility == Eligibility.NeedsReview
    assert r.bu_credits is None


def test_an_unconfirmed_conversion_ratio_needs_review_but_still_shows_the_proposed_credits():
    r = run(course("A", D(3), "trimester"))
    assert r.eligibility == Eligibility.NeedsReview
    assert r.bu_credits == D("2.00")


@pytest.mark.parametrize("grade", ["IP", "PR"])
def test_an_in_progress_course_waits_for_the_final_grade(grade):
    r = run(course(grade, D(3), "semester", earned=D(0)))
    assert r.eligibility == Eligibility.PendingFinalGrade
    assert r.bu_credits is None


def test_a_course_with_no_grade_and_no_earned_credit_waits():
    r = run(CourseInput("CSCI 7430", "Master's Thesis", D(3), D(0), None, None, "unknown"))
    assert r.eligibility == Eligibility.PendingFinalGrade


def test_an_audited_course_earns_nothing_and_gets_no_hub_note():
    r = run(course("AU"))
    assert r.eligibility == Eligibility.NoCredit
    assert r.notes == []


@pytest.mark.parametrize("kind,phrase", [(CourseKind.Remedial, "Remedial"), (CourseKind.NonCredit, "Non-credit")])
def test_remedial_and_non_credit_courses_earn_nothing(kind, phrase):
    r = run(course("A", kind=kind))
    assert r.eligibility == Eligibility.NoCredit
    assert any(x.startswith(phrase) for x in r.reasons)
    assert r.notes == []


def test_a_passed_deadline_makes_a_good_course_not_eligible_and_says_when():
    r = run(course("A"), today=date(2027, 9, 2))
    assert r.eligibility == Eligibility.NotEligible
    assert r.evaluator_confirms
    assert any("passed on September 1, 2027" in x and "approximately" in x for x in r.reasons)


def test_on_the_deadline_day_the_course_is_still_eligible():
    assert run(course("A"), today=date(2027, 9, 1)).eligibility == Eligibility.Eligible


def test_without_a_start_term_the_deadline_is_skipped_and_the_reason_says_so():
    r = run(course("A"), StudentInput(None))
    assert r.eligibility == Eligibility.Eligible
    assert r.deadline is None
    assert any("start term is not on file" in x for x in r.reasons)


def test_waiting_for_a_grade_beats_every_other_outcome():
    assert run(course("PR", D(3), "unknown", earned=D(0)), today=date(2030, 1, 1)).eligibility == Eligibility.PendingFinalGrade


def test_not_eligible_beats_needs_review():
    assert run(course("F", D(4), "unknown")).eligibility == Eligibility.NotEligible


def test_needs_review_beats_eligible():
    assert run(course("A", D(4), "unknown")).eligibility == Eligibility.NeedsReview


def test_a_recorded_failure_word_is_not_eligible_even_with_a_mark_that_looks_fine():
    assert run(course("72", result="Fail")).eligibility == Eligibility.NotEligible


def test_the_same_input_always_gives_the_same_answer():
    a = run(course("B", D(4), "quarter"))
    b = run(course("B", D(4), "quarter"))
    assert a.eligibility == b.eligibility
    assert a.bu_credits == b.bu_credits
    assert a.reasons == b.reasons


def test_every_outcome_explains_itself_in_words():
    for grade in ["A", "D", "P", "IP", "AU", "72"]:
        r = run(course(grade))
        assert r.reasons
        assert all(x.strip() != "" for x in r.reasons)


# ======================= RulesConfig =======================

def From(*rows):
    return rules_config.from_settings(rows)


def test_no_rows_gives_the_defaults():
    c = From()
    assert c.rounding == RulesConfig.DEFAULT.rounding
    assert c.minimum_grade == "C"
    assert c.deadline_months == 12
    assert c.reminder_days == [60, 30, 7]
    assert c.ratios["quarter"] == CreditRatio(D(2), D(3), True)


def test_rows_override_the_defaults_and_keep_their_confirmed_flag():
    c = From(("credits.ratio.quarter", "3/4", False), ("credits.rounding", "round", True), ("grade.minimum", "b-", True),
             ("deadline.months", "18", True), ("deadline.reminder_days", "90, 14", True), ("term.start.fall", "08-25", True), ("hub.note", "No Hub units.", True))
    assert c.ratios["quarter"] == CreditRatio(D(3), D(4), False)
    assert c.rounding == CreditRounding.Round
    assert c.minimum_grade == "B-"
    assert c.deadline_months == 18
    assert c.reminder_days == [90, 14]
    assert c.term_starts["fall"] == TermStart(8, 25, True)
    assert c.hub_note == "No Hub units."


def test_keys_are_case_insensitive_and_a_plain_number_is_a_ratio_of_one():
    c = From(("CREDITS.RATIO.SEMESTER", "1", True))
    assert c.ratios["semester"] == CreditRatio(D(1), D(1), True)


@pytest.mark.parametrize("key,value", [
    ("credits.ratio.quarter", "two thirds"), ("credits.ratio.quarter", "0/3"), ("credits.ratio.quarter", "-2/3"),
    ("deadline.months", "0"), ("deadline.months", "soon"), ("deadline.reminder_days", "a,b"),
    ("term.start.fall", "13-01"), ("term.start.fall", "September"),
])
def test_an_unreadable_value_keeps_the_default_instead_of_breaking_the_rules(key, value):
    c = From((key, value, True))
    assert c.ratios["quarter"] == RulesConfig.DEFAULT.ratios["quarter"]
    assert c.deadline_months == 12
    assert c.reminder_days == [60, 30, 7]
    assert c.term_starts["fall"] == RulesConfig.DEFAULT.term_starts["fall"]


def test_a_changed_setting_really_changes_the_result():
    c = From(("credits.ratio.quarter", "3/4", True))
    assert credit_converter.convert(D(4), "quarter", c).bu_credits == D("3.00")
