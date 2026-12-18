"""Port of Documents/PdfTextExtractor.cs.

Text from a digital (not scanned) PDF, rebuilt line by line so that table rows stay on one line:
  MATH 151   Calculus I      4.00   A-
A page laid out in columns (terms flowing down the left column, then the right) is read one column at a time, with any
line that spans both columns (a title, a footer) kept in its place.
A scan has no text layer; it is reported as looks_scanned so a later step (vision) or a person can take over. The C# did no
OCR, so neither does extract(): render_pdf_pages_png / image_content_blocks are optional helpers for that later step.
The PDF is untrusted input: size and page limits apply, and any parser failure becomes a result, never an exception.
"""
from __future__ import annotations

import base64
import io
import math
import re
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from typing import Callable

MAX_PAGES = 40
MIN_CHARS_PER_PAGE = 40            # below this on average, the PDF is almost certainly an image
TIMEOUT_SECONDS = 30

# Two words closer than this (in line heights) are one phrase; further apart they are separate table columns.
COLUMN_GAP = 1.5

# Page-column detection (find_gutter). A table's own columns also leave empty strips, so a strip only counts as a page
# gutter when real text sits on both sides of it: a table's number columns are mostly numbers, a page column is mostly words.
MAX_COLUMN_DEPTH = 2               # at most three columns
MIN_WORDS_FOR_COLUMNS = 40
MIN_GUTTER_IN_LINE_HEIGHTS = 1.5   # and at least 8 points
MAX_CROSSING_LINES = 0.12          # share of lines allowed to run across the gutter (titles, footers)
MIN_SIDE_SHARE = 0.2               # each side must hold this share of all words
MIN_TEXTY_SHARE = 0.3              # ...and this share of them must be real words, not numbers or grades
MIN_LINES_PER_SIDE = 6             # a handful of lines is a small table, not a page column
MAX_PAIRED_SHARE = 0.8             # in a table, nearly every line on one side shares its baseline with a line on the other
MAX_NUMERIC_SHARE = 0.45           # a side that is mostly numbers is a table's number columns, not a page column
MIN_WORDS_PER_LINE_FOR_WARNING = 5  # only a page of running text (not a table's short cells) justifies the "columns" warning


@dataclass(frozen=True, slots=True)
class PdfExtraction:
    success: bool
    text: str
    page_count: int
    pages_read: int
    char_count: int
    looks_scanned: bool
    error: str | None
    warnings: list[str] = field(default_factory=list)

    @staticmethod
    def failed(error: str) -> "PdfExtraction":
        return PdfExtraction(False, "", 0, 0, 0, False, error, [])


@dataclass(frozen=True, slots=True)
class Word:
    text: str
    left: float
    right: float
    baseline: float     # PDF y (grows upwards), rounded to 0.1
    height: float       # largest font size of its letters


@dataclass(frozen=True, slots=True)
class Gutter:
    left: float
    right: float

    @property
    def middle(self) -> float:
        return (self.left + self.right) / 2


# ---------------------------------------------------------------- public entry points

def extract_with_timeout(pdf: bytes, timeout: float = TIMEOUT_SECONDS) -> PdfExtraction:
    """C# ExtractAsync: same result as extract(), but gives up after the timeout."""
    ex = ThreadPoolExecutor(max_workers=1)
    try:
        return ex.submit(extract, pdf).result(timeout=timeout)
    except FutureTimeout:
        return PdfExtraction.failed(f"reading the PDF took longer than {timeout:0.0f} seconds")
    finally:
        ex.shutdown(wait=False)


def extract(pdf: bytes) -> PdfExtraction:
    if len(pdf) == 0:
        return PdfExtraction.failed("the file is empty")
    try:
        import pdfplumber

        with pdfplumber.open(io.BytesIO(pdf)) as document:
            warnings: list[str] = []
            page_count = len(document.pages)
            to_read = min(page_count, MAX_PAGES)
            if page_count > MAX_PAGES:
                warnings.append(f"the PDF has {page_count} pages; only the first {MAX_PAGES} were read")

            text: list[str] = []
            chars = 0
            for n in range(1, to_read + 1):
                lines, ambiguous = _page_lines(_page_words(document.pages[n - 1]))
                if ambiguous:
                    warnings.append(f"page {n} may have text in columns that could not be separated safely, so lines from different columns can be mixed")
                chars += sum(sum(1 for c in l if not c.isspace()) for l in lines)
                text.append(f"--- page {n} of {page_count} ---")
                text.extend(lines)

            scanned = to_read == 0 or chars / to_read < MIN_CHARS_PER_PAGE
            if scanned:
                warnings.append("the PDF has little or no text layer; it is probably a scan or an image")
            return PdfExtraction(True, "\n".join(text).rstrip(), page_count, to_read, chars, scanned, None, warnings)
    except MemoryError:
        raise
    except Exception as ex:  # encrypted, truncated, or not a PDF at all
        return PdfExtraction.failed(f"could not read the PDF ({type(ex).__name__}: {ex})")


