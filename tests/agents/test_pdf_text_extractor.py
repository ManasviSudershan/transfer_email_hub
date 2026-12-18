import json
import re
from decimal import Decimal

import pytest

from tests.agents.test_pdf_helper import TRANSCRIPTS, build
from transfer_agent.agents.documents import pdf_text_extractor as px
from transfer_agent.agents.documents.pdf_text_extractor import extract

needs_data = pytest.mark.skipif(not TRANSCRIPTS.exists(), reason="data/synthetic/transcripts not generated")


def _read(*pages):
    return extract(build(list(pages)))


# ---------- the real Case A transcripts (task 1.5) ----------

@needs_data
@pytest.mark.parametrize("file,institution", [
    ("Lakeshore_CC_Transcript_Jordan_Lee.pdf", "Lakeshore Community College"),
    ("Harbor_College_Transcript_Jordan_Lee.pdf", "Harbor College"),
])
def test_every_course_of_a_real_transcript_comes_out_as_one_intact_line(file, institution):
    result = extract((TRANSCRIPTS / file).read_bytes())

    assert result.success, result.error
    assert not result.looks_scanned
    assert result.pages_read == 1
    assert result.warnings == []
    assert institution.lower() in result.text.lower()
    assert "Jordan" in result.text
    assert "Lee" in result.text

    expected = [e for e in json.loads((TRANSCRIPTS / "Case_A_expected.json").read_text(encoding="utf-8"))
                if e["institution"] == institution]
    assert len(expected) == 1
    lines = [l.rstrip("\r") for l in result.text.split("\n")]

    checked = 0
    for term in expected[0]["terms"]:
        assert term["term"].lower() in result.text.lower()
        for course in term["courses"]:
            code, title, grade = course["code"], course["title"], course["grade"]
            credits = Decimal(str(course["credits"]))
            matching = [l for l in lines if title in l]
            assert len(matching) == 1, f'no single line holds the title "{title}"'
            tokens = matching[0].split()
            # Harbor prints subject and number in separate columns ("CS   12"), so check the parts in order, not one string.
            at = -1
            for part in code.split(" "):
                found = tokens.index(part, at + 1) if part in tokens[at + 1:] else -1
                assert found > at, f'"{matching[0]}" lacks the code {code}'
                at = found
            assert grade in tokens, f'"{matching[0]}" lacks the grade {grade}'

            def is_credit(t):
                try:
                    return Decimal(t) == credits
                except Exception:
                    return False
            assert any(is_credit(t) for t in tokens), f'"{matching[0]}" lacks the credit value {credits}'
            checked += 1
    assert checked > 0


@needs_data
def test_the_two_transcripts_keep_their_different_vocabulary():
    lake = extract((TRANSCRIPTS / "Lakeshore_CC_Transcript_Jordan_Lee.pdf").read_bytes()).text
    harbor = extract((TRANSCRIPTS / "Harbor_College_Transcript_Jordan_Lee.pdf").read_bytes()).text
    assert "CREDITS" in lake
    assert "Cumulative GPA 3.46" in lake
    assert "QTR UNITS" in harbor
    assert "Quarter GPA 3.30" in harbor


# ---------- hand-built PDFs: layout rules ----------

def test_words_close_together_are_one_phrase_and_far_apart_are_columns():
    r = _read([(72, 700, 12, "Calculus I"), (300, 700, 12, "4.00"), (360, 700, 12, "A-")])
    assert "Calculus I   4.00   A-" in r.text


def test_lines_come_out_top_to_bottom_whatever_order_they_were_drawn_in():
    r = _read([(72, 500, 12, "third"), (72, 700, 12, "first"), (72, 600, 12, "second")])
    lines = [l.strip() for l in r.text.split("\n") if not l.strip().startswith("---")]
    assert lines == ["first", "second", "third"]


def test_a_slightly_raised_word_stays_on_its_line():
    r = _read([(72, 700.0, 12, "Hello"), (110, 700.6, 12, "world")])
    assert "Hello world" in r.text


def test_pages_are_marked_and_kept_in_order():
    r = _read([(72, 700, 12, "alpha")], [(72, 700, 12, "beta")])
    assert r.page_count == 2
    t = r.text
    assert t.index("page 1 of 2") < t.index("alpha") < t.index("page 2 of 2") < t.index("beta")


def test_parentheses_and_backslashes_survive():
    r = _read([(72, 700, 12, r"CS 101 (Intro) a\b")])
    assert r"CS 101 (Intro) a\b" in r.text


# ---------- scans, damage and limits ----------

def test_a_pdf_with_no_text_is_reported_as_a_probable_scan():
    r = _read([], [])
    assert r.success
    assert r.looks_scanned
    assert r.char_count == 0
    assert any("scan" in w for w in r.warnings)


def test_a_pdf_with_only_a_few_stray_characters_is_still_a_probable_scan():
    r = _read([(72, 700, 12, "p. 1")])
    assert r.looks_scanned


@pytest.mark.parametrize("content", ["this is not a pdf at all", "%PDF-1.4 but then nothing useful", ""])
def test_garbage_is_a_failed_result_not_an_exception(content):
    r = extract(content.encode("ascii"))
    assert not r.success
    assert r.error and r.error.strip()


@needs_data
def test_a_truncated_real_pdf_never_throws():
    data = (TRANSCRIPTS / "Lakeshore_CC_Transcript_Jordan_Lee.pdf").read_bytes()
    r = extract(data[: len(data) // 2])
    assert r.success or (r.error and r.error.strip())


def test_only_the_first_pages_are_read_of_a_huge_pdf():
    pages = [[(72.0, 700.0, 12.0, f"page content number {i} with enough text to count as a real page")]
             for i in range(px.MAX_PAGES + 5)]
    r = extract(build(pages))
    assert r.page_count == px.MAX_PAGES + 5
    assert r.pages_read == px.MAX_PAGES
    assert any("only the first" in w for w in r.warnings)
    assert f"number {px.MAX_PAGES + 1} " not in r.text


def test_the_timeout_wrapper_returns_the_same_text():
    data = build([[(72, 700, 12, "hello transcript")]])
    assert px.extract_with_timeout(data).text == extract(data).text


def test_docx_text_is_extracted():
    import io

    import docx

    d = docx.Document()
    d.add_paragraph("Syllabus for CS 101")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text = "Week 1"
    t.rows[0].cells[1].text = "Intro"
    buf = io.BytesIO()
    d.save(buf)
    r = px.extract_docx(buf.getvalue())
    assert r.success and "Syllabus for CS 101" in r.text and "Week 1   Intro" in r.text
    assert not px.extract_docx(b"nope").success
