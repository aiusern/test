"""Printable A4 invoice (PDF) built with reportlab."""
from __future__ import annotations

import os
from xml.sax.saxutils import escape

from .formatting import fmt_money, fmt_qty
from .storage import STATUS_PAID, STATUS_UNPAID, STATUS_VOID, Invoice

try:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    HAVE_REPORTLAB = True
except ImportError:  # pragma: no cover - handled by the UI
    HAVE_REPORTLAB = False

DARK = "#1F2937"
ACCENT = "#F59E0B"
MUTED = "#6B7280"

_FONT_CANDIDATES = [
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf"),
    ("/Library/Fonts/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf"),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
]
_fonts = None


def _register_fonts():
    """Use a TrueType font when available so any currency symbol prints correctly."""
    global _fonts
    if _fonts:
        return _fonts
    _fonts = ("Helvetica", "Helvetica-Bold")
    for regular, bold in _FONT_CANDIDATES:
        if os.path.exists(regular) and os.path.exists(bold):
            try:
                pdfmetrics.registerFont(TTFont("InvSans", regular))
                pdfmetrics.registerFont(TTFont("InvSans-Bold", bold))
                _fonts = ("InvSans", "InvSans-Bold")
                break
            except Exception:
                continue
    return _fonts


def generate_invoice_pdf(invoice: Invoice, settings: dict, path: str) -> str:
    if not HAVE_REPORTLAB:
        raise RuntimeError("PDF invoices need the 'reportlab' package (pip install reportlab).")
    regular, bold = _register_fonts()
    cur = settings.get("currency", "$")
    money = lambda v: fmt_money(v, cur)  # noqa: E731

    def style(name, **kw):
        base = dict(fontName=regular, fontSize=9.5, leading=13, textColor=colors.HexColor(DARK))
        base.update(kw)
        return ParagraphStyle(name, **base)

    s_company = style("company", fontName=bold, fontSize=18, leading=22)
    s_small = style("small", fontSize=9, leading=12, textColor=colors.HexColor(MUTED))
    s_title = style("title", fontName=bold, fontSize=22, leading=26, alignment=TA_RIGHT,
                    textColor=colors.HexColor(ACCENT))
    s_right = style("right", alignment=TA_RIGHT)
    s_label = style("label", fontName=bold, fontSize=8, leading=11, textColor=colors.HexColor(MUTED))
    s_body = style("body")
    s_bold = style("bold", fontName=bold)
    s_cell = style("cell", fontSize=9.5, leading=12)
    s_head = style("head", fontName=bold, fontSize=9, leading=12, textColor=colors.white)
    s_head_r = style("headr", fontName=bold, fontSize=9, leading=12, textColor=colors.white, alignment=TA_RIGHT)
    s_num = style("num", alignment=TA_RIGHT)

    e = lambda t: escape(str(t or ""))  # noqa: E731

    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=20 * mm,
                            title=f"Invoice {invoice.number}", author=settings.get("company_name", ""))
    W = doc.width
    story = []

    # ---- header: company (left) / invoice meta (right)
    company = [Paragraph(e(settings.get("company_name")), s_company)]
    for key in ("company_address", "company_phone", "company_email"):
        if settings.get(key):
            company.append(Paragraph(e(settings[key]).replace("\n", "<br/>"), s_small))
    if settings.get("tax_id"):
        company.append(Paragraph(f"Tax / VAT No: {e(settings['tax_id'])}", s_small))

    status_color = {STATUS_PAID: "#16A34A", STATUS_UNPAID: "#D97706", STATUS_VOID: "#DC2626"}.get(
        invoice.status, DARK)
    meta = [Paragraph("INVOICE", s_title), Spacer(1, 4),
            Paragraph(f"<b>No:</b> {e(invoice.number)}", s_right),
            Paragraph(f"<b>Date:</b> {invoice.date:%d %b %Y, %H:%M}", s_right),
            Paragraph(f"<b>Payment:</b> {e(invoice.payment)}", s_right),
            Paragraph(f"<font color='{status_color}'><b>{e(invoice.status)}</b></font>", s_right)]
    header = Table([[company, meta]], colWidths=[W * 0.6, W * 0.4])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story += [header, Spacer(1, 6)]
    rule = Table([[""]], colWidths=[W], rowHeights=[3])
    rule.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(ACCENT))]))
    story += [rule, Spacer(1, 10)]

    # ---- bill to
    bill = [Paragraph("BILL TO", s_label), Paragraph(e(invoice.customer) or "Walk-in customer", s_bold)]
    if invoice.phone:
        bill.append(Paragraph(e(invoice.phone), s_body))
    site = [Paragraph("SITE / PROJECT", s_label), Paragraph(e(invoice.site) or "-", s_body)]
    to = Table([[bill, site]], colWidths=[W * 0.5, W * 0.5])
    to.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [to, Spacer(1, 12)]

    # ---- items
    rows = [[Paragraph("#", s_head), Paragraph("Item", s_head), Paragraph("Qty", s_head_r),
             Paragraph("Unit", s_head), Paragraph("Unit Price", s_head_r), Paragraph("Amount", s_head_r)]]
    for n, line in enumerate(invoice.lines, 1):
        item = e(line.name) + (f"<br/><font size='8' color='{MUTED}'>{e(line.sku)}</font>" if line.sku else "")
        rows.append([Paragraph(str(n), s_cell), Paragraph(item, s_cell), Paragraph(fmt_qty(line.qty), s_num),
                     Paragraph(e(line.unit), s_cell), Paragraph(money(line.unit_price), s_num),
                     Paragraph(money(line.total), s_num)])
    items = Table(rows, colWidths=[W * 0.06, W * 0.42, W * 0.1, W * 0.1, W * 0.16, W * 0.16], repeatRows=1)
    ts = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(DARK)),
          ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
          ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
          ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor("#E5E7EB"))]
    for r in range(2, len(rows), 2):
        ts.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor("#F9FAFB")))
    items.setStyle(TableStyle(ts))
    story += [items, Spacer(1, 10)]

    # ---- totals
    trows = [["Subtotal", money(invoice.subtotal)]]
    if invoice.discount:
        trows.append(["Discount", "-" + money(invoice.discount)])
    if invoice.tax_rate or invoice.tax:
        trows.append([f"Tax ({fmt_qty(invoice.tax_rate)}%)", money(invoice.tax)])
    trows.append(["TOTAL", money(invoice.total)])
    totals = Table([[Paragraph(a, s_right if i < len(trows) - 1 else style("tl", fontName=bold, fontSize=12, alignment=TA_RIGHT)),
                     Paragraph(b, s_num if i < len(trows) - 1 else style("tv", fontName=bold, fontSize=12, alignment=TA_RIGHT))]
                    for i, (a, b) in enumerate(trows)],
                   colWidths=[W * 0.2, W * 0.2], hAlign="RIGHT")
    totals.setStyle(TableStyle([("LINEABOVE", (0, -1), (-1, -1), 1.2, colors.HexColor(DARK)),
                                ("TOPPADDING", (0, -1), (-1, -1), 6),
                                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#FEF3C7"))]))
    story += [totals, Spacer(1, 16)]

    if invoice.notes:
        story += [Paragraph("NOTES", s_label), Paragraph(e(invoice.notes).replace("\n", "<br/>"), s_body),
                  Spacer(1, 10)]
    if invoice.status == STATUS_VOID and invoice.void_reason:
        story += [Paragraph("VOID REASON", s_label), Paragraph(e(invoice.void_reason), s_body), Spacer(1, 10)]
    if settings.get("invoice_footer"):
        story += [Spacer(1, 8), Paragraph(e(settings["invoice_footer"]),
                                          style("footer", alignment=1, textColor=colors.HexColor(MUTED)))]

    def decorate(canvas, doc_):
        canvas.saveState()
        canvas.setFont(regular, 8)
        canvas.setFillColor(colors.HexColor(MUTED))
        canvas.drawString(18 * mm, 10 * mm, f"{settings.get('company_name', '')} · Invoice {invoice.number}")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc_.page}")
        if invoice.status == STATUS_VOID:
            canvas.setFont(bold, 110)
            canvas.setFillColor(colors.Color(0.86, 0.15, 0.15, alpha=0.15))
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, -30, "VOID")
        canvas.restoreState()

    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return path
