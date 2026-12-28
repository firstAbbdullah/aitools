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
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.pagebreak import Break

    thin = Side(style="thin", color=BORDER)
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True, readingOrder=2)
    right = Alignment(horizontal="right", vertical="center", wrap_text=True, readingOrder=2)
    fill = lambda c: PatternFill("solid", fgColor=c)
    F = lambda size=11, bold=False, color=INK: Font(name="Arial", size=size, bold=bold, color=color)

    wb = Workbook()
    ws = wb.active
    ws.title = "الخطة الفصلية"
    ws.sheet_view.rightToLeft = True
    ws.views.sheetView[0].rightToLeft = True
    ws.sheet_view.showGridLines = False
    ps = ws.page_setup
    ps.orientation, ps.paperSize, ps.fitToWidth, ps.fitToHeight = "landscape", ws.PAPERSIZE_A4, 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top = ws.page_margins.bottom = 0.5
    ws.oddFooter.center.text = "صفحة &P من &N"
    for col in "ABCDE":
        ws.column_dimensions[col].width = 31

    r = 1
    if logo:
        buf, _, h = _logo_image(logo, 56, 220)
        ws.add_image(XLImage(buf), "A1")
        ws.row_dimensions[1].height = h * 0.78 + 6
        r = 2
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
    c = ws.cell(r, 1, plan["header"].get("title") or DEFAULT_TITLE)
    c.font, c.alignment = F(18, True, NAVY), center
    ws.row_dimensions[r].height = 32
    r += 1
    pairs = _info_pairs(plan)
    for k in range(0, len(pairs), 2):
        (l1, v1), (l2, v2) = pairs[k], pairs[k + 1]
        for col, val, is_label in ((1, l1, True), (2, v1, False), (3, l2, True), (4, v2, False)):
            cell = ws.cell(r, col, val)
            cell.font = F(11, is_label, NAVY if is_label else INK)
            cell.alignment, cell.border = right, box
            if is_label:
                cell.fill = fill(SOFT)
        ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=5)
        ws.cell(r, 5).border = box
        ws.row_dimensions[r].height = 22
        r += 1
    r += 1

    weeks, grid = plan["calendar"]["weeks"], plan["grid"]
    for i, wk in enumerate(weeks):
        if i >= 3 and (i - 3) % 4 == 0:
            ws.row_breaks.append(Break(id=r - 1))
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
        c = ws.cell(r, 1, f"{wk['label']}     |     من الأحد {wk['start']}     إلى الخميس {wk['end']}")
        c.font, c.fill, c.alignment = F(12, True, "FFFFFF"), fill(NAVY), center
        for col in range(1, 6):
            ws.cell(r, col).border = box
        ws.row_dimensions[r].height = 22
        for d in range(5):
            c = ws.cell(r + 1, d + 1, f"{DAYS[d]}\n{wk['days'][d]}")
            c.font, c.fill, c.alignment, c.border = F(10, True, NAVY), fill(SOFT), center, box
        ws.row_dimensions[r + 1].height = 30
        lines = 1
        for d in range(5):
            txt = grid[i][d] if i < len(grid) else ""
            c = ws.cell(r + 2, d + 1, txt or None)
            c.font, c.fill, c.alignment, c.border = F(11), fill(DAYFILL if not txt else "FFFFFF"), center, box
            lines = max(lines, sum(max(1, -(-len(part) // 34)) for part in txt.split("\n")) if txt else 1)
        ws.row_dimensions[r + 2].height = max(46, lines * 15 + 12)
        r += 4

    r += 1
    for col, label in ((1, "توقيع المدرب / المعلم: ........................"), (4, "اعتماد المشرف / مدير المدرسة: ........................")):
        ws.merge_cells(start_row=r, start_column=col, end_row=r, end_column=col + 1)
        c = ws.cell(r, col, label)
        c.font, c.alignment = F(11, True, NAVY), right
    ws.row_dimensions[r].height = 30
    ws.print_area = f"A1:E{r}"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_pdf(plan: dict, logo: bytes | None = None) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    _register_fonts()
    pal = branding.logo_palette(logo, PDF_PALETTE)
    NAVY, SOFT = pal.primary, pal.soft  # week bars, title and day row follow the logo
    page_w, _ = landscape(A4)
    margin = 12 * mm
    width = page_w - 2 * margin
    col_w = width / 5
    hex_ = lambda c: colors.HexColor("#" + c)
    buf = io.BytesIO()

    def footer(canvas, doc):
        canvas.setFont("Amiri", 9)
        canvas.setFillColor(hex_(MUTED))
        canvas.drawCentredString(page_w / 2, 6 * mm, ar(f"صفحة {doc.page}"))

    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=margin, rightMargin=margin,
                            topMargin=10 * mm, bottomMargin=12 * mm, title=plan["header"].get("title") or DEFAULT_TITLE)
    title_st = ParagraphStyle("t", fontName="Amiri-Bold", fontSize=19, leading=28, alignment=1, textColor=hex_(NAVY))
    sig_st = ParagraphStyle("s", fontName="Amiri-Bold", fontSize=11.5, leading=18, alignment=2, textColor=hex_(pal.secondary))

    def cell(text, font="Amiri", size=10.5, w=col_w - 16):
        lines = _wrap(text or "", font, size, w).split("\n") if text else [""]
        st = ParagraphStyle(f"c{font}{size}", fontName=font, fontSize=size, leading=size * 1.45, alignment=1)
        return Paragraph("<br/>".join(escape(l) for l in lines), st)

    story = []
    if logo:
        lb, w, h = _logo_image(logo, 200, 600)
        sc = min(17 * mm / h, 55 * mm / w)
        story.append(Image(lb, width=w * sc, height=h * sc))
        story.append(Spacer(1, 2 * mm))
    story.append(Paragraph(escape(ar(plan["header"].get("title") or DEFAULT_TITLE)), title_st))
    story.append(Spacer(1, 3 * mm))

    pairs = _info_pairs(plan)
    rows = []
    for k in range(0, len(pairs), 2):
        (l1, v1), (l2, v2) = pairs[k], pairs[k + 1]
        rows.append([cell(v2, w=width * 0.3 - 16), cell(l2, "Amiri-Bold", w=width * 0.2 - 16),
                     cell(v1, w=width * 0.3 - 16), cell(l1, "Amiri-Bold", w=width * 0.2 - 16)])
    info = Table(rows, colWidths=[width * 0.3, width * 0.2, width * 0.3, width * 0.2])
    info.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, hex_(BORDER)), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                              ("BACKGROUND", (1, 0), (1, -1), hex_(SOFT)), ("BACKGROUND", (3, 0), (3, -1), hex_(SOFT))]))
    story += [info, Spacer(1, 5 * mm)]

    weeks, grid = plan["calendar"]["weeks"], plan["grid"]
    for i, wk in enumerate(weeks):
        head = [cell(f"{wk['label']}   |   من الأحد {wk['start']}   إلى الخميس {wk['end']}", "Amiri-Bold", 12, width - 16)] + [""] * 4
        days = [cell(f"{DAYS[d]}\n{wk['days'][d]}", "Amiri-Bold", 10) for d in reversed(range(5))]
        texts = [grid[i][d] if i < len(grid) else "" for d in reversed(range(5))]
        lessons = [cell(txt, "Amiri", 10.5) for txt in texts]
        n_lines = max(len(_wrap(txt, "Amiri", 10.5, col_w - 16).split("\n")) if txt else 1 for txt in texts)
        t = Table([head, days, lessons], colWidths=[col_w] * 5, rowHeights=[None, None, max(42, n_lines * 15.2 + 16)])
        style = [("SPAN", (0, 0), (-1, 0)), ("GRID", (0, 0), (-1, -1), 0.6, hex_(BORDER)),
                 ("BACKGROUND", (0, 0), (-1, 0), hex_(NAVY)), ("BACKGROUND", (0, 1), (-1, 1), hex_(SOFT)),
                 ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 2), (-1, 2), 8),
                 ("BOTTOMPADDING", (0, 2), (-1, 2), 8)]
        head[0].style = ParagraphStyle("wh", parent=head[0].style, textColor=colors.white)
        t.setStyle(TableStyle(style))
        story += [KeepTogether([t]), Spacer(1, 3.5 * mm)]
    story.append(Spacer(1, 6 * mm))
    sig = Table([[Paragraph(ar("اعتماد المشرف / مدير المدرسة: ........................"), sig_st),
                  Paragraph(ar("توقيع المدرب / المعلم: ........................"), sig_st)]], colWidths=[width / 2] * 2)
    story.append(KeepTogether([sig]))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
