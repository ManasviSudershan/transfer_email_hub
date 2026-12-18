from dataclasses import replace
from decimal import Decimal as D

import pytest

from transfer_agent.domain.rules import program_rules, rules_config
from transfer_agent.domain.rules.program_rules import BuCourse, MappedCourse, ProgramFlagKind, ProgramSeverity
from transfer_agent.domain.rules.rules_config import RulesConfig

CFG = RulesConfig.DEFAULT


def Bu(code, program, type_, credits=D(4)):
    """BU catalog rows as the workbook loader stores them."""
    return BuCourse(code, program, type_, credits)


CS111 = Bu("CAS CS 111", "Computer Science", "Core (Group A)")
CS112 = Bu("CAS CS 112", "Computer Science", "Core (Group A)")
CS320 = Bu("CAS CS 320", "Computer Science", "Group C (BU only)")
CS332 = Bu("CAS CS 332", "Computer Science", "Group C (BU only)")
CS350 = Bu("CAS CS 350", "Computer Science", "Group C (BU only)")


def Map(transfer, bu, awarded=D(4), after=None):
    return MappedCourse(transfer, bu, awarded, after)


def Eval(program, *mappings):
    return program_rules.evaluate(program, list(mappings), CFG)


def kinds(r, *ks):
    return [f for f in r.flags if f.kind in ks]


# ---------- Group C: BU only ----------

@pytest.mark.parametrize("code,bu", [("CAS CS 320", CS320), ("CAS CS 332", CS332), ("CAS CS 350", CS350)])
def test_the_three_group_c_courses_cannot_be_the_target_of_a_transfer(code, bu):
    r = Eval("Computer Science", Map("NEU CS 4400", bu))
    assert r.blocks("NEU CS 4400", code)
    flags = kinds(r, ProgramFlagKind.BuOnlyCourse)
    assert len(flags) == 1
    assert flags[0].severity == ProgramSeverity.Block
    assert "must be taken at BU" in flags[0].message
    assert "elective" in flags[0].message


def test_an_ordinary_course_is_not_blocked():
    assert not Eval("Computer Science", Map("NEU CS 2510", CS112)).blocks("NEU CS 2510", "CAS CS 112")


def test_the_block_is_read_from_the_catalog_so_a_new_bu_only_course_needs_no_code_change():
    future = Bu("CAS CS 999", "Computer Science", "Group D (bu only)")
    assert Eval("Computer Science", Map("X 1", future)).blocks("X 1", "CAS CS 999")


def test_only_the_blocked_mapping_is_blocked_in_a_case_with_several():
    r = Eval("Computer Science", Map("A", CS111), Map("B", CS320), Map("C", CS112))
    assert not r.blocks("A", "CAS CS 111")
    assert r.blocks("B", "CAS CS 320")
    assert not r.blocks("C", "CAS CS 112")


def test_the_marker_text_comes_from_the_settings():
    cfg = replace(CFG, programs=replace(CFG.programs, bu_only_marker="residency required"))
    assert not program_rules.evaluate("Computer Science", [Map("X", CS320)], cfg).blocks("X", "CAS CS 320")


# ---------- Economics: at most four courses at 200 level or above ----------

def Ec(n):
    return Bu(f"CAS EC {n}", "Economics", "Intro" if n < 200 else "Core")


def test_level_comes_from_the_three_digit_number_in_the_code():
    assert program_rules.level("CAS EC 201") == 201
    assert program_rules.level("CAS EC 101") == 101
    assert program_rules.level("CAS EC") == 0


def test_four_upper_level_courses_reach_the_limit_without_a_warning():
    r = Eval("Economics", Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)))
    assert any(f.kind == ProgramFlagKind.CapReached and f.transfer_code == "D" and f.severity == ProgramSeverity.Info for f in r.flags)
    assert not kinds(r, ProgramFlagKind.CapExceeded)
    assert not r.needs_evaluator


def test_the_fifth_upper_level_course_is_warned_about_and_only_the_fifth():
    r = Eval("Economics", Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)), Map("E", Ec(301)))
    flags = kinds(r, ProgramFlagKind.CapExceeded)
    assert len(flags) == 1
    assert flags[0].transfer_code == "E"
    assert flags[0].severity == ProgramSeverity.Warn
    assert "at most 4" in flags[0].message
    assert "number 5" in flags[0].message
    assert r.needs_evaluator


