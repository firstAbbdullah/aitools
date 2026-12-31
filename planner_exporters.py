import io
from xml.sax.saxutils import escape

from curriculum_planner import DAYS
import branding
from exporters import _logo_image, _register_fonts, _wrap, ar

NAVY, SOFT, DAYFILL, BORDER, MUTED, INK = "1F4E79", "EAF1F9", "F4F7FB", "9FB3C8", "5B6B7D", "1D2733"
DEFAULT_TITLE = "الخطة الفصلية لتوزيع المنهج"
# a new PDF takes the colours of the logo it carries; without one it keeps these
PDF_PALETTE = branding.Palette(primary=NAVY, secondary=NAVY, dark="163A5C", soft=SOFT, stripe=DAYFILL)


def _info_pairs(plan: dict) -> list[tuple[str, str]]:
    h, cal = plan["header"], plan["calendar"]
    return [("المادة / الحقيبة", h["subject"]), ("المرحلة / الصف", h["stage"]),
            ("المدرب / المعلم", h["teacher"]), ("الجهة", h.get("organization", "")),
            ("الفصل الدراسي", h["term"]), ("عدد الأسابيع", str(len(cal["weeks"]))),
            ("الفترة", f"{cal['weeks'][0]['start']} - {cal['weeks'][-1]['end']}" if cal["weeks"] else ""), ("", "")]


