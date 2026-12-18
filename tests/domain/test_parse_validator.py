from dataclasses import replace
from decimal import Decimal

import pytest

from transfer_agent.domain.parsing.parse_validator import FlagSeverity, validate as validate_parse
from transfer_agent.domain.parsing.parsed_transcript import FieldConfidence, ParsedCourse, ParsedTranscript

D = Decimal

LAKESHORE = "\n".join([
    "--- page 1 of 1 ---",
    "LAKESHORE COMMUNITY COLLEGE   OFFICIAL ACADEMIC",
    "TRANSCRIPT",
    "Calendar: Semester | Credit unit: semester credit hour | Letter grades, 4.0 scale",
    "STUDENT NAME   Jordan A. Lee   STUDENT ID   LCC0048213",
    "FALL SEMESTER 2025   08/25/2025 - 12/12/2025",
    "COURSE   TITLE   CREDITS   GRADE   GRADE PTS   QUAL PTS",
    "MATH 151   Calculus I   4.00   A-   3.7   14.80",
    "ECON 201   Principles of Microeconomics   4.00   B+   3.3   13.20",
    "Term: Attempted 8.00 Earned 8.00 Quality Points 28.00 GPA 3.50",
])

HARBOR = "\n".join([
    "HARBOR COLLEGE",
    "NAME: Lee, Jordan A.   STUDENT NO.: H-26-114597",
    "WINTER QUARTER 2026   Quarter dates: 01/05/2026 - 03/20/2026",
    "SUBJ   CRS NO.   COURSE TITLE   QTR UNITS   GRADE   GRD PTS",
    "CS   12   Introduction to Programming   4.0   B+   13.2",
])

SURE = FieldConfidence(0.99, 0.99, 0.99, 0.99, 0.99)


def math_():
    return ParsedCourse("MATH 151", "Calculus I", D(4), "A-", "Fall Semester 2025", SURE)


def econ():
    return ParsedCourse("ECON 201", "Principles of Microeconomics", D(4), "B+", "Fall Semester 2025", SURE)


def good(*courses):
    return ParsedTranscript("transcript", 0.99, "Lakeshore Community College", 0.99, "semester", 0.95, "Jordan A. Lee", 0.99, "LCC0048213",
                            list(courses) if courses else [math_(), econ()])


def check(t, text=LAKESHORE, threshold=0.8):
    return validate_parse(t, text, threshold)


def fields(report):
    return [(f.field, f) for f in report.review_flags]


def has_review(report, pred):
    return any(pred(f) for f in report.review_flags)


def test_a_correct_parse_has_no_review_flags():
    report = check(good())
    assert not report.needs_review, "; ".join(f"{f.scope} {f.field}: {f.reason}" for f in report.review_flags)


def test_a_correct_quarter_transcript_with_split_code_columns_passes():
    t = ParsedTranscript("transcript", 0.99, "Harbor College", 0.99, "quarter", 0.95, "Lee, Jordan A.", 0.99, "H-26-114597",
                         [ParsedCourse("CS 12", "Introduction to Programming", D(4), "B+", "Winter Quarter 2026", SURE)])
    assert not check(t, HARBOR).needs_review


def test_case_spacing_and_dash_differences_do_not_matter():
    t = good(ParsedCourse("math  151", "CALCULUS I", D(4), "A-", "fall semester 2025", SURE), econ())
    assert not check(t).needs_review
    # the document prints a Unicode minus sign (U+2212) where the model wrote a hyphen
    assert not check(t, LAKESHORE.replace("A-", "A−")).needs_review


YOUNGSTOWN = "\n".join([
    "Youngstown State University",
    "Mr Anuteja Reddy Gurram",
    "Term: Spring 2025",
    "CSCI 6950 GR Adv Database Design and A 3.000 12.00",
    "Admin",
    "CSCI 6962 GR Server Web Devel and A 3.000 12.00",
    "Program",
])


