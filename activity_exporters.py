import io
from xml.sax.saxutils import escape

from class_activities import LETTERS, matching_layout
import branding
from exporters import _logo_image, _register_fonts, _wrap, ar

NAVY, SOFT, PALE, BORDER, MUTED, INK = "1F4E79", "EAF1F9", "F7FAFD", "9FB3C8", "5B6B7D", "1D2733"
# a new PDF takes the colours of the logo it carries; without one it keeps these
PDF_PALETTE = branding.Palette(primary=NAVY, secondary="2E86DE", dark="163A5C", soft=SOFT, stripe=PALE)
KIND_COLORS = {"مفهوم": "2E86DE", "سؤال": "1E9E6A", "أكمل": "D68910", "تطبيق": "8E44AD"}
DEFAULT_TITLE = "أنشطة الصف والمجموعات"


def _title(pack: dict) -> str:
    t = pack["header"].get("title")
    return f"{DEFAULT_TITLE}: {t}" if t else DEFAULT_TITLE


def _info(pack: dict) -> list[tuple[str, str]]:
    h = pack["header"]
    return [("الدرس / الموضوع", h.get("title") or "—"), ("المرحلة / الصف", h.get("stage") or "—"),
            ("المعلم / المدرب", h.get("teacher") or "—"), ("الجهة", h.get("organization") or "—"),
            ("نمط العمل", h["mode_label"]), ("مدة النشاط", f"{h['duration']} دقيقة"),
            ("عدد الفرق", str(h["groups"])), ("الفرق", "، ".join(h["teams"]))]


def _question_text(item: dict) -> str:
    opts = item.get("options") or []
    if not opts:
        return item["question"]
    return item["question"] + "\n" + "\n".join(f"({LETTERS[k]}) {o}" for k, o in enumerate(opts))


# ---------------------------------------------------------------- PDF