def test_introductory_courses_do_not_count_toward_the_cap():
    r = Eval("Economics", Map("I1", Ec(101)), Map("I2", Ec(102)), Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)))
    assert not kinds(r, ProgramFlagKind.CapExceeded)
    reached = kinds(r, ProgramFlagKind.CapReached)
    assert len(reached) == 1 and reached[0].transfer_code == "D"


def test_courses_taken_before_matriculation_are_not_counted_and_unknown_timing_is_counted():
    r = Eval("Economics", Map("A", Ec(201), after=False), Map("B", Ec(202), after=False), Map("C", Ec(203)), Map("D", Ec(204), after=True),
             Map("E", Ec(301)), Map("F", Ec(302)), Map("G", Ec(303)))
    # counted: C, D, E, F (four, limit reached), G is the fifth
    flags = kinds(r, ProgramFlagKind.CapExceeded)
    assert len(flags) == 1 and flags[0].transfer_code == "G"


def test_the_cap_applies_to_economics_students_only():
    r = Eval("Computer Science", Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)), Map("E", Ec(301)))
    assert not kinds(r, ProgramFlagKind.CapExceeded, ProgramFlagKind.CapReached)


def test_a_non_economics_course_never_counts_for_an_economics_student():
    r = Eval("Economics", Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)), Map("M", Bu("CAS MA 225", "Mathematics", "Lower division")))
    assert not kinds(r, ProgramFlagKind.CapExceeded)


def test_the_limit_and_level_come_from_the_settings():
    cfg = replace(CFG, programs=replace(CFG.programs, economics_upper_transfer_max=2, economics_upper_level_from=100))
    r = program_rules.evaluate("Economics", [Map("A", Ec(101)), Map("B", Ec(102)), Map("C", Ec(201))], cfg)
    flags = kinds(r, ProgramFlagKind.CapExceeded)
    assert len(flags) == 1 and flags[0].transfer_code == "C"


# ---------- Biology: at least five BI courses beyond BI 107/108 at BU ----------

def Bi(n):
    return Bu(f"CAS BI {n}", "Biology", "Intro" if n < 200 else "Core")


def test_the_intro_pair_never_raises_a_residency_flag():
    r = Eval("Biology", Map("A", Bi(107)), Map("B", Bi(108)))
    assert not kinds(r, ProgramFlagKind.ResidencyCheck, ProgramFlagKind.ResidencyBreach)


def test_courses_beyond_the_intro_pair_ask_an_evaluator_to_check_residency():
    r = Eval("Biology", Map("A", Bi(203)), Map("B", Bi(206)))
    checks = kinds(r, ProgramFlagKind.ResidencyCheck)
    assert len(checks) == 2
    assert checks[0].severity == ProgramSeverity.Warn
    assert "2 Biology course(s)" in checks[0].message
    assert "At least 5" in checks[0].message
    assert r.needs_evaluator


def test_chemistry_and_other_departments_are_not_biology_courses():
    r = Eval("Biology", Map("A", Bu("CAS CH 203", "Biology", "Supporting (Chemistry)")))
    assert not kinds(r, ProgramFlagKind.ResidencyCheck)


def test_once_the_degree_size_is_known_a_real_breach_is_reported():
    # 7 courses beyond the intro pair, 5 must be taken at BU: at most 2 may be transferred
    cfg = replace(CFG, programs=replace(CFG.programs, biology_beyond_intro_total=7))
    two = program_rules.evaluate("Biology", [Map("A", Bi(203)), Map("B", Bi(206))], cfg)
    assert not kinds(two, ProgramFlagKind.ResidencyBreach)

    three = program_rules.evaluate("Biology", [Map("A", Bi(203)), Map("B", Bi(206)), Map("C", Bi(301))], cfg)
    breaches = kinds(three, ProgramFlagKind.ResidencyBreach)
    assert len(breaches) == 3
    assert "would breach the residency rule" in breaches[0].message


def test_residency_applies_to_biology_students_only():
    r = Eval("Computer Science", Map("A", Bi(203)))
    assert not kinds(r, ProgramFlagKind.ResidencyCheck, ProgramFlagKind.ResidencyBreach)


def test_the_intro_courses_and_the_minimum_come_from_the_settings():
    cfg = replace(CFG, programs=replace(CFG.programs, biology_intro_courses=["BI 107", "BI 108", "BI 203"], biology_beyond_intro_min_at_bu=3))
    r = program_rules.evaluate("Biology", [Map("A", Bi(203)), Map("B", Bi(206))], cfg)
    flags = kinds(r, ProgramFlagKind.ResidencyCheck)
    assert len(flags) == 1
    assert flags[0].transfer_code == "B"
    assert "At least 3" in flags[0].message