def test_a_title_that_wraps_over_two_lines_is_grounded():
    t = ParsedTranscript("transcript", 0.99, "Youngstown State University", 0.99, "semester", 0.95, "Anuteja Reddy Gurram", 0.99, None,
                         [ParsedCourse("CSCI 6950", "Adv Database Design and Admin", D(3), "A", "Spring 2025", SURE),
                          ParsedCourse("CSCI 6962", "Server Web Devel and Program", D(3), "A", "Spring 2025", SURE)])
    report = check(t, YOUNGSTOWN)
    assert not has_review(report, lambda f: f.field == "title")


@pytest.mark.parametrize("body", [
    "MATH 201 3.00 A Introduction to\nAdvanced Linear\nAlgebra",
    "3.00 A MATH 201\nAlgebra, Linear (Advanced)\nIntroduction to",
])
def test_titles_are_grounded_in_other_layouts(body):
    text = "Some University\nJordan Lee\n" + body
    t = ParsedTranscript("transcript", 0.99, "Some University", 0.99, "semester", 0.95, "Jordan Lee", 0.99, None,
                         [ParsedCourse("MATH 201", "Introduction to Advanced Linear Algebra", D(3), "A", None, SURE)])
    assert not has_review(check(t, text), lambda f: f.field == "title")


def test_an_invented_wrapped_title_is_still_flagged():
    t = ParsedTranscript("transcript", 0.99, "Youngstown State University", 0.99, "semester", 0.95, "Anuteja Reddy Gurram", 0.99, None,
                         [ParsedCourse("CSCI 6950", "Adv Database Design and Quantum Computing", D(3), "A", "Spring 2025", SURE)])
    assert has_review(check(t, YOUNGSTOWN), lambda f: f.field == "title")


# ---------- values that are not in the document ----------

def test_an_invented_course_is_flagged_even_when_the_model_is_sure():
    report = check(good(math_(), ParsedCourse("MATH 999", "Advanced Everything", D(4), "A", "Fall Semester 2025", SURE)))
    assert report.needs_review
    assert has_review(report, lambda f: f.course_index == 2 and f.field == "code" and "does not appear" in f.reason)
    assert has_review(report, lambda f: f.course_index == 2 and f.field == "title")
    assert not has_review(report, lambda f: f.course_index == 1)


def test_a_grade_that_is_not_printed_is_flagged():
    assert has_review(check(good(ParsedCourse("MATH 151", "Calculus I", D(4), "A+", "Fall Semester 2025", SURE))), lambda f: f.field == "grade")


def test_a_credit_value_that_is_not_printed_is_flagged():
    report = check(good(ParsedCourse("MATH 151", "Calculus I", D(3), "A-", "Fall Semester 2025", SURE)))
    assert has_review(report, lambda f: f.field == "credits" and "not on the same row" in f.reason)


def test_a_term_that_is_not_printed_is_flagged():
    assert has_review(check(good(ParsedCourse("MATH 151", "Calculus I", D(4), "A-", "Spring Semester 2031", SURE))), lambda f: f.field == "term")


def test_an_institution_that_is_not_in_the_document_is_flagged():
    t = replace(good(), institution="Boston University")
    assert has_review(check(t), lambda f: f.scope == "document" and f.field == "institution")


def test_a_student_name_with_a_word_that_is_not_in_the_document_is_flagged():
    t = replace(good(), student_name="Jordan Q. Smith")
    assert has_review(check(t), lambda f: f.field == "student_name")


def test_a_student_name_in_either_order_is_accepted():
    assert not check(replace(good(), student_name="Lee, Jordan A.")).needs_review
    assert not check(replace(good(), student_name="Jordan A. Lee")).needs_review


@pytest.mark.parametrize("grade", ["B?", "A#", "B+*"])
def test_a_grade_with_symbols_from_no_grading_scale_is_flagged(grade):
    text = LAKESHORE.replace("B+", grade)
    report = check(good(math_(), ParsedCourse("ECON 201", "Principles of Microeconomics", D(4), grade, "Fall Semester 2025", SURE)), text)
    assert has_review(report, lambda f: f.course_index == 2 and f.field == "grade" and "garbled" in f.reason)


