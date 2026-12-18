"""Page columns versus table columns, on synthetic pages shaped like real transcripts."""
from tests.agents.test_pdf_helper import build
from transfer_agent.agents.documents.pdf_text_extractor import extract

SIZE = 8
STEP = 11


def _lines(pdf):
    return [l.strip() for l in extract(pdf).text.split("\n") if l.strip() and not l.strip().startswith("---")]


def _column(x, top, lines):
    items, y = [], top
    for line in lines:
        items.append((x, y, SIZE, line))
        y -= STEP
    return items


def _row(x, y, label, credits, grade, points, numbers_at):
    """A course row: code and title on the left, credits / grade / points as columns on the right of the same column."""
    return [(x, y, SIZE, label), (numbers_at, y, SIZE, credits), (numbers_at + 40, y, SIZE, grade), (numbers_at + 70, y, SIZE, points)]


def _left(n, what="first"):
    return [f"Left column sentence number {i} about the {what} term" for i in range(1, n + 1)]


def _right(n):
    return [f"Right column sentence number {i} about the later term" for i in range(1, n + 1)]


def test_two_page_columns_are_read_one_after_the_other_with_the_title_kept_on_top():
    items = [(150, 560, 10, "Unofficial Transcript spanning both columns")]
    # different baselines on each side, as in real documents
    items += _column(40, 520, _left(14))
    items += _column(420, 515, _right(14))

    lines = _lines(build([items], 792, 612))

    assert lines[0] == "Unofficial Transcript spanning both columns"
    assert lines[1:15] == _left(14)
    assert lines[15:29] == _right(14)


def test_a_footer_across_both_columns_stays_below_them():
    items = _column(40, 540, _left(12)) + _column(420, 535, _right(12))
    items.append((150, 360, 10, "End of the unofficial transcript across the whole page"))

    lines = _lines(build([items], 792, 612))

    assert lines[-1] == "End of the unofficial transcript across the whole page"
    assert lines[11] == "Left column sentence number 12 about the first term"
    assert lines[12] == "Right column sentence number 1 about the later term"


def test_columns_on_an_identical_line_grid_are_left_unsplit_but_reported():
    # Indistinguishable from a table's label and value columns, so rows are never split; the extraction says so.
    items = _column(40, 540, _left(14)) + _column(420, 540, _right(14))

    result = extract(build([items], 792, 612))

    assert "number 1 about the first term   Right column sentence number 1" in result.text
    assert any("page 1" in w and "columns" in w for w in result.warnings)


def _table():
    items = []
    for i in range(16):
        items += _row(40, 700 - i * STEP, f"COURSE {100 + i} Introduction to Subject Number {i}", "4.00", "B+", "13.20", 430)
    return items


def test_a_plain_table_gives_no_column_warning():
    assert extract(build([_table()])).warnings == []


def test_a_plain_table_is_never_split_even_though_its_columns_have_empty_strips_between_them():
    # label column on the left, number columns far right: each row must stay on one line
    lines = _lines(build([_table()]))

    assert len(lines) == 16
    for i in range(16):
        assert lines[i].startswith(f"COURSE {100 + i}")
        assert lines[i].endswith("4.00   B+   13.20")


def test_page_columns_that_each_hold_their_own_tables_keep_every_row_together():
    # The shape of a two-column graduate transcript: terms flow down the left column then the right,
    # and each column has its own label | number columns.
    items = []
    for i in range(12):
        items += _row(36, 540 - i * STEP, f"LEFTCODE {5000 + i} Left Course Title {i}", "3.00", "A-", "11.100", 250)
    for i in range(10):
        items += _row(420, 535 - i * STEP, f"RIGHTCODE {6000 + i} Right Course Title {i}", "3.00", "B", "9.000", 640)

    lines = _lines(build([items], 792, 612))

    assert len(lines) == 22
    for i in range(12):
        assert lines[i].startswith(f"LEFTCODE {5000 + i} Left Course Title {i}")
        assert lines[i].endswith("3.00   A-   11.100")
    for i in range(10):
        assert lines[12 + i].startswith(f"RIGHTCODE {6000 + i} Right Course Title {i}")
        assert lines[12 + i].endswith("3.00   B   9.000")


def test_a_small_page_with_a_gap_in_the_middle_is_not_treated_as_columns():
    items = _column(40, 700, ["Name   Jordan Lee", "Program   Computer Science", "Term   Fall 2025"])
    items += _column(400, 700, ["ID   12345", "Status   Active", "Standing   Good"])

    lines = _lines(build([items]))

    assert len(lines) == 3
    assert "Jordan Lee" in lines[0]
    assert "12345" in lines[0]
