"""Port of TestPdf.cs: builds a tiny valid PDF (Helvetica text at exact positions) so layout rules can be tested without any real document."""
from __future__ import annotations

import io
from pathlib import Path

from reportlab.pdfgen import canvas

TRANSCRIPTS = Path(__file__).resolve().parents[2] / "data" / "synthetic" / "transcripts"


def build(pages, width: float = 612, height: float = 792) -> bytes:
    """pages: list of pages, each a list of (x, y, size, text)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(width, height), pageCompression=0)
    for page in pages:
        for x, y, size, text in page:
            c.setFont("Helvetica", size)
            c.drawString(x, y, text)
        c.showPage()
    c.save()
    return buf.getvalue()