# ---------- credit mismatch ----------

def test_a_converted_quarter_course_against_a_four_credit_bu_course_shows_both_numbers_and_does_not_reject():
    r = Eval("Computer Science", Map("Harbor CS 12", CS111, awarded=D("2.66")))
    assert len(r.flags) == 1
    flag = r.flags[0]
    assert flag.kind == ProgramFlagKind.CreditMismatch
    assert flag.severity == ProgramSeverity.Warn
    assert "2.66" in flag.message
    assert "4" in flag.message
    assert "not rejected automatically" in flag.message
    assert not r.blocks("Harbor CS 12", "CAS CS 111")


def test_a_five_credit_course_against_a_four_credit_bu_course_is_flagged_too():
    r = Eval("Computer Science", Map("NEU CS 2510", CS112, awarded=D(5)))
    assert any(f.kind == ProgramFlagKind.CreditMismatch and "5" in f.message for f in r.flags)


def test_equal_credits_are_not_a_mismatch():
    assert Eval("Computer Science", Map("X", CS112, awarded=D(4))).flags == []


def test_missing_numbers_are_not_compared():
    assert Eval("Computer Science", Map("X", CS112, awarded=None)).flags == []
    assert Eval("Computer Science", Map("X", BuCourse("CAS CS 112", "Computer Science", "Core", None), awarded=D(4))).flags == []


# ---------- the whole case at once ----------

def test_one_mapping_can_carry_several_flags_and_each_is_reported():
    # an Economics student maps a 3-credit course to a fifth upper-level course
    r = Eval("Economics", Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)), Map("E", Ec(301), awarded=D(3)))
    ks = [f.kind for f in r.for_("E", "CAS EC 301")]
    assert ProgramFlagKind.CapExceeded in ks
    assert ProgramFlagKind.CreditMismatch in ks


def test_a_clean_case_has_no_flags_and_needs_no_evaluator():
    assert Eval("Computer Science", Map("A", CS111), Map("B", CS112)).flags == []


def test_an_empty_case_is_fine():
    assert Eval("Economics").flags == []


def test_the_same_input_always_gives_the_same_flags():
    inp = [Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)), Map("E", Ec(301), awarded=D(3)), Map("F", CS320)]
    assert [f.message for f in Eval("Economics", *inp).flags] == [f.message for f in Eval("Economics", *inp).flags]


def test_program_names_are_case_and_space_insensitive():
    r = Eval("  economics ", Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)), Map("E", Ec(301)))
    assert any(f.kind == ProgramFlagKind.CapExceeded for f in r.flags)


# ======================= ProgramSettings =======================

def From(*rows):
    return rules_config.from_settings(rows)


def test_no_rows_gives_the_workbook_defaults():
    p = From().programs
    assert p.bu_only_marker == "BU only"
    assert p.economics_upper_level_from == 200
    assert p.economics_upper_transfer_max == 4
    assert list(p.biology_intro_courses) == ["BI 107", "BI 108"]
    assert p.biology_beyond_intro_min_at_bu == 5
    assert p.biology_beyond_intro_total is None


def test_rows_override_the_defaults():
    p = From(("program.economics.upper_transfer_max", "3", True), ("program.economics.upper_level_from", "300", True),
             ("program.biology.intro_courses", "BI 107, BI 108, BI 109", True), ("program.biology.beyond_intro_min_at_bu", "6", True),
             ("program.biology.beyond_intro_total", "9", True), ("program.group_c.marker", "No transfer", True)).programs
    assert p.economics_upper_transfer_max == 3
    assert p.economics_upper_level_from == 300
    assert list(p.biology_intro_courses) == ["BI 107", "BI 108", "BI 109"]
    assert p.biology_beyond_intro_min_at_bu == 6
    assert p.biology_beyond_intro_total == 9
    assert p.bu_only_marker == "No transfer"


@pytest.mark.parametrize("key,value", [
    ("program.economics.upper_transfer_max", "many"), ("program.economics.upper_transfer_max", "0"),
    ("program.biology.beyond_intro_total", "-1"), ("program.biology.beyond_intro_min_at_bu", "x"),
])
def test_an_unreadable_value_keeps_the_default(key, value):
    p = From((key, value, True)).programs
    assert p.economics_upper_transfer_max == 4
    assert p.biology_beyond_intro_total is None
    assert p.biology_beyond_intro_min_at_bu == 5