def to_excel(plan: dict, logo: bytes | None = None) -> bytes:
    """Like the PDF: one table for the term, a row per week on the subject's teaching days, holidays marked."""
    from datetime import date, timedelta

    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    from curriculum_planner import _off_days, fmt_date

    OFF, OFF_INK, ALT = "FCEFD2", "8A5A00", "F7F9FC"
    thin = Side(style="thin", color=BORDER)
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True, readingOrder=2)
    right = Alignment(horizontal="right", vertical="center", wrap_text=True, readingOrder=2)
    fill = lambda c: PatternFill("solid", fgColor=c)
    F = lambda size=11, bold=False, color=INK: Font(name="Arial", size=size, bold=bold, color=color)

    sel = plan.get("days") or list(range(5))
    nd = len(sel)
    last = nd + 1  # column A: the week, then one column per teaching day (the sheet reads right to left)
    wb = Workbook()
    ws = wb.active
    ws.title = "الخطة الفصلية"
    ws.sheet_view.rightToLeft = True
    ws.sheet_view.showGridLines = False
    ps = ws.page_setup
    ps.orientation, ps.paperSize, ps.fitToWidth, ps.fitToHeight = "landscape", ws.PAPERSIZE_A4, 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top = ws.page_margins.bottom = 0.5
    ws.oddFooter.center.text = "صفحة &P من &N"
    ws.column_dimensions["A"].width = 22
    day_width = max(24, min(60, 150 // nd))
    for k in range(nd):
        ws.column_dimensions[get_column_letter(k + 2)].width = day_width

    r = 1
    if logo:
        buf, _, h = _logo_image(logo, 56, 220)
        ws.add_image(XLImage(buf), f"{get_column_letter(last)}1")
        ws.row_dimensions[1].height = h * 0.78 + 6
        r = 2
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=last)
    c = ws.cell(r, 1, plan["header"].get("title") or DEFAULT_TITLE)
    c.font, c.alignment = F(18, True, NAVY), center
    ws.row_dimensions[r].height = 32
    r += 1
    for label, value in _info_pairs(plan):
        if not label or not value:
            continue
        a = ws.cell(r, 1, label)
        a.font, a.fill, a.alignment, a.border = F(11, True, NAVY), fill(SOFT), right, box
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=last)
        v = ws.cell(r, 2, value)
        v.font, v.alignment = F(11), right
        for col in range(2, last + 1):
            ws.cell(r, col).border = box
        ws.row_dimensions[r].height = 20
        r += 1
    r += 1

    head_row = r
    for col, text in [(1, "الأسبوع")] + [(k + 2, DAYS[d]) for k, d in enumerate(sel)]:
        c = ws.cell(r, col, text)
        c.font, c.fill, c.alignment, c.border = F(11, True, "FFFFFF"), fill(NAVY), center, box
    ws.row_dimensions[r].height = 24
    ws.print_title_rows = f"{head_row}:{head_row}"
    ws.freeze_panes = ws.cell(head_row + 1, 2)
    r += 1

    cal = plan["calendar"]
    weeks, grid = cal["weeks"], plan["grid"]
    calendar = cal.get("calendar", "gregorian")
    off_names = _off_days()
    prev = None
    for i, wk in enumerate(weeks):
        start = date.fromisoformat(wk["start_iso"]) if wk.get("start_iso") else None
        if prev and start and (start - prev).days > 7:  # whole holiday weeks skipped: one band
            first, end = prev + timedelta(days=7), start - timedelta(days=3)
            name = off_names.get(first.isoformat()) or "إجازة"
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=last)
            c = ws.cell(r, 1, f"{name}  ({_short(fmt_date(first, calendar))} – {_short(fmt_date(end, calendar))})")
            c.font, c.fill, c.alignment = F(10, True, OFF_INK), fill(OFF), center
            for col in range(1, last + 1):
                ws.cell(r, col).border = box
            ws.row_dimensions[r].height = 20
            r += 1
        prev = start
        c = ws.cell(r, 1, f"{wk['label']}\n{_short(wk['start'])} – {_short(wk['end'])}")
        c.font, c.fill, c.alignment, c.border = F(11, True, NAVY), fill(SOFT), center, box
        offs = wk.get("off") or [""] * 5
        lines = 2
        for k, d in enumerate(sel):
            text = grid[i][d] if i < len(grid) else ""
            if offs[d]:
                c = ws.cell(r, k + 2, offs[d] + (f"\n{text}" if text else ""))
                c.font, c.fill = F(10, False, OFF_INK), fill(OFF)
            else:
                c = ws.cell(r, k + 2, text or None)
                c.font = F(11)
                if i % 2:
                    c.fill = fill(ALT)
            c.alignment, c.border = center, box
            body = c.value or ""
            lines = max(lines, sum(max(1, -(-len(part) // max(10, day_width - 4))) for part in str(body).split("\n")))
        ws.row_dimensions[r].height = max(34, lines * 15 + 8)
        r += 1

    r += 1
    half = max(1, last // 2)
    for col, end, label in ((1, half, "توقيع المدرب / المعلم: ........................"),
                            (half + 1, last, "اعتماد المشرف / مدير المدرسة: ........................")):
        if end > col:
            ws.merge_cells(start_row=r, start_column=col, end_row=r, end_column=end)
        c = ws.cell(r, col, label)
        c.font, c.alignment = F(11, True, NAVY), right
    ws.row_dimensions[r].height = 30
    ws.print_area = f"A1:{get_column_letter(last)}{r}"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _short(formatted: str) -> str:
    """'2026/08/23م' or '1448/03/01هـ' -> '23/8' (day/month in the plan's own calendar)."""
    try:
        y, m, d = formatted.rstrip("مهـ").split("/")
        return f"{int(d)}/{int(m)}"
    except ValueError:
        return formatted


def to_pdf(plan: dict, logo: bytes | None = None) -> bytes:
    """The whole term in one table: a row per week, holidays marked, about 12 weeks on a landscape page."""
    from datetime import date, timedelta

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from curriculum_planner import _off_days, fmt_date

    _register_fonts()
    pal = branding.logo_palette(logo, PDF_PALETTE)
    NAVY, SOFT = pal.primary, pal.soft  # header row, week column and title follow the logo
    OFF, OFF_INK, ALT = "FCEFD2", "8A5A00", "F7F9FC"
    page_w, _ = landscape(A4)
    margin = 10 * mm
    width = page_w - 2 * margin
    wk_w = width * 0.15
    sel = plan.get("days") or list(range(5))  # the subject's teaching days only
    nd = len(sel)
    day_w = (width - wk_w) / nd
    hex_ = lambda c: colors.HexColor("#" + c)
    h, cal = plan["header"], plan["calendar"]
    weeks, grid = cal["weeks"], plan["grid"]
    calendar = cal.get("calendar", "gregorian")
    buf = io.BytesIO()

    def P(text, font="Amiri", size=10.5, w=day_w - 10, color=INK, align=1):
        lines = _wrap(text or "", font, size, w).split("\n") if text else [""]
        st = ParagraphStyle(f"p{font}{size}{color}{align}", fontName=font, fontSize=size, leading=size * 1.35,
                            alignment=align, textColor=hex_(color))
        return Paragraph("<br/>".join(escape(l) for l in lines), st)

    foot = " — ".join(x for x in (h["subject"], h["stage"], h["term"]) if x)

    def footer(canvas, doc):
        canvas.setFont("Amiri", 8.5)
        canvas.setFillColor(hex_(MUTED))
        canvas.drawCentredString(page_w / 2, 5 * mm, ar(f"صفحة {doc.page}"))
        if foot:
            canvas.drawRightString(page_w - margin, 5 * mm, ar(foot))

    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=margin, rightMargin=margin,
                            topMargin=9 * mm, bottomMargin=11 * mm, title=h.get("title") or DEFAULT_TITLE)
    # the head: the title on the right, the plan's details in two short rows beside it, the logo at the far left
    logo_w = 0
    logo_img = None
    if logo:
        lb, lw, lh = _logo_image(logo, 200, 600)
        sc = min(16 * mm / lh, 40 * mm / lw)
        logo_img, logo_w = Image(lb, width=lw * sc, height=lh * sc), lw * sc + 6 * mm
    title_w = width * 0.36
    info_w = width - title_w - logo_w
    pairs = [("المادة", h["subject"]), ("الصف", h["stage"]), ("المعلم", h["teacher"]), ("الجهة", h.get("organization", "")),
             ("الفصل", h["term"]), ("الأسابيع", f"{len(weeks)} أسبوعًا" if weeks else ""),
             ("من", weeks[0]["start"] if weeks else ""), ("إلى", weeks[-1]["end"] if weeks else "")]
    pairs = [p for p in pairs if p[1]]
    per = 4
    cw = info_w / per
    info_rows = []
    for k in range(0, len(pairs), per):
        chunk = pairs[k:k + per]
        row = [[P(v, "Amiri-Bold", 9.5, cw - 8, INK, 2), P(l, "Amiri", 7.5, cw - 8, MUTED, 2)] for l, v in chunk]
        info_rows.append([""] * (per - len(row)) + list(reversed(row)))
    info = Table(info_rows or [[""]], colWidths=[cw] * per)
    info.setStyle(TableStyle([("LINEBEFORE", (1, 0), (-1, -1), 0.5, hex_(BORDER)), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    title = P(h.get("title") or DEFAULT_TITLE, "Amiri-Bold", 18, title_w - 10, NAVY, 2)
    head_cells, head_w = [info, title], [info_w, title_w]
    if logo_img:
        head_cells, head_w = [logo_img] + head_cells, [logo_w] + head_w
    head = Table([head_cells], colWidths=head_w)
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 0), (-1, 0), 1.6, hex_(NAVY)),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("ALIGN", (0, 0), (0, 0), "LEFT")]))
    story = [head, Spacer(1, 3 * mm)]

    rows = [[P(DAYS[d], "Amiri-Bold", 10.5, day_w - 10, "FFFFFF") for d in reversed(sel)]
            + [P("الأسبوع", "Amiri-Bold", 10.5, wk_w - 10, "FFFFFF")]]
    style = [("BACKGROUND", (0, 0), (-1, 0), hex_(NAVY)), ("GRID", (0, 0), (-1, -1), 0.5, hex_(BORDER)),
             ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
    off_style = []
    off_names = _off_days()
    prev = None
    for i, wk in enumerate(weeks):
        start = date.fromisoformat(wk["start_iso"]) if wk.get("start_iso") else None
        if prev and start and (start - prev).days > 7:  # whole holiday weeks were skipped: one band says so
            first, last = prev + timedelta(days=7), start - timedelta(days=3)
            name = off_names.get(first.isoformat()) or "إجازة"
            r = len(rows)
            rows.append([P(f"{name}  ({_short(fmt_date(first, calendar))} – {_short(fmt_date(last, calendar))})",
                           "Amiri-Bold", 9.5, width - 10, OFF_INK)] + [""] * nd)
            style.append(("SPAN", (0, r), (-1, r)))
            off_style.append(("BACKGROUND", (0, r), (-1, r), hex_(OFF)))
        prev = start
        r = len(rows)
        if i % 2:
            style.append(("BACKGROUND", (0, r), (nd - 1, r), hex_(ALT)))
        style.append(("BACKGROUND", (nd, r), (nd, r), hex_(SOFT)))
        offs = wk.get("off") or [""] * 5
        cells = []
        for d in reversed(sel):
            text = grid[i][d] if i < len(grid) else ""
            if offs[d]:
                off_style.append(("BACKGROUND", (len(cells), r), (len(cells), r), hex_(OFF)))
                cells.append([P(offs[d], "Amiri", 9, day_w - 10, OFF_INK)] + ([P(text)] if text else []))
            else:
                cells.append(P(text))
        cells.append([P(wk["label"], "Amiri-Bold", 11, wk_w - 10, NAVY),
                      P(f"{_short(wk['start'])} – {_short(wk['end'])}", "Amiri", 9, wk_w - 10, MUTED)])
        rows.append(cells)
    table = Table(rows, colWidths=[day_w] * nd + [wk_w], repeatRows=1)
    table.setStyle(TableStyle(style + off_style))  # holidays drawn last, over the stripes
    story += [table, Spacer(1, 7 * mm)]
    sig_st = ParagraphStyle("s", fontName="Amiri-Bold", fontSize=11, leading=16, alignment=2, textColor=hex_(pal.secondary))
    sig = Table([[Paragraph(ar("اعتماد المشرف / مدير المدرسة: ........................"), sig_st),
                  Paragraph(ar("توقيع المدرب / المعلم: ........................"), sig_st)]], colWidths=[width / 2] * 2)
    story.append(KeepTogether([sig]))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