def _page_words(page) -> list[Word]:
    words = []
    for w in page.extract_words(return_chars=True):
        if not w["text"].strip():
            continue
        letters = w["chars"]
        words.append(Word(w["text"], float(w["x0"]), float(w["x1"]),
                          round(float(letters[0]["matrix"][5]), 1), max(float(c["size"]) for c in letters)))
    return words


def _page_lines(words: list[Word]) -> tuple[list[str], bool]:
    lines = _layout(words, 0)
    # Nothing was split, yet a strip exists that would be a page gutter if the two sides did not line up row for row.
    ambiguous = _find_gutter(words) is None and len(words) >= MIN_WORDS_FOR_COLUMNS and _looks_like_columns_on_aligned_rows(words)
    return lines, ambiguous


# ---------------------------------------------------------------- layout

def _layout(words: list[Word], depth: int) -> list[str]:
    """Reads a region top to bottom. If it holds page columns, they are read one after the other; each column may itself be split."""
    if not words:
        return []
    gutter = _find_gutter(words) if depth < MAX_COLUMN_DEPTH else None
    if gutter is None:
        return [j for j in (_join(l) for l in _cluster(words)) if j]

    result: list[str] = []
    run: list[Word] = []   # consecutive lines that do not run across the gutter

    def flush() -> None:
        if not run:
            return
        result.extend(_layout([w for w in run if _centre(w) < gutter.middle], depth + 1))
        result.extend(_layout([w for w in run if _centre(w) >= gutter.middle], depth + 1))
        run.clear()

    for line in _cluster(words):
        if any(_crosses(w, gutter) for w in line):
            flush()                      # a title or footer across both columns stays between them
            result.append(_join(line))
        else:
            run.extend(line)
    flush()
    return [l for l in result if l]


def _find_gutter(words: list[Word]) -> Gutter | None:
    if len(words) < MIN_WORDS_FOR_COLUMNS:
        return None
    min_width = max(8.0, _median_height(words) * MIN_GUTTER_IN_LINE_HEIGHTS)

    # Several strips can qualify (a page gutter, and gaps between a column's own table columns): take the one that
    # looks most like two independent columns, i.e. whose two sides share the fewest baselines.
    best: Gutter | None = None
    best_score = math.inf
    for candidate in _strips(words, min_width):
        score = _column_score(words, candidate)
        if score is not None and score < best_score:
            best, best_score = candidate, score
    return best


