"""One test per synthetic layout (Cases D, E, F; A and C have their own tests): every course of the answer key must come out as one
line holding its code, its title and its credits and grade exactly as printed, and a plain table must raise no layout warning."""
import json

import pytest

from tests.agents.test_pdf_helper import TRANSCRIPTS
from transfer_agent.agents.documents.pdf_text_extractor import extract

pytestmark = pytest.mark.skipif(not TRANSCRIPTS.exists(), reason="data/synthetic/transcripts not generated")


@pytest.mark.parametrize("pdf,key,pages", [
    ("Thornbury_University_Transcript_Amelia_Whitcombe.pdf", "Case_D_expected.json", 1),
    ("TH_Rheinfeld_Transcript_Lukas_Brandt.pdf", "Case_E_expected.json", 1),
    ("Cedar_Valley_Transcript_Marcus_Okoye.pdf", "Case_F_expected.json", 2),
])
def test_every_course_row_is_whole_and_no_layout_warning_is_raised(pdf, key, pages):
    result = extract((TRANSCRIPTS / pdf).read_bytes())
    assert result.success, result.error
    assert not result.looks_scanned
    assert result.pages_read == pages
    assert result.warnings == []

    courses = json.loads((TRANSCRIPTS / key).read_text(encoding="utf-8"))["courses"]
    lines = [l.strip() for l in result.text.split("\n")]

    for c in courses:
        code, title, credits, grade = c["code"], c["title"], c["credits"], c["grade"]
        line = next((l for l in lines if title in l), None)
        assert line is not None, f'no line holds the title "{title}"'
        tokens = line.split()

        at = -1  # the parts of the code, in order (a subject and a number may be separate columns)
        for part in code.split(" "):
            found = tokens.index(part, at + 1) if part in tokens[at + 1:] else -1
            assert found > at, f'"{line}" lacks the code {code}'
            at = found
        assert credits in tokens, f'"{line}" lacks the credits {credits}'
        assert grade in tokens, f'"{line}" lacks the grade {grade}'


def test_the_repeating_page_header_is_extracted_once_per_page_and_the_transfer_section_is_kept():
    text = extract((TRANSCRIPTS / "Cedar_Valley_Transcript_Marcus_Okoye.pdf").read_bytes()).text
    assert sum(1 for l in text.split("\n") if "CEDAR VALLEY UNIVERSITY - OFFICIAL TRANSCRIPT" in l) == 2
    assert "Transfer Credit Accepted" in text
    assert "Lakeview Community College" in text