@pytest.mark.parametrize("grade", ["A", "B+", "C-", "85", "92.5%", "P", "CR", "Distinction", "1.0", "1,7"])
def test_grades_from_other_scales_are_not_flagged_for_their_shape(grade):
    text = LAKESHORE.replace("B+", grade)
    report = check(good(math_(), ParsedCourse("ECON 201", "Principles of Microeconomics", D(4), grade, "Fall Semester 2025", SURE)), text)
    assert not has_review(report, lambda f: f.field == "grade" and "garbled" in f.reason)


# ---------- credit systems differ ----------

UK_DOC = "\n".join([
    "Thornbury University",
    "Amelia J. Whitcombe",
    "Academic Year 2023/24",
    "Module   Title   Credits   Mark %   Result",
    "CS1010   Programming Fundamentals   20   72   Pass",
    "MA1020   Discrete Mathematics   20   65   Pass",
    "CS1030   Computer Systems   20   58   Pass",
    "PH1040   Academic Skills   10   81   Pass",
    "CS2010   Algorithms   20   61   Pass",
])


def uk(code, title, credits, mark, result):
    return ParsedCourse(code, title, D(credits), mark, "Academic Year 2023/24", SURE, result=result)


def uk_transcript(*courses):
    return ParsedTranscript("transcript", 0.99, "Thornbury University", 0.99, "unknown", 0.9, "Amelia J. Whitcombe", 0.99, None, list(courses))


def test_uk_module_credits_of_twenty_are_normal_not_implausible():
    t = uk_transcript(uk("CS1010", "Programming Fundamentals", 20, "72", "Pass"), uk("MA1020", "Discrete Mathematics", 20, "65", "Pass"),
                      uk("CS1030", "Computer Systems", 20, "58", "Pass"), uk("PH1040", "Academic Skills", 10, "81", "Pass"), uk("CS2010", "Algorithms", 20, "61", "Pass"))
    report = validate_parse(t, UK_DOC)
    assert not report.needs_review, "; ".join(f"{f.field}: {f.reason}" for f in report.review_flags)


def test_a_course_far_larger_than_the_others_on_the_same_document_is_flagged():
    text = UK_DOC.replace("PH1040   Academic Skills   10", "PH1040   Academic Skills   100")
    t = uk_transcript(uk("CS1010", "Programming Fundamentals", 20, "72", "Pass"), uk("MA1020", "Discrete Mathematics", 20, "65", "Pass"),
                      uk("CS1030", "Computer Systems", 20, "58", "Pass"), uk("PH1040", "Academic Skills", 100, "81", "Pass"), uk("CS2010", "Algorithms", 20, "61", "Pass"))
    assert has_review(validate_parse(t, text), lambda f: f.course_index == 4 and f.field == "credits")


def test_a_mark_and_a_separate_result_word_are_both_checked_against_the_row():
    good_t = uk_transcript(uk("CS1010", "Programming Fundamentals", 20, "72", "Pass"))
    assert not has_review(validate_parse(good_t, UK_DOC), lambda f: f.field in ("result", "grade"))

    wrong = uk_transcript(uk("CS1010", "Programming Fundamentals", 20, "72", "Distinction"))
    assert has_review(validate_parse(wrong, UK_DOC), lambda f: f.field == "result")


# ---------- credits must add up to the document's own totals ----------

def test_transfer_credit_rows_are_left_out_of_the_comparison_when_the_document_leaves_them_out():
    text = "\n".join([
        "Lakeshore University",
        "Jordan A. Lee",
        "FALL 2024",
        "MATH 101   Calculus I   4.00   B",
        "ENGL 100   Writing   3.00   A",
        "Transfer Credit Accepted",
        "MATH 099   College Algebra   3.00   T",
        "Cumulative: Attempted 7.00  Earned 7.00",
    ])

    def t(*c):
        return ParsedTranscript("transcript", 0.99, "Lakeshore University", 0.99, "unknown", 0.9, "Jordan A. Lee", 0.99, None, list(c))

    math = ParsedCourse("MATH 101", "Calculus I", D(4), "B", "FALL 2024", SURE)
    engl = ParsedCourse("ENGL 100", "Writing", D(3), "A", "FALL 2024", SURE)
    transfer = ParsedCourse("MATH 099", "College Algebra", D(3), "T", None, FieldConfidence(0.99, 0.99, 0.99, 0.99, 0))

    assert not validate_parse(t(math, engl, transfer), text).needs_review   # 7 without the transfer row matches
    assert has_review(validate_parse(t(engl, transfer), text), lambda f: f.field == "credit_totals")  # a dropped row still breaks it


