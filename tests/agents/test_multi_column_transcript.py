"""Case C: the synthetic two-column graduate transcript (tools/SeedData). Stands in for real registrar printouts of that layout."""
import json
import re

import pytest

from tests.agents.test_pdf_helper import TRANSCRIPTS
from transfer_agent.agents.documents.pdf_text_extractor import extract

pytestmark = pytest.mark.skipif(not TRANSCRIPTS.exists(), reason="data/synthetic/transcripts not generated")

PDF = "Northfield_State_Transcript_Riley_Parker.pdf"


def test_every_course_row_is_whole_and_sits_under_its_own_term_heading():
    result = extract((TRANSCRIPTS / PDF).read_bytes())
    assert result.success, result.error
    assert not result.looks_scanned
    assert result.warnings == []

    expected = json.loads((TRANSCRIPTS / "Case_C_expected.json").read_text(encoding="utf-8"))["courses"]

    # Walk the text top to bottom, remembering the latest term heading; collect every course row found under it.
    term = ""
    found = []
    for line in (l.strip() for l in result.text.split("\n")):
        if re.search(r"^20\d\d (Fall|Spring)\Z", line):
            term = line
        elif re.search(r"^[A-Z]{4}\s+\d{4}\s+\S", line):
            found.append((term, line))

    assert len(found) == len(expected)
    for i, e in enumerate(expected):
        parts = e["code"].split(" ")
        g = e.get("grade")
        grade = r"(\s+)" if not isinstance(g, str) else rf"\s+{re.escape(g)}\s+"
        attempted = f"{float(e['credits']):.2f}"
        earned = f"{float(e['credits_earned']):.2f}"
        pattern = rf"^{parts[0]}\s+{parts[1]}\s+{re.escape(e['title'])}\s+{attempted}\s+{earned}{grade}[0-9]+\.[0-9]{{3}}\Z"
        assert found[i][0] == e["term"], f'{e["code"]} should be under "{e["term"]}" but is under "{found[i][0]}"'
        assert re.search(pattern, found[i][1]), f'row {i + 1} is not whole: "{found[i][1]}"'


def test_the_special_topic_line_stays_with_its_course_and_no_number_column_is_left_stranded():
    text = extract((TRANSCRIPTS / PDF).read_bytes()).text
    lines = [l.strip() for l in text.split("\n")]

    special = next((i for i, l in enumerate(lines) if l.startswith("CSCI   5300 Special Topics")), -1)
    assert special >= 0
    assert lines[special + 1].startswith("Course Topic:   Applied Machine Learning")

    # a points value alone on a line would mean a column was peeled off from its rows
    assert not any(re.search(r"^[0-9]+\.[0-9]{3}\Z", l) for l in lines)