def to_pdf(pack: dict, logo: bytes | None = None) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (CondPageBreak, Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate,
                                    Spacer, Table, TableStyle)

    _register_fonts()
    pal = branding.logo_palette(logo, PDF_PALETTE)
    NAVY, SOFT, PALE, ACCENT2 = pal.primary, pal.soft, pal.stripe, pal.secondary  # identity follows the logo
    page_w, page_h = A4
    margin = 13 * mm
    width = page_w - 2 * margin
    hx = lambda c: colors.HexColor("#" + c)
    buf = io.BytesIO()
    styles = {}

    def st(font="Amiri", size=11, align=2, color=INK, lead=1.5):
        key = (font, size, align, color, lead)
        if key not in styles:
            styles[key] = ParagraphStyle(f"s{len(styles)}", fontName=font, fontSize=size, leading=size * lead,
                                         alignment=align, textColor=hx(color))
        return styles[key]

    def P(text, w, font="Amiri", size=11, align=2, color=INK):
        lines = _wrap(str(text or ""), font, size, w - 13).split("\n") if text else [""]
        return Paragraph("<br/>".join(escape(l) for l in lines), st(font, size, align, color))

    def H(text, size=15, color=NAVY):
        return Paragraph(escape(ar(text)), st("Amiri-Bold", size, 2, color, 1.6))

    def table(rows, widths, header=True, extra=(), heights=None):
        """rows/widths in logical (right-to-left) order; reversed for drawing."""
        t = Table([list(reversed(r)) for r in rows], colWidths=list(reversed(widths)), rowHeights=heights,
                  repeatRows=1 if header else 0)
        style = [("GRID", (0, 0), (-1, -1), 0.6, hx(BORDER)), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                 ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]
        if header:
            style.append(("BACKGROUND", (0, 0), (-1, 0), hx(SOFT)))
        t.setStyle(TableStyle(style + list(extra)))
        return t

    def footer(canvas, doc):
        canvas.setFont("Amiri", 9)
        canvas.setFillColor(hx(MUTED))
        canvas.drawCentredString(page_w / 2, 7 * mm, ar(f"{_title(pack)} — صفحة {doc.page}"))

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=12 * mm,
                            bottomMargin=14 * mm, title=_title(pack))
    story = []
    if logo:
        lb, w, h = _logo_image(logo, 200, 600)
        sc = min(18 * mm / h, 55 * mm / w)
        story += [Image(lb, width=w * sc, height=h * sc), Spacer(1, 2 * mm)]
    story += [Paragraph(escape(ar(_title(pack))), st("Amiri-Bold", 20, 1, NAVY, 1.5)), Spacer(1, 3 * mm)]
    info = _info(pack)
    rows = [[P(info[k][0], width * .18, "Amiri-Bold", 10.5), P(info[k][1], width * .32, size=10.5),
             P(info[k + 1][0], width * .18, "Amiri-Bold", 10.5), P(info[k + 1][1], width * .32, size=10.5)]
            for k in range(0, len(info), 2)]
    story += [table(rows, [width * .18, width * .32, width * .18, width * .32], header=False,
                    extra=[("BACKGROUND", (3, 0), (3, -1), hx(SOFT)), ("BACKGROUND", (1, 0), (1, -1), hx(SOFT))]),
              Spacer(1, 5 * mm), H("دليل المعلم لتنفيذ الأنشطة", 16)]
    for i, a in enumerate(pack["activities"], 1):
        block = [Spacer(1, 2 * mm), H(f"{i}. {a['name']}", 13.5, ACCENT2)]
        rows = [[P("الهدف", width * .2, "Amiri-Bold"), P(a["objective"], width * .8)],
                [P("المدة المقترحة", width * .2, "Amiri-Bold"), P(a["duration"], width * .8)],
                [P("الأدوات المطلوبة", width * .2, "Amiri-Bold"), P("، ".join(a["materials"]), width * .8)],
                [P("خطوات التنفيذ", width * .2, "Amiri-Bold"),
                 P("\n".join(f"{k}. {s}" for k, s in enumerate(a["steps"], 1)), width * .8)]]
        block.append(table(rows, [width * .2, width * .8], header=False,
                           extra=[("BACKGROUND", (1, 0), (1, -1), hx(SOFT))]))
        story.append(KeepTogether(block))

    # cards: 2 columns x 4 rows per page, dashed cut lines
    if pack["cards"]:
        story += [PageBreak(), H("بطاقات المراجعة والتحدي — قصّ على الخطوط المتقطعة واطوِ من المنتصف", 13.5),
                  Spacer(1, 2 * mm)]
        cw, chh = width / 2, 61 * mm
        inner = cw - 8 * mm

        def card(c, n):
            color = KIND_COLORS.get(c["kind"], NAVY)
            t = Table([[P(f"بطاقة {n} — {c['kind']}", inner, "Amiri-Bold", 10, 1, "FFFFFF")],
                       [P(c["front"], inner, "Amiri-Bold", 11.5, 1)],
                       [P("- - - - - - -  اطوِ هنا  - - - - - - -", inner, size=8, align=1, color=MUTED)],
                       [P(c["back"], inner, size=10.5, align=1, color="34495E")]],
                      colWidths=[inner], rowHeights=[7 * mm, 22 * mm, 5 * mm, 22 * mm])
            t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, 0), hx(color)), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                   ("BACKGROUND", (0, 3), (0, 3), hx(PALE)), ("TOPPADDING", (0, 0), (-1, -1), 1),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
            return t

        cards = [card(c, n) for n, c in enumerate(pack["cards"], 1)]
        for start in range(0, len(cards), 8):
            chunk = cards[start:start + 8]
            rows = [chunk[k:k + 2] + [""] * (2 - len(chunk[k:k + 2])) for k in range(0, len(chunk), 2)]
            grid = Table([list(reversed(r)) for r in rows], colWidths=[cw, cw], rowHeights=[chh] * len(rows))
            grid.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.8, hx(MUTED), None, (4, 3)),
                                      ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
            story.append(grid)
            if start + 8 < len(cards):
                story.append(PageBreak())

    # group challenge
    h = pack["header"]
    teams, rounds = h["teams"], pack["rounds"]
    story += [PageBreak(), H("تحدي المجموعات (سباق النقاط)", 17), Spacer(1, 1 * mm), H("قواعد اللعب", 12.5, ACCENT2)]
    story.append(P("\n".join(f"{k}. {r}" for k, r in enumerate(pack["rules"], 1)), width))
    story += [Spacer(1, 4 * mm), H("جدول متابعة النقاط", 12.5, ACCENT2)]
    heads = ["الفريق"] + [f"الجولة {k + 1}\n{r['points']} نقطة" for k, r in enumerate(rounds)] + ["نقاط إضافية", "المجموع", "الترتيب"]
    cw = [width * .26] + [(width * .74) / (len(heads) - 1)] * (len(heads) - 1)
    rows = [[P(x, cw[k], "Amiri-Bold", 10.5, 1) for k, x in enumerate(heads)]]
    rows += [[P(t, cw[0], "Amiri-Bold", 11, 1)] + [""] * (len(heads) - 1) for t in teams]
    sb = table(rows, cw, extra=[("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, hx(PALE)])],
               heights=[None] + [11 * mm] * len(teams))
    story += [sb, Spacer(1, 5 * mm)]
    for r in rounds:
        block = [CondPageBreak(40 * mm), H(f"{r['title']} — {r['points']} نقطة لكل إجابة صحيحة", 12.5, ACCENT2)]
        w3 = [width * .18, width * .5, width * .32]
        rows = [[P(x, w3[k], "Amiri-Bold", 10.5, 1) for k, x in enumerate(("الفريق", "السؤال", "الإجابة (للمعلم)"))]]
        for it in r["items"]:
            rows.append([P(teams[it["team"]] if it["team"] < len(teams) else "", w3[0], "Amiri-Bold", 10.5, 1),
                         P(_question_text(it), w3[1], size=10.5), P(it["answer"], w3[2], size=10, color="34495E")])
        if len(rows) == 1:
            rows.append(["", P("لا توجد أسئلة في هذه الجولة", w3[1], size=10, color=MUTED), ""])
        block.append(table(rows, w3))
        story += block

    # quick activity
    story += [PageBreak(), H("صح أم خطأ السريع", 17)]
    if pack["true_false"]:
        w3 = [width * .08, width * .7, width * .22]
        rows = [[P(x, w3[k], "Amiri-Bold", 10.5, 1) for k, x in enumerate(("م", "العبارة", "الإجابة"))]]
        rows += [[P(str(k), w3[0], align=1), P(q["statement"], w3[1]), P("صح (   )    خطأ (   )", w3[2], align=1)]
                 for k, q in enumerate(pack["true_false"], 1)]
        story.append(table(rows, w3))
    else:
        story.append(P("لا توجد عبارات.", width, color=MUTED))
    story += [Spacer(1, 6 * mm), H("نشاط ربط المفاهيم", 17),
              P("صِل كل مفهوم بتعريفه المناسب بكتابة الحرف أمام الرقم.", width, color=MUTED)]
    defs, key = matching_layout(pack["matching"])
    if pack["matching"]:
        w5 = [width * .06, width * .24, width * .1, width * .08, width * .52]
        rows = [[P(x, w5[k], "Amiri-Bold", 10.5, 1) for k, x in enumerate(("م", "المفهوم", "الحرف", "", "التعريف"))]]
        for k, m in enumerate(pack["matching"]):
            rows.append([P(str(k + 1), w5[0], align=1), P(m["term"], w5[1], "Amiri-Bold"), "",
                         P(f"({LETTERS[k]})", w5[3], "Amiri-Bold", align=1), P(defs[k], w5[4], size=10.5)])
        story.append(table(rows, w5))
    story += [CondPageBreak(60 * mm), Spacer(1, 6 * mm), H("مفتاح الإجابات (للمعلم)", 14, "C0392B")]
    if pack["true_false"]:
        story.append(P("\n".join(f"{k}. {'صح' if q['answer'] else 'خطأ'}" + (f" — {q['explanation']}" if q["explanation"] and not q["answer"] else "")
                                 for k, q in enumerate(pack["true_false"], 1)), width, size=10.5))
    if pack["matching"]:
        story.append(P("الربط: " + "   ".join(f"{k + 1} ← ({c})" for k, c in enumerate(key)), width, "Amiri-Bold", 11))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


# ---------------------------------------------------------------- Excel

def to_excel(pack: dict, logo: bytes | None = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    thin = Side(style="thin", color=BORDER)
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True, readingOrder=2)
    right = Alignment(horizontal="right", vertical="center", wrap_text=True, readingOrder=2)
    fill = lambda c: PatternFill("solid", fgColor=c)
    F = lambda size=11, bold=False, color=INK: Font(name="Arial", size=size, bold=bold, color=color)
    wb = Workbook()

    def sheet(name, widths, landscape=False, first=False):
        ws = wb.active if first else wb.create_sheet()
        ws.title = name
        ws.sheet_view.rightToLeft = True
        ws.sheet_view.showGridLines = False
        ws.page_setup.orientation = "landscape" if landscape else "portrait"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_options.horizontalCentered = True
        ws.oddFooter.center.text = "صفحة &P من &N"
        for k, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(k)].width = w
        return ws

    def title_row(ws, r, text, ncols, size=15, color=NAVY):
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncols)
        c = ws.cell(r, 1, text)
        c.font, c.alignment = F(size, True, color), center
        ws.row_dimensions[r].height = size * 1.9
        return r + 1

    def header_row(ws, r, labels):
        for k, lab in enumerate(labels, 1):
            c = ws.cell(r, k, lab)
            c.font, c.fill, c.alignment, c.border = F(11, True, "FFFFFF"), fill(NAVY), center, box
        ws.row_dimensions[r].height = 24
        return r + 1

    def data_row(ws, r, values, zebra=False, aligns=None, height=None):
        for k, v in enumerate(values, 1):
            c = ws.cell(r, k, v if v != "" else None)
            c.font, c.border = F(11), box
            c.alignment = (aligns or {}).get(k, right)
            if zebra:
                c.fill = fill(PALE)
        longest = max((len(str(v)) / max(8, ws.column_dimensions[get_column_letter(k)].width * 1.1)
                       for k, v in enumerate(values, 1) if v), default=1)
        ws.row_dimensions[r].height = height or max(22, min(160, (int(longest) + 1 + sum(str(v).count("\n") for v in values)) * 15 + 6))
        return r + 1

    def info_block(ws, r, ncols):
        if logo:
            buf, _, h = _logo_image(logo, 56, 220)
            ws.add_image(XLImage(buf), "A1")
            ws.row_dimensions[1].height = h * 0.78 + 6
            r = 2
        r = title_row(ws, r, _title(pack), ncols, 16)
        h = pack["header"]
        credit = "   |   ".join(x for x in (f"الجهة: {h['organization']}" if h.get("organization") else "",
                                              f"المعلم: {h['teacher']}" if h.get("teacher") else "") if x)
        if credit:
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncols)
            c = ws.cell(r, 1, credit)
            c.font, c.alignment = F(11, True, NAVY), center
            ws.row_dimensions[r].height = 22
            r += 1
        line = f"المرحلة: {h.get('stage') or '—'}   |   نمط العمل: {h['mode_label']}   |   المدة: {h['duration']} دقيقة   |   عدد الفرق: {h['groups']}"
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncols)
        c = ws.cell(r, 1, line)
        c.font, c.alignment, c.fill = F(11, False, MUTED), center, fill(SOFT)
        ws.row_dimensions[r].height = 22
        return r + 2

    # 1) cards
    ws = sheet("بطاقات الأسئلة والأجوبة", [7, 11, 50, 58], first=True)
    r = info_block(ws, 1, 4)
    r = title_row(ws, r, "بطاقات المراجعة والتحدي", 4, 13)
    r = header_row(ws, r, ["رقم", "النوع", "الوجه الأمامي (سؤال / مفهوم)", "الوجه الخلفي (إجابة / شرح / مثال)"])
    for n, c in enumerate(pack["cards"], 1):
        r0 = r
        r = data_row(ws, r, [n, c["kind"], c["front"], c["back"]], n % 2 == 0, {1: center, 2: center})
        ws.cell(r0, 2).font = F(11, True, KIND_COLORS.get(c["kind"], NAVY))
    ws.freeze_panes = ws.cell(r - len(pack["cards"]), 1) if pack["cards"] else None

    # 2) group challenge + scoreboard
    rounds, teams = pack["rounds"], pack["header"]["teams"]
    ncols = max(6, len(rounds) + 4)
    ws = sheet("تحدي المجموعات والنقاط", ([24, 16, 16, 44, 36, 34] + [16] * ncols)[:ncols], landscape=True)
    r = info_block(ws, 1, ncols)
    r = title_row(ws, r, "تحدي المجموعات (سباق النقاط) — قواعد اللعب", ncols, 13)
    for k, rule in enumerate(pack["rules"], 1):
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncols)
        c = ws.cell(r, 1, f"{k}. {rule}")
        c.font, c.alignment = F(11), right
        ws.row_dimensions[r].height = 20
        r += 1
    r += 1
    r = title_row(ws, r, "جدول متابعة النقاط", ncols, 13)
    heads = ["الفريق"] + [f"الجولة {k + 1} - {x['points']} نقطة" for k, x in enumerate(rounds)] + ["نقاط إضافية", "المجموع", "الترتيب"]
    r = header_row(ws, r, heads)
    first, last = r, r + len(teams) - 1
    total_col = len(heads) - 1
    for k, t in enumerate(teams):
        row = [t] + [""] * (len(heads) - 1)
        data_row(ws, r, row, k % 2 == 1, {j: center for j in range(1, len(heads) + 1)}, height=28)
        ws.cell(r, 1).font = F(11, True, NAVY)
        a, b = get_column_letter(2), get_column_letter(total_col - 1)
        tc = get_column_letter(total_col)
        ws.cell(r, total_col, f"=SUM({a}{r}:{b}{r})").font = F(12, True, NAVY)
        ws.cell(r, total_col + 1, f"=RANK({tc}{r},${tc}${first}:${tc}${last})")
        r += 1
    r += 1
    r = title_row(ws, r, "أسئلة الجولات (ورقة المعلم)", ncols, 13)
    ws2_heads = ["الفريق", "الجولة", "النقاط", "السؤال", "الخيارات", "الإجابة"]
    r = header_row(ws, r, ws2_heads + [""] * (ncols - len(ws2_heads)))
    for j in range(len(ws2_heads) + 1, ncols + 1):
        ws.cell(r - 1, j).fill = PatternFill(fill_type=None)
        ws.cell(r - 1, j).border = Border()
    z = 0
    for k, rd in enumerate(rounds, 1):
        for it in rd["items"]:
            opts = "\n".join(f"({LETTERS[i]}) {o}" for i, o in enumerate(it["options"]))
            data_row(ws, r, [teams[it["team"]] if it["team"] < len(teams) else "", f"الجولة {k}", rd["points"],
                             it["question"], opts, it["answer"]], z % 2 == 1, {1: center, 2: center, 3: center})
            r += 1
            z += 1

    # 3) true/false + matching
    ws = sheet("صح أم خطأ والربط", [7, 62, 14, 40])
    r = info_block(ws, 1, 4)
    r = title_row(ws, r, "صح أم خطأ السريع", 4, 13)
    r = header_row(ws, r, ["م", "العبارة", "الإجابة", "التصحيح / التوضيح"])
    for k, q in enumerate(pack["true_false"], 1):
        r0 = r
        r = data_row(ws, r, [k, q["statement"], "صح" if q["answer"] else "خطأ", q["explanation"]], k % 2 == 0,
                     {1: center, 3: center})
        ws.cell(r0, 3).font = F(11, True, "1E9E6A" if q["answer"] else "C0392B")
    r += 1
    r = title_row(ws, r, "نشاط ربط المفاهيم", 4, 13)
    defs, key = matching_layout(pack["matching"])
    r = header_row(ws, r, ["م", "المفهوم", "الحرف الصحيح", "(الحرف) التعريف"])
    for k, m in enumerate(pack["matching"]):
        r = data_row(ws, r, [k + 1, m["term"], key[k], f"({LETTERS[k]}) {defs[k]}"], k % 2 == 1, {1: center, 3: center})

    # 4) teacher guide
    ws = sheet("دليل المعلم", [22, 90])
    r = info_block(ws, 1, 2)
    for a in pack["activities"]:
        r = title_row(ws, r, a["name"], 2, 13, "2E86DE")
        for lab, val in (("الهدف", a["objective"]), ("المدة المقترحة", a["duration"]),
                         ("الأدوات المطلوبة", "، ".join(a["materials"])),
                         ("خطوات التنفيذ", "\n".join(f"{k}. {s}" for k, s in enumerate(a["steps"], 1)))):
            r0 = r
            r = data_row(ws, r, [lab, val])
            ws.cell(r0, 1).font, ws.cell(r0, 1).fill = F(11, True, NAVY), fill(SOFT)
        r += 1
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