def test_a_transfer_row_does_not_hide_a_wrong_number():
    text = "\n".join([
        "Lakeshore University",
        "Jordan A. Lee",
        "MATH 101   Calculus I   4.00   B",
        "ENGL 100   Writing   3.00   A",
        "MATH 099   College Algebra   3.00   T",
        "Cumulative: Attempted 7.00",
    ])
    wrong = ParsedTranscript("transcript", 0.99, "Lakeshore University", 0.99, "unknown", 0.9, "Jordan A. Lee", 0.99, None,
                             [ParsedCourse("MATH 101", "Calculus I", D(4), "B", None, SURE), ParsedCourse("ENGL 100", "Writing", D(4), "A", None, SURE),
                              ParsedCourse("MATH 099", "College Algebra", D(3), "T", None, SURE)])
    assert has_review(validate_parse(wrong, text), lambda f: f.field in ("credit_totals", "credits"))


def test_credits_that_add_up_to_the_printed_total_pass():
    assert not check(good()).needs_review   # 4 + 4 = "Attempted 8.00"


def test_a_wrong_credit_column_breaks_the_sum_and_is_flagged():
    # 3.7 is a grade point on MATH 151's own row, so the row check passes; the total (8.00) does not
    report = check(good(ParsedCourse("MATH 151", "Calculus I", D("3.7"), "A-", "Fall Semester 2025", SURE), econ()))
    assert has_review(report, lambda f: f.field == "credit_totals" and "7.7" in f.reason and "8.00" in f.reason)


def test_a_dropped_course_breaks_the_sum_and_is_flagged():
    assert has_review(check(good(math_())), lambda f: f.field == "credit_totals")


def test_term_lines_and_a_cumulative_line_are_both_understood():
    text = LAKESHORE + "\n".join([
        "",
        "",
        "SPRING SEMESTER 2026",
        "CIS 210   Data Structures   4.00   B   3.0   12.00",
        "Term: Attempted 4.00 Earned 4.00 GPA 3.00",
        "CUMULATIVE   Attempted 12.00 Earned 12.00",
    ])
    third = ParsedCourse("CIS 210", "Data Structures", D(4), "B", "Spring Semester 2026", SURE)
    assert not check(good(math_(), econ(), third), text).needs_review
    assert check(good(math_(), econ()), text).needs_review   # 8 matches neither 12 nor 8+4


def test_a_document_without_printed_totals_is_not_cross_checked():
    t = ParsedTranscript("transcript", 0.99, "Harbor College", 0.99, "quarter", 0.95, "Lee, Jordan A.", 0.99, None,
                         [ParsedCourse("CS 12", "Introduction to Programming", D(4), "B+", "Winter Quarter 2026", SURE)])
    assert not check(t, HARBOR).needs_review


# ---------- the value must be on the course's own row ----------

WITH_GRADING_KEY = LAKESHORE + "\nGRADING KEY A 4.0 A- 3.7 B+ 3.3 B 3.0 B- 2.7 C+ 2.3 C 2.0"


def test_a_grade_printed_elsewhere_but_not_on_the_courses_row_is_flagged():
    # B+ is in the grading key, but MATH 151's row says A-
    report = check(good(ParsedCourse("MATH 151", "Calculus I", D(4), "B+", "Fall Semester 2025", SURE)), WITH_GRADING_KEY)
    assert has_review(report, lambda f: f.course_index == 1 and f.field == "grade")