def _median_height(words: list[Word]) -> float:
    return sorted(w.height for w in words)[len(words) // 2]


def _strips(words: list[Word], min_width: float) -> list[Gutter]:
    """Vertical strips in the middle 60% of the text that almost no line crosses and that are at least min_width wide."""
    lines = _cluster(words)
    min_x = min(w.left for w in words)
    max_x = max(w.right for w in words)
    span = max_x - min_x
    out: list[Gutter] = []
    if span < min_width * 6:
        return out

    # How many lines have a word over each x position (1-point steps).
    frm = math.floor(min_x + span * 0.2)
    to = math.ceil(max_x - span * 0.2)
    cover = [0] * (to - frm + 1)
    for line in lines:
        seen = [False] * len(cover)
        for w in line:
            for x in range(max(frm, int(w.left)), min(to, math.ceil(w.right)) + 1):
                seen[x - frm] = True
        for i, s in enumerate(seen):
            if s:
                cover[i] += 1

    max_crossing = max(2, math.floor(len(lines) * MAX_CROSSING_LINES))
    i = 0
    while i < len(cover):
        if cover[i] > max_crossing:
            i += 1
            continue
        start = i
        while i < len(cover) and cover[i] <= max_crossing:
            i += 1
        if i - start >= min_width:
            out.append(Gutter(frm + start, frm + i))
    return out


def _sides(words: list[Word], g: Gutter) -> tuple[list[Word], list[Word]]:
    left = [w for w in words if _centre(w) < g.middle and not _crosses(w, g)]
    right = [w for w in words if _centre(w) >= g.middle and not _crosses(w, g)]
    return left, right


def _column_score(words: list[Word], gutter: Gutter) -> float | None:
    """None if the strip cannot be a page gutter. Otherwise how much its two sides look like the halves of the same rows (0 = independent
    columns, 1 = a table's label column and number column)."""
    left, right = _sides(words, gutter)
    sides = (left, right)
    if not all(len(s) >= len(words) * MIN_SIDE_SHARE and sum(1 for w in s if _is_texty(w)) >= len(s) * MIN_TEXTY_SHARE for s in sides):
        return None
    if not all(sum(1 for w in s if _is_number(w)) <= len(s) * MAX_NUMERIC_SHARE for s in sides):
        return None

    left_lines = _cluster(left)
    right_lines = _cluster(right)
    if len(left_lines) < MIN_LINES_PER_SIDE or len(right_lines) < MIN_LINES_PER_SIDE:
        return None
    paired = max(_paired_share(left_lines, right_lines), _paired_share(right_lines, left_lines))
    return paired if paired <= MAX_PAIRED_SHARE else None


def _looks_like_columns_on_aligned_rows(words: list[Word]) -> bool:
    """True when some strip passes every column test except the baseline-pairing one: two columns on an identical line grid look
    exactly like a table's label and value columns, so they are left unsplit (never risk breaking table rows) but reported."""
    min_width = max(8.0, _median_height(words) * MIN_GUTTER_IN_LINE_HEIGHTS)
    for g in _strips(words, min_width):
        left, right = _sides(words, g)
        if not all(len(x) >= len(words) * MIN_SIDE_SHARE and sum(1 for w in x if _is_texty(w)) >= len(x) * MIN_TEXTY_SHARE
                   and sum(1 for w in x if _is_number(w)) <= len(x) * MAX_NUMERIC_SHARE for x in (left, right)):
            continue
        ll, rl = _cluster(left), _cluster(right)
        if (len(ll) >= MIN_LINES_PER_SIDE and len(rl) >= MIN_LINES_PER_SIDE
                and len(left) / len(ll) >= MIN_WORDS_PER_LINE_FOR_WARNING
                and len(right) / len(rl) >= MIN_WORDS_PER_LINE_FOR_WARNING
                and _column_score(words, g) is None):
            return True
    return False


def _paired_share(lines: list[list[Word]], others: list[list[Word]]) -> float:
    """The share of lines in `lines` that have a line at the same height in `others`."""
    paired = sum(1 for l in lines
                 if any(abs(o[0].baseline - l[0].baseline) <= max(1.5, l[0].height * 0.4) for o in others))
    return paired / len(lines)


def _is_texty(w: Word) -> bool:
    """A real word, as opposed to a number, a grade or a code fragment."""
    return sum(1 for c in w.text if c.isalpha()) >= 3


_NUM = re.compile(r"[+-]?[\d,]*\.?[\d,]*[+-]?")


def _is_number(w: Word) -> bool:
    s = w.text.strip().strip(".,%")
    return any(c.isdigit() for c in s) and _NUM.fullmatch(s) is not None


def _crosses(w: Word, g: Gutter) -> bool:
    return w.left < g.right and w.right > g.left


def _centre(w: Word) -> float:
    return (w.left + w.right) / 2


def _cluster(words: list[Word]) -> list[list[Word]]:
    """Groups words into lines by baseline, top of the page first (PDF y grows upwards)."""
    ordered = sorted(words, key=lambda w: (-w.baseline, w.left))
    lines: list[list[Word]] = []
    for word in ordered:
        tolerance = max(1.5, word.height * 0.4)
        if lines and abs(lines[-1][0].baseline - word.baseline) <= tolerance:
            lines[-1].append(word)
        else:
            lines.append([word])
    return lines


def _join(line: list[Word]) -> str:
    s = sorted(line, key=lambda w: w.left)
    parts = [s[0].text]
    for i in range(1, len(s)):
        gap = s[i].left - s[i - 1].right
        height = max(1.0, s[i].height, s[i - 1].height)
        parts.append("   " if gap > height * COLUMN_GAP else " ")
        parts.append(s[i].text)
    return "".join(parts).strip()


# ---------------------------------------------------------------- additions for the Python port (not in the C#)

def extract_docx(data: bytes) -> PdfExtraction:
    """Plain text of a .docx (paragraphs, then table rows joined by three spaces). Never raises."""
    if len(data) == 0:
        return PdfExtraction.failed("the file is empty")
    try:
        import docx

        d = docx.Document(io.BytesIO(data))
        lines = [p.text for p in d.paragraphs if p.text.strip()]
        for t in d.tables:
            for row in t.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    lines.append("   ".join(cells))
        text = "\n".join(lines)
        chars = sum(1 for c in text if not c.isspace())
        return PdfExtraction(True, text, 1, 1, chars, False, None, [])
    except Exception as ex:
        return PdfExtraction.failed(f"could not read the document ({type(ex).__name__}: {ex})")


def render_pdf_pages_png(pdf: bytes, max_pages: int = 5, scale: float = 1.5) -> list[bytes]:
    """Renders the first pages to PNG (pypdfium2) for a vision step on a scan. Returns [] on any failure."""
    try:
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(pdf)
        try:
            out = []
            for i in range(min(len(doc), max_pages)):
                buf = io.BytesIO()
                doc[i].render(scale=scale).to_pil().save(buf, format="PNG")
                out.append(buf.getvalue())
            return out
        finally:
            doc.close()
    except Exception:
        return []


def image_content_blocks(images: list[bytes], media_type: str = "image/png") -> list[dict]:
    """Claude image content blocks (base64) for rendered pages or an uploaded image."""
    return [{"type": "image", "source": {"type": "base64", "media_type": media_type,
                                         "data": base64.b64encode(b).decode("ascii")}} for b in images]
