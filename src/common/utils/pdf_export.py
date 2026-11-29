"""PDF output with reportlab: payment receipts and tabular reports.

reportlab's built-in fonts only cover Latin-1, so text is passed through
``pdf_text`` which swaps symbols such as → and — for plain equivalents.
"""

from dataclasses import dataclass
from typing import Optional, Sequence

MISSING_REPORTLAB = (
    "PDF export needs the 'reportlab' package.\n"
    "Install it with: python -m pip install -r requirements.txt"
)

_REPLACEMENTS = {"→": "to", "—": "-", "–": "-", "•": "*", "⚑": "(override)", "✓": "", "⚠": "!", "⛔": "!"}


def pdf_text(value: object) -> str:
    text = "" if value is None else str(value)
    for old, new in _REPLACEMENTS.items():
        text = text.replace(old, new)
    return text.encode("latin-1", "replace").decode("latin-1")


def reportlab_available() -> bool:
    try:
        import reportlab  # noqa: F401
    except ImportError:
        return False
    return True


@dataclass(frozen=True)
class ReceiptLine:
    label: str
    value: str
    bold: bool = False


@dataclass(frozen=True)
class ReceiptDocument:
    gym_name: str
    gym_contact: str
    receipt_no: str
    date: str
    member_lines: Sequence[ReceiptLine]
    detail_lines: Sequence[ReceiptLine]
    amount_label: str
    amount_value: str
    footer: str
    watermark: Optional[str] = None  # e.g. "VOID"


def build_receipt_pdf(doc: ReceiptDocument, path: str) -> None:
    """Write an A5 receipt to ``path``. Raises ImportError if reportlab is missing."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    width, height = A5
    c = canvas.Canvas(path, pagesize=A5)
    c.setTitle(pdf_text(f"Receipt {doc.receipt_no}"))
    margin = 14 * mm
    y = height - margin

    # Header band
    c.setFillColor(colors.HexColor("#18181B"))
    c.rect(0, height - 34 * mm, width, 34 * mm, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 17)
    c.drawString(margin, y - 6 * mm, pdf_text(doc.gym_name))
    c.setFont("Helvetica", 9)
    if doc.gym_contact:
        c.drawString(margin, y - 12 * mm, pdf_text(doc.gym_contact))
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(width - margin, y - 6 * mm, "PAYMENT RECEIPT")
    c.setFont("Helvetica", 9)
    c.drawRightString(width - margin, y - 12 * mm, pdf_text(doc.receipt_no))
    c.drawRightString(width - margin, y - 17 * mm, pdf_text(doc.date))
    y = height - 34 * mm - 10 * mm

    def section(title: str, lines: Sequence[ReceiptLine]) -> None:
        nonlocal y
        c.setFillColor(colors.HexColor("#71717A"))
        c.setFont("Helvetica-Bold", 8)
        c.drawString(margin, y, title.upper())
        y -= 6 * mm
        for line in lines:
            c.setFillColor(colors.HexColor("#52525B"))
            c.setFont("Helvetica", 9.5)
            c.drawString(margin, y, pdf_text(line.label))
            c.setFillColor(colors.black)
            c.setFont("Helvetica-Bold" if line.bold else "Helvetica", 9.5)
            c.drawRightString(width - margin, y, pdf_text(line.value)[:70])
            y -= 6 * mm
        y -= 3 * mm

    section("Received from", doc.member_lines)
    section("Payment details", doc.detail_lines)

    # Amount box
    c.setFillColor(colors.HexColor("#F4F4F5"))
    c.roundRect(margin, y - 14 * mm, width - 2 * margin, 16 * mm, 3 * mm, stroke=0, fill=1)
    c.setFillColor(colors.black)
    c.setFont("Helvetica", 10)
    c.drawString(margin + 5 * mm, y - 7.5 * mm, pdf_text(doc.amount_label))
    c.setFont("Helvetica-Bold", 16)
    c.drawRightString(width - margin - 5 * mm, y - 8 * mm, pdf_text(doc.amount_value))
    y -= 26 * mm

    c.setFillColor(colors.HexColor("#71717A"))
    c.setFont("Helvetica-Oblique", 9)
    c.drawCentredString(width / 2, margin, pdf_text(doc.footer))

    if doc.watermark:
        c.saveState()
        c.setFillColor(colors.Color(0.86, 0.15, 0.15, alpha=0.25))
        c.setFont("Helvetica-Bold", 72)
        c.translate(width / 2, height / 2)
        c.rotate(35)
        c.drawCentredString(0, 0, pdf_text(doc.watermark))
        c.restoreState()

    c.showPage()
    c.save()


def build_table_pdf(
    path: str,
    title: str,
    subtitle: str,
    columns: Sequence[str],
    rows: Sequence[Sequence[object]],
    footer_note: str = "",
) -> None:
    """Write a landscape A4 table report. Raises ImportError if reportlab is missing."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    story = [
        Paragraph(pdf_text(title), styles["Title"]),
        Paragraph(pdf_text(subtitle), styles["Normal"]),
        Spacer(1, 6 * mm),
    ]
    data = [[pdf_text(c) for c in columns]] + [[pdf_text(v) for v in row] for row in rows]
    if len(data) == 1:
        data.append(["No data for this period"] + [""] * (len(columns) - 1))
    table = Table(data, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#27272A")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F4F5")]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#D4D4D8")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(table)
    if footer_note:
        story += [Spacer(1, 5 * mm), Paragraph(pdf_text(footer_note), styles["Normal"])]
    SimpleDocTemplate(path, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                      topMargin=12 * mm, bottomMargin=12 * mm, title=pdf_text(title)).build(story)
