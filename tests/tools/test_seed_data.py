"""The synthetic data generator (tools/seed_data): everything it writes is parseable by PdfTextExtractor and says what the answer keys say."""
import json
import re
from pathlib import Path

import pytest

from tools.seed_data import program
from transfer_agent.agents.documents.pdf_text_extractor import extract


@pytest.fixture(scope="module")
def out(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("seed")
    program.generate_all(root)
    return root


def text_of(path: Path):
    result = extract(path.read_bytes())
    assert result.success, result.error
    return result


def test_the_default_output_folder_is_not_the_checked_in_data():
    assert program.DEFAULT_OUT.as_posix() == "data/synthetic_regenerated"


def test_every_pdf_can_be_read_by_the_extractor(out):
    pdfs = sorted(out.rglob("*.pdf"))
    assert len(pdfs) >= 16
    for pdf in pdfs:
        assert extract(pdf.read_bytes()).success, pdf.name


def test_case_a_transcripts_carry_every_course_of_the_answer_key(out):
    key = json.loads((out / "transcripts" / "Case_A_expected.json").read_text(encoding="utf-8"))
    files = {"Lakeshore Community College": "Lakeshore_CC_Transcript_Jordan_Lee.pdf", "Harbor College": "Harbor_College_Transcript_Jordan_Lee.pdf"}
    assert [k["institution"] for k in key] == list(files)
    for school in key:
        text = text_of(out / "transcripts" / files[school["institution"]]).text
        for term in school["terms"]:
            assert term["term"].upper() in text.upper()
            for c in term["courses"]:
                subject, number = c["code"].split(" ")
                assert re.search(rf"{subject}\s+{number}\s+{re.escape(c['title'])}", text), c["code"]
    lake = text_of(out / "transcripts" / files["Lakeshore Community College"]).text
    assert "Term: Attempted 12.00 Earned 12.00 Quality Points 44.00 GPA 3.67" in lake
    assert "Cumulative GPA 3.46" in lake
    harbor = text_of(out / "transcripts" / files["Harbor College"]).text
    assert "QTR UNITS" in harbor and "Quarter GPA 3.30" in harbor


def test_two_column_transcript_rows_are_whole_and_under_their_term(out):
    result = text_of(out / "transcripts" / "Northfield_State_Transcript_Riley_Parker.pdf")
    assert not result.looks_scanned and result.warnings == []
    expected = json.loads((out / "transcripts" / "Case_C_expected.json").read_text(encoding="utf-8"))["courses"]
    term, found = "", []
    for line in (l.strip() for l in result.text.split("\n")):
        if re.search(r"^20\d\d (Fall|Spring)\Z", line):
            term = line
        elif re.search(r"^[A-Z]{4}\s+\d{4}\s+\S", line):
            found.append((term, line))
    assert len(found) == len(expected) == 10
    for i, e in enumerate(expected):
        parts = e["code"].split(" ")
        grade = r"(\s+)" if not isinstance(e["grade"], str) else rf"\s+{re.escape(e['grade'])}\s+"
        pattern = rf"^{parts[0]}\s+{parts[1]}\s+{re.escape(e['title'])}\s+{float(e['credits']):.2f}\s+{float(e['credits_earned']):.2f}{grade}[0-9]+\.[0-9]{{3}}\Z"
        assert found[i][0] == e["term"]
        assert re.search(pattern, found[i][1]), found[i][1]
    lines = [l.strip() for l in result.text.split("\n")]
    special = next(i for i, l in enumerate(lines) if l.startswith("CSCI   5300 Special Topics"))
    assert lines[special + 1].startswith("Course Topic:   Applied Machine Learning")
    assert not any(re.search(r"^[0-9]+\.[0-9]{3}\Z", l) for l in lines)


@pytest.mark.parametrize("pdf,key,code_pattern", [
    ("Thornbury_University_Transcript_Amelia_Whitcombe.pdf", "Case_D_expected.json", r"{code}\s+{title}\s+{credits}\s+{grade}\s+{result}"),
    ("TH_Rheinfeld_Transcript_Lukas_Brandt.pdf", "Case_E_expected.json", r"{code}\s+{title}\s+{credits}\s+{grade}"),
    ("Cedar_Valley_Transcript_Marcus_Okoye.pdf", "Case_F_expected.json", r"{term}\s+{subj}\s+{cat}\s+{title}\s+{credits}\s+{grade}"),
])
def test_other_layouts_match_their_answer_keys(out, pdf, key, code_pattern):
    text = text_of(out / "transcripts" / pdf).text
    answer = json.loads((out / "transcripts" / key).read_text(encoding="utf-8"))
    assert answer["student_name"].split(" ")[0] in text or "Student" in text
    for c in answer["courses"]:
        subj, _, cat = c["code"].partition(" ")
        pattern = code_pattern.format(code=re.escape(c["code"]), title=re.escape(c["title"]), credits=re.escape(c["credits"]), grade=re.escape(c["grade"]),
                                      result=re.escape(c.get("result") or ""), term=re.escape(c["term"] or ""), subj=re.escape(subj), cat=re.escape(cat))
        if c["term"] is None:  # the transfer-credit section of the flat layout
            pattern = rf"{re.escape(subj)}\s+{re.escape(cat)}\s+{re.escape(c['title'])}\s+{re.escape(c['credits'])}\s+{re.escape(c['grade'])}"
        assert re.search(pattern, text), c["code"]


def test_the_flat_transcript_has_two_pages_with_a_repeating_header(out):
    result = text_of(out / "transcripts" / "Cedar_Valley_Transcript_Marcus_Okoye.pdf")
    assert result.page_count == 2
    assert result.text.count("CEDAR VALLEY UNIVERSITY - OFFICIAL TRANSCRIPT") == 2
    assert "Page 1 of 2" in result.text and "Page 2 of 2" in result.text


def test_the_ects_layout_keeps_decimal_commas(out):
    text = text_of(out / "transcripts" / "TH_Rheinfeld_Transcript_Lukas_Brandt.pdf").text
    assert re.search(r"INF-101\s+Introduction to Programming\s+6\s+1,7", text)
    assert "Wintersemester 2023/24" in text


def test_halvorsen_transcript(out):
    text = text_of(out / "transcripts" / "Halvorsen_Institute_Transcript_Satyendra_Kumar.pdf").text
    assert "HALVORSEN INSTITUTE OF TECHNOLOGY" in text and "Satyendra Kumar" in text
    assert re.search(r"CS 301\s+Design and Analysis of Algorithms\s+4\.0\s+A-", text)


def test_documents_that_are_not_transcripts(out):
    syllabus = text_of(out / "transcripts" / "NSU_CS112_Syllabus.pdf")
    assert "Learning outcomes" in syllabus.text and "Weekly schedule" in syllabus.text
    menu = text_of(out / "transcripts" / "Cafe_Weekly_Menu.pdf")
    assert "Weekly Lunch Menu" in menu.text
    blank = text_of(out / "transcripts" / "Blank_Page.pdf")
    assert blank.looks_scanned and blank.char_count == 0


def test_the_scanned_variant_has_no_text_layer(out):
    scan = out / "transcripts" / "Lakeshore_CC_Transcript_Jordan_Lee_SCAN.pdf"
    if not scan.exists():
        pytest.skip("pypdfium2 is not installed")
    assert text_of(scan).looks_scanned


def test_student_syllabi(out):
    folder = out / "student_syllabi"
    assert sorted(p.name for p in folder.glob("*.pdf")) == ["BIOL 220.pdf", "CIS 210.pdf", "CS 12.pdf", "MUS 101.pdf", "MUS 150.pdf"]
    cis = text_of(folder / "CIS 210.pdf").text
    assert "CIS 210: Data Structures" in cis and "Linked lists" in cis and "Binary search trees" in cis
    assert "NOTE TO THE EVALUATION SYSTEM" in text_of(folder / "MUS 150.pdf").text
    assert "Week 10" in text_of(folder / "CS 12.pdf").text


def test_answer_keys_equal_the_checked_in_ones_when_present(out):
    checked_in = program.find_root() / "data" / "synthetic" / "transcripts"
    for name in ("Case_A_expected.json", "Case_C_expected.json", "Case_D_expected.json", "Case_E_expected.json", "Case_F_expected.json"):
        if (checked_in / name).exists():
            assert json.loads((out / "transcripts" / name).read_text(encoding="utf-8")) == json.loads((checked_in / name).read_text(encoding="utf-8")), name


def test_main_writes_to_the_given_folder(tmp_path, capsys):
    assert program.main(["--out", str(tmp_path / "x")]) == 0
    assert (tmp_path / "x" / "transcripts" / "Case_A_expected.json").exists()
    assert "Wrote" in capsys.readouterr().out