def test_credits_printed_elsewhere_but_not_on_the_courses_row_are_flagged():
    # 3.7 is in the grading key and on MATH 151's own row as a grade point, but 3.3 is only a grade point for ECON 201
    report = check(good(ParsedCourse("MATH 151", "Calculus I", D("3.3"), "A-", "Fall Semester 2025", SURE)), WITH_GRADING_KEY)
    assert has_review(report, lambda f: f.course_index == 1 and f.field == "credits" and "same row" in f.reason)


def test_the_real_values_on_the_row_still_pass_with_a_grading_key_present():
    assert not check(good(), WITH_GRADING_KEY).needs_review


# ---------- model confidence ----------

def test_low_confidence_on_one_field_flags_exactly_that_field():
    shaky = replace(math_(), confidence=FieldConfidence(0.99, 0.99, 0.99, 0.55, 0.99))
    report = check(good(shaky, econ()))
    assert len(report.review_flags) == 1
    flag = report.review_flags[0]
    assert flag.course_index == 1
    assert flag.field == "grade"
    assert "0.55" in flag.reason


def test_the_threshold_is_adjustable_and_the_boundary_is_inclusive():
    edge = replace(math_(), confidence=FieldConfidence(0.8, 0.8, 0.8, 0.8, 0.8))
    assert not check(good(edge, econ())).needs_review
    assert check(good(edge, econ()), threshold=0.81).needs_review


def test_low_confidence_on_the_header_is_flagged():
    t = replace(good(), institution_confidence=0.4, student_name_confidence=0.3, document_type_confidence=0.5)
    flds = {f.field for f in check(t).review_flags}
    assert "institution" in flds
    assert "student_name" in flds
    assert "document_type" in flds


# ---------- missing values ----------

def test_a_missing_essential_value_is_flagged_for_review():
    report = check(good(ParsedCourse(None, "Calculus I", None, "A-", "Fall Semester 2025", FieldConfidence(0, 0.9, 0, 0.9, 0.9))))
    assert has_review(report, lambda f: f.field == "code" and "not found" in f.reason)
    assert has_review(report, lambda f: f.field == "credits" and "not found" in f.reason)


def test_a_missing_term_is_only_information():
    report = check(good(ParsedCourse("MATH 151", "Calculus I", D(4), "A-", None, FieldConfidence(0.99, 0.99, 0.99, 0.99, 0)), econ()))
    assert not report.needs_review
    assert any(f.field == "term" and f.severity == FlagSeverity.Info for f in report.flags)


def test_no_courses_at_all_is_flagged():
    t = ParsedTranscript("transcript", 0.99, "Lakeshore Community College", 0.99, "semester", 0.9, "Jordan A. Lee", 0.99, None, [])
    assert has_review(check(t), lambda f: f.field == "courses")


# ---------- plausibility ----------

@pytest.mark.parametrize("credits", [0, -4, 70])
def test_implausible_credit_values_are_flagged(credits):
    text = LAKESHORE + f"\nMATH 152   Calculus II   {credits}.00   B   3.0   0"
    report = check(good(ParsedCourse("MATH 152", "Calculus II", D(credits), "B", "Fall Semester 2025", SURE)), text)
    assert has_review(report, lambda f: f.field == "credits" and "plausible" in f.reason)


# ---------- document type ----------

@pytest.mark.parametrize("type_", ["syllabus", "other"])
def test_a_document_that_is_not_a_transcript_is_flagged(type_):
    assert has_review(check(replace(good(), document_type=type_)), lambda f: f.field == "document_type" and type_ in f.reason)


# ---------- information only ----------

def test_an_unknown_calendar_is_information_not_review():
    report = check(replace(good(), calendar="unknown", calendar_confidence=0))
    assert not report.needs_review
    assert any(f.field == "calendar" and f.severity == FlagSeverity.Info for f in report.flags)


def test_a_repeated_row_is_noted_but_does_not_block():
    report = check(good(math_(), math_()))
    assert not report.needs_review
    assert any(f.field == "courses" and "2 times" in f.reason for f in report.flags)
