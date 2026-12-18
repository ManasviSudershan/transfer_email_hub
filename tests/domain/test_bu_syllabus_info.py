from decimal import Decimal

import pytest

from transfer_agent.domain.equivalency.bu_syllabus_info import code_from_file_name, parse_header


@pytest.mark.parametrize("file,code", [
    ("CAS_CS_112_Syllabus.pdf", "CAS CS 112"),
    ("CAS_BI_107_Syllabus.pdf", "CAS BI 107"),
    ("cas_ma_123_syllabus.PDF", "CAS MA 123"),
    ("CAS_PS_336.pdf", "CAS PS 336"),
    ("CAS CS 320 Syllabus.pdf", "CAS CS 320"),
])
def test_the_course_code_is_read_from_a_bu_file_name(file, code):
    assert code_from_file_name(file) == code


@pytest.mark.parametrize("file", ["BIOL 220.pdf", "CIS 210.pdf", "notes.pdf", "Lakeshore_CC_Transcript_Jordan_Lee.pdf"])
def test_other_files_are_not_bu_syllabus_names(file):
    assert code_from_file_name(file) is None


def test_the_first_page_gives_code_title_term_units_and_version():
    text = "BOSTON UNIVERSITY\nCollege of Arts & Sciences  Department of Computer Science\nCAS CS 112: Introduction to Computer Science 2\nCourse Syllabus  Fall 2026  4 Units\nVersion 1.0 - sample syllabus with synthetic data\n1. COURSE INFORMATION"
    h = parse_header(text)
    assert h.code == "CAS CS 112"
    assert h.title == "Introduction to Computer Science 2"
    assert h.term == "Fall 2026"
    assert h.units == Decimal(4)
    assert h.version == "1.0"


def test_a_page_without_that_header_gives_nothing_rather_than_a_guess():
    h = parse_header("Some other document\nWeek 1: topics")
    assert h.code is None and h.term is None and h.units is None and h.version is None


@pytest.mark.parametrize("text,term", [
    ("CAS CS 112: Intro\nCourse Syllabus • Fall 2026 • 4 Units\nVersion 1.0", "Fall 2026"),
    ("CAS CS 112: Intro\nCourse Syllabus | Spring 2027 | 4 Units", "Spring 2027"),
    ("CAS CS 112: Intro\nCourse Syllabus - Fall 2026 - 4 Units", "Fall 2026"),
])
def test_separators_around_the_term_are_not_part_of_it(text, term):
    assert parse_header(text).term == term
