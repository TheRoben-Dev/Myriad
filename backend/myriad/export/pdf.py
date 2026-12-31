"""A plan as a PDF on A4, light so that it can be printed."""

import io
from functools import cache
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    ListFlowable,
    ListItem,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from . import Document, Heading, Items, one_line
from . import Paragraph as Text

FONTS = Path(__file__).parent / "fonts"
INK, QUIET, LINE, ACCENT = (HexColor(c) for c in ("#17193a", "#4f5480", "#c9cdec", "#4b35c4"))
MARGIN = 20 * mm
PADDING = 6  # what the page itself keeps free at each side


@cache
def _signs() -> frozenset[int]:
    """Loads the fonts, and says which signs they can draw."""
    fonts = [TTFont("Inter", FONTS / "Inter-Regular.ttf")]
    fonts.append(TTFont("Inter-Bold", FONTS / "Inter-SemiBold.ttf"))
    for font in fonts:
        pdfmetrics.registerFont(font)
    return frozenset(fonts[0].face.charToGlyph)


def _drawn(text: str) -> str:
    """Without signs that would become empty boxes, such as emoji."""
    signs = _signs()
    text = text.replace("\u202f", "\u00a0")  # the only hard space that lines are not broken at
    return "".join(c for c in text if ord(c) in signs or c in " \n")


def _words(text: str) -> str:
    return escape(_drawn(one_line(text)))


def _style(size: float, **more) -> ParagraphStyle:
    look = {"fontName": "Inter", "textColor": INK, "leading": size * 1.5, "spaceAfter": 5} | more
    return ParagraphStyle(f"s{size}", fontSize=size, splitLongWords=True, **look)


TITLE = _style(22, fontName="Inter-Bold", leading=28, spaceAfter=4)
BODY = _style(10)
SMALL = _style(9, textColor=QUIET)
CELL = _style(9, spaceAfter=0)
HEADINGS = {
    2: _style(15, fontName="Inter-Bold", spaceBefore=16, spaceAfter=5, keepWithNext=1),
    3: _style(11, fontName="Inter-Bold", spaceBefore=9, spaceAfter=2, keepWithNext=1),
}


def _rows(rows: list[tuple[str, str]], width: float) -> Table:
    cells = [
        [
            Paragraph(_words(name), _style(9, textColor=QUIET, spaceAfter=0)),
            Paragraph("<br/>".join(_words(line) for line in value.splitlines()), CELL),
        ]
        for name, value in rows
    ]
    return Table(
        cells,
        colWidths=[width * 0.28, width * 0.72],
        style=TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEABOVE", (0, 0), (-1, -1), 0.5, LINE),
                ("LEFTPADDING", (0, 0), (0, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        ),
        # A row can be longer than a page.
        splitInRow=1,
        spaceBefore=4,
        spaceAfter=8,
    )


def pdf(document: Document) -> bytes:
    _signs()
    file = io.BytesIO()
    page = SimpleDocTemplate(
        file,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=MARGIN,
        title=document.title,
        author="",
        creator="Myriad",
    )
    parts = [
        Paragraph(_words(document.title), TITLE),
        HRFlowable(width="100%", thickness=1.5, color=ACCENT, spaceAfter=10),
    ]
    for block in document.blocks:
        if isinstance(block, Heading):
            parts.append(Paragraph(_words(block.text), HEADINGS[block.level]))
        elif isinstance(block, Text):
            parts.append(Paragraph(_words(block.text), SMALL if block.quiet else BODY))
        elif isinstance(block, Items):
            points = [ListItem(Paragraph(_words(text), BODY)) for text in block.items]
            parts.append(
                ListFlowable(
                    points, bulletType="bullet", bulletColor=ACCENT, start="•", leftIndent=12
                )
            )
        elif block.rows:
            parts.append(_rows(block.rows, page.width - 2 * PADDING))
    parts += [Spacer(1, 12), HRFlowable(width="100%", thickness=0.5, color=LINE, spaceAfter=6)]
    parts.append(Paragraph(_words(document.footer), SMALL))

    name = _drawn(one_line(document.title))
    name = name if len(name) <= 80 else name[:79] + "…"

    def bottom(canvas, _):
        canvas.setFont("Inter", 8)
        canvas.setFillColor(QUIET)
        canvas.drawString(MARGIN + PADDING, 11 * mm, name)
        canvas.drawRightString(A4[0] - MARGIN - PADDING, 11 * mm, str(canvas.getPageNumber()))

    page.build(parts, onFirstPage=bottom, onLaterPages=bottom)
    return file.getvalue()
