"""Small reportlab helpers shared by the generators: styles, the seal and signature drawings, the "Page X of Y" canvas."""
from __future__ import annotations

from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas as _canvas
from reportlab.platypus import Flowable, Paragraph, Table, TableStyle

ALIGN = {"left": TA_LEFT, "right": TA_RIGHT, "center": TA_CENTER}


def hexcolor(value: str) -> colors.Color:
    return colors.HexColor(value)


def P(text: str, size: float = 9.5, bold: bool = False, italic: bool = False, color: str = "#1A1A1A", align: str = "left",
      font: str = "Helvetica", underline: bool = False, leading: float | None = None, left_indent: float = 0,
      space_before: float = 0, space_after: float = 0, raw: bool = False) -> Paragraph:
    """A paragraph. The text is escaped unless raw=True (then it may hold <b>, <i>, <u> markup)."""
    body = text if raw else escape(text)
    if bold:
        body = f"<b>{body}</b>"
    if italic:
        body = f"<i>{body}</i>"
    if underline:
        body = f"<u>{body}</u>"
    style = ParagraphStyle("p", fontName=font, fontSize=size, textColor=hexcolor(color), alignment=ALIGN[align],
                           leading=leading or size * 1.25, leftIndent=left_indent, spaceBefore=space_before, spaceAfter=space_after)
    return Paragraph(body, style)


def table(data, col_widths, commands=None, h_align="LEFT", repeat_rows=0) -> Table:
    t = Table(data, colWidths=col_widths, hAlign=h_align, repeatRows=repeat_rows)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)] + list(commands or [])))
    return t


class Seal(Flowable):
    """The round registrar seal (circles, a star and two lines of text)."""

    def __init__(self, top: str, bottom: str, color: str, size: float = 76) -> None:
        super().__init__()
        self.top, self.bottom, self.color, self.size = top, bottom, hexcolor(color), size
        self.width = self.height = size

    def wrap(self, aw, ah):
        return self.size, self.size

    def draw(self) -> None:
        c, k = self.canv, self.size / 100.0
        c.saveState()
        c.setStrokeColor(self.color)
        c.setFillColor(self.color)
        cx = cy = self.size / 2
        for r, w in ((46, 2.5), (40, 0.8), (22, 1.2)):
            c.setLineWidth(w * k)
            c.circle(cx, cy, r * k, stroke=1, fill=0)
        pts = [(50, 32), (54, 44), (67, 44), (56, 52), (60, 64), (50, 56), (40, 64), (44, 52), (33, 44), (46, 44)]
        p = c.beginPath()
        for i, (x, y) in enumerate(pts):
            px, py = x * k, (100 - y) * k
            p.moveTo(px, py) if i == 0 else p.lineTo(px, py)
        p.close()
        c.drawPath(p, stroke=0, fill=1)
        c.setFont("Helvetica-Bold", 7 * k)
        c.drawCentredString(50 * k, (100 - 21) * k - 2, self.top)
        c.setFont("Helvetica-Bold", 6 * k)
        c.drawCentredString(50 * k, (100 - 84) * k - 2, self.bottom)
        c.restoreState()


class Signature(Flowable):
    """A hand-drawn looking signature squiggle."""

    def __init__(self, width: float = 120, height: float = 34) -> None:
        super().__init__()
        self.width, self.height = width, height

    def wrap(self, aw, ah):
        return self.width, self.height

    def draw(self) -> None:
        c = self.canv
        c.saveState()
        c.setStrokeColor(hexcolor("#23324A"))
        c.setLineWidth(1.2)
        c.setLineCap(1)
        k = self.width / 120.0
        h = self.height

        def pt(x, y):
            return x * k, h - y * 0.85
        p = c.beginPath()
        p.moveTo(*pt(4, 30))
        p.curveTo(*pt(12, 4), *pt(24, 4), *pt(21, 24))
        p.curveTo(*pt(19, 38), *pt(34, 8), *pt(44, 20))
        p.curveTo(*pt(52, 28), *pt(60, 36), *pt(70, 16))
        p.curveTo(*pt(78, 6), *pt(92, 26), *pt(114, 16))
        c.drawPath(p, stroke=1, fill=0)
        c.restoreState()


def numbered_canvas(decorate):
    """A canvas class that calls decorate(canvas, page_number, page_count) on every page once the page count is known."""

    class NumberedCanvas(_canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved = []

        def showPage(self):
            self._saved.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved)
            for state in self._saved:
                self.__dict__.update(state)
                decorate(self, self._pageNumber, total)
                super().showPage()
            super().save()

    return NumberedCanvas


def footer_decorator(left_text: str, size: float, color: str, page_width: float, margin: float, extra: str = "", rule_color: str | None = None,
                     y: float = 22):
    """Footer: an optional rule, the note on the left and 'Page X of Y' on the right."""
    def decorate(c, page, total):
        c.saveState()
        if rule_color:
            c.setStrokeColor(hexcolor(rule_color))
            c.setLineWidth(0.5)
            c.line(margin, y + size + 5, page_width - margin, y + size + 5)
        c.setFont("Helvetica", size)
        c.setFillColor(hexcolor(color))
        c.drawString(margin, y, left_text)
        c.drawRightString(page_width - margin, y, f"{extra}Page {page} of {total}")
        c.restoreState()
    return decorate


def fmt_dec(value, decimals: int) -> str:
    from .case_a_data import fmt
    return fmt(value, decimals)
