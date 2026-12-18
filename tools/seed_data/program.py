"""Port of tools/SeedData/Program.cs: generates the synthetic transcripts, answer keys, non-transcript files and student syllabi.

    python -m tools.seed_data [--out DIR]

DIR defaults to data/synthetic_regenerated (existing files in data/synthetic are never overwritten unless you point --out there). The transcripts go to
DIR/transcripts, the student syllabi to DIR/student_syllabi (a sibling folder, like the C# tool).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from decimal import Decimal
from pathlib import Path

from . import (case_a_data, halvorsen_transcript, harbor_transcript, lakeshore_transcript, multi_column_transcript, other_documents, other_formats,
               student_syllabi)

DEFAULT_OUT = Path("data") / "synthetic_regenerated"


def find_root() -> Path:
    here = Path(__file__).resolve()
    for p in [here, *here.parents]:
        if (p / "pyproject.toml").exists():
            return p
    return Path.cwd()


def _num(value: Decimal):
    """System.Text.Json writes 4m as 4 and 2.5m as 2.5."""
    return int(value) if value == value.to_integral_value() else float(value)


def _write_json(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def _case_a_key(inst: str, calendar: str, terms) -> dict:
    return {"institution": inst, "calendar": calendar,
            "terms": [{"term": t.name, "courses": [{"code": c.code, "title": c.title, "credits": _num(c.credits), "grade": c.grade} for c in t.courses]} for t in terms]}


def make_scan(source_pdf: Path, target_pdf: Path) -> bool:
    """A PDF that is only a picture of the first page (no text layer), like a photographed transcript. False if no renderer is installed."""
    try:
        import io

        import pypdfium2 as pdfium
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen.canvas import Canvas
    except ImportError:
        return False
    page = pdfium.PdfDocument(str(source_pdf))[0]
    image = page.render(scale=1.6).to_pil().convert("L")
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=70)
    buf.seek(0)
    width, height = page.get_size()
    c = Canvas(str(target_pdf), pagesize=(width, height))
    c.drawImage(ImageReader(buf), 0, 0, width=width, height=height)
    c.showPage()
    c.save()
    return True


def generate_all(out: str | os.PathLike) -> Path:
    """Writes everything under out (transcripts/ and student_syllabi/). Returns the transcripts folder."""
    out_dir = Path(out) / "transcripts"
    out_dir.mkdir(parents=True, exist_ok=True)

    lakeshore_transcript.generate(str(out_dir / "Lakeshore_CC_Transcript_Jordan_Lee.pdf"))
    harbor_transcript.generate(str(out_dir / "Harbor_College_Transcript_Jordan_Lee.pdf"))

    # Answer key for the parser test (task 3.2): what a correct parse of Case A looks like.
    _write_json(out_dir / "Case_A_expected.json", [_case_a_key("Lakeshore Community College", "semester", case_a_data.LAKESHORE),
                                                  _case_a_key("Harbor College", "quarter", case_a_data.HARBOR)])

    # A fictional engineering school for a Computer Science applicant (Satyendra Kumar).
    halvorsen_transcript.generate(str(out_dir / "Halvorsen_Institute_Transcript_Satyendra_Kumar.pdf"))

    # Student-side syllabi for the Case A courses BU has no decision for (task 1.6), named after the course code as the request asks.
    student_syllabi.generate_all(str(out_dir.parent / "student_syllabi"))

    # Case C: a fictional two-column graduate transcript (monospaced registrar layout) for extraction and parser tests.
    multi_column_transcript.generate(str(out_dir / "Northfield_State_Transcript_Riley_Parker.pdf"))
    mc = multi_column_transcript
    _write_json(out_dir / "Case_C_expected.json", {
        "institution": "Northfield State University", "calendar": "unknown", "student_name": mc.STUDENT.full_name,
        "courses": [{"code": c.code, "title": c.title, "credits": _num(c.attempted), "credits_earned": _num(c.earned), "grade": c.grade, "term": t.name}
                    for t in mc.TERMS for c in t.courses]})

    # Cases D, E, F: layouts that differ on purpose (UK academic years, German ECTS, flat multi-page list).
    other_formats.generate_uk(str(out_dir / other_formats.UK.file_name))
    other_formats.generate_ects(str(out_dir / other_formats.ECTS.file_name))
    other_formats.generate_flat(str(out_dir / other_formats.FLAT.file_name))
    for t in (other_formats.UK, other_formats.ECTS, other_formats.FLAT):
        _write_json(out_dir / t.answer_key, {"institution": t.institution, "student_name": t.student_name,
                                             "courses": [{"code": c.code, "title": c.title, "credits": c.credits, "grade": c.grade, "term": c.term, "result": c.result}
                                                         for c in t.courses]})

    # Files that are not transcripts, for the content check (task 3.8): a syllabus, an unrelated page, a blank page.
    other_documents.generate(str(out_dir))

    # A scan (a picture of a page, no text layer) of the Lakeshore transcript, for the content check.
    make_scan(out_dir / "Lakeshore_CC_Transcript_Jordan_Lee.pdf", out_dir / "Lakeshore_CC_Transcript_Jordan_Lee_SCAN.pdf")
    return out_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.seed_data", description="Generates the synthetic transcripts and student syllabi (PDF).")
    parser.add_argument("--out", default=None, help="output folder (default: data/synthetic_regenerated under the repository root)")
    args = parser.parse_args(argv)
    out = Path(args.out) if args.out else find_root() / DEFAULT_OUT
    out_dir = generate_all(out)
    print(f"Wrote 6 transcripts + answer keys + 3 non-transcript files + a scan to {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
