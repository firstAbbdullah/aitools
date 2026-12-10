import io
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from analyzer import FIELDS, conflicts, order_days, order_slots

FONT_DIR = Path(__file__).parent / "static" / "fonts"
LABELS = {"specialty": "التخصص", "day": "اليوم", "time_slot": "الفترة", "level": "المستوى/الشعبة",
          "trainer": "المدرب", "subject": "المادة", "room": "القاعة"}
TITLE = "الجدول التدريبي"


def _cell_text(items: list[dict]) -> str:
    blocks = []
    for e in items:
        lines = [e.get("subject", "")]
        lines.append(" | ".join(x for x in (e.get("level", ""), e.get("room", "")) if x))
        blocks.append("\n".join(l for l in lines if l))
    return "\n— — —\n".join(blocks)


def trainer_tables(entries: list[dict]):
    slots = order_slots(e["time_slot"] for e in entries)
    days = order_days(e["day"] for e in entries)
    bad = {(c["trainer"], c["day"], c["time_slot"]) for c in conflicts(entries)}
    by_trainer = defaultdict(lambda: defaultdict(list))
    for e in entries:
        by_trainer[e["trainer"]][(e["day"], e["time_slot"])].append(e)
    out = []
    for trainer in sorted(by_trainer):
        cells = by_trainer[trainer]
        specs = sorted({e["specialty"] for v in cells.values() for e in v if e["specialty"]})
        out.append({
            "trainer": trainer, "specialties": specs, "count": sum(len(v) for v in cells.values()),
            "grid": [[_cell_text(cells.get((d, s), [])) for s in slots] for d in days],
            "conflict": [[(trainer, d, s) in bad for s in slots] for d in days],
        })
    return slots, days, out


def _slot_header(label: str) -> str:
    return label.replace(" - ", "\n")


def _logo_image(logo: bytes, max_h: int, max_w: int):
    from PIL import Image
    img = Image.open(io.BytesIO(logo))
    img.load()
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA")
    ratio = min(max_h / img.height, max_w / img.width, 1.0)
    w, h = max(1, int(img.width * ratio)), max(1, int(img.height * ratio))
    img = img.resize((w, h))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return buf, w, h


def _sheet_name(name: str, used: set) -> str:
    base = re.sub(r"[\[\]:*?/\\]", " ", name).strip()[:28] or "مدرب"
    cand, i = base, 2
    while cand in used:
        cand, i = f"{base[:25]} {i}", i + 1
    used.add(cand)
    return cand


def credit_line(org: str = "", author: str = "") -> str:
    """Organisation / prepared-by line shown under document titles."""
    return " — ".join(filter(None, [f"الجهة: {org}" if org else "", f"إعداد: {author}" if author else ""]))


def to_excel(entries: list[dict], logo: bytes | None = None, title: str = TITLE, org: str = "", author: str = "") -> bytes:
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    thin = Side(style="thin", color="7F8C9A")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True, readingOrder=2)
    head_fill = PatternFill("solid", fgColor="1F4E79")
    day_fill = PatternFill("solid", fgColor="DCE6F1")
    alt_fill = PatternFill("solid", fgColor="F7F9FC")
    warn_fill = PatternFill("solid", fgColor="F8D7DA")
    font = Font(name="Arial", size=11)
    bold_white = Font(name="Arial", size=12, bold=True, color="FFFFFF")
    title_font = Font(name="Arial", size=16, bold=True, color="1F4E79")

    def setup(ws, ncols: int, heading: str, sub: str = "") -> int:
        ws.sheet_view.rightToLeft = True
        ws.views.sheetView[0].rightToLeft = True
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        row = 1
        if logo:
            buf, _, h = _logo_image(logo, 70, 260)
            img = XLImage(buf)
            ws.add_image(img, "A1")
            ws.row_dimensions[1].height = h * 0.78 + 6
            row = 2
        last = get_column_letter(max(ncols, 1))
        ws.merge_cells(f"A{row}:{last}{row}")
        c = ws.cell(row, 1, heading)
        c.font, c.alignment = title_font, center
        ws.row_dimensions[row].height = 30
        row += 1
        if sub:
            ws.merge_cells(f"A{row}:{last}{row}")
            c = ws.cell(row, 1, sub)
            c.font, c.alignment = Font(name="Arial", size=11, color="555555"), center
            row += 1
        return row + 1

    def widths(ws, ncols: int, start_row: int, minimum=10, maximum=42):
        for j in range(1, ncols + 1):
            longest = 0
            for (v,) in ws.iter_rows(min_row=start_row, min_col=j, max_col=j, values_only=True):
                if v:
                    longest = max(longest, *(len(x) for x in str(v).split("\n")))
            ws.column_dimensions[get_column_letter(j)].width = max(minimum, min(maximum, longest * 1.15 + 3))

    wb = Workbook()
    ws = wb.active
    ws.title = "الجدول الشامل"
    stamp = datetime.now().strftime("%Y-%m-%d")
    credit = credit_line(org, author)
    r0 = setup(ws, len(FIELDS), title, " — ".join(filter(None, [credit, f"تاريخ الإصدار: {stamp}", f"عدد الحصص: {len(entries)}"])))
    cols = ["trainer", "day", "time_slot", "subject", "level", "room", "specialty"]
    for j, f in enumerate(cols, 1):
        c = ws.cell(r0, j, LABELS[f])
        c.font, c.fill, c.alignment, c.border = bold_white, head_fill, center, border
    slot_rank = {s: i for i, s in enumerate(order_slots(e["time_slot"] for e in entries))}
    day_rank = {d: i for i, d in enumerate(order_days(e["day"] for e in entries))}
    bad = {i for c in conflicts(entries) for i in c["indexes"]}
    ordered = sorted(range(len(entries)), key=lambda i: (entries[i]["trainer"], day_rank[entries[i]["day"]],
                                                         slot_rank[entries[i]["time_slot"]]))
    for k, i in enumerate(ordered, 1):
        for j, f in enumerate(cols, 1):
            c = ws.cell(r0 + k, j, entries[i][f])
            c.font, c.alignment, c.border = font, center, border
            c.fill = warn_fill if i in bad else (alt_fill if k % 2 == 0 else PatternFill())
    ws.freeze_panes = ws.cell(r0 + 1, 1)
    ws.auto_filter.ref = f"A{r0}:{get_column_letter(len(cols))}{r0 + len(entries)}"
    widths(ws, len(cols), r0)

    slots, days, tables = trainer_tables(entries)
    used = {ws.title}
    for t in tables:
        sh = wb.create_sheet(_sheet_name(t["trainer"], used))
        ncols = len(slots) + 1
        sub = " — ".join(filter(None, [title, credit, ("التخصص: " + "، ".join(t["specialties"])) if t["specialties"] else "",
                                        f"عدد الحصص: {t['count']}"]))
        r = setup(sh, ncols, f"جدول المدرب: {t['trainer']}", sub)
        c = sh.cell(r, 1, "اليوم / الفترة")
        c.font, c.fill, c.alignment, c.border = bold_white, head_fill, center, border
        for j, s in enumerate(slots, 2):
            c = sh.cell(r, j, _slot_header(s))
            c.font, c.fill, c.alignment, c.border = bold_white, head_fill, center, border
        sh.row_dimensions[r].height = 36
        for i, d in enumerate(days, 1):
            c = sh.cell(r + i, 1, d)
            c.font, c.fill, c.alignment, c.border = Font(name="Arial", size=12, bold=True), day_fill, center, border
            lines = 1
            for j, s in enumerate(slots, 2):
                txt = t["grid"][i - 1][j - 2]
                c = sh.cell(r + i, j, txt or None)
                c.font, c.alignment, c.border = font, center, border
                if t["conflict"][i - 1][j - 2]:
                    c.fill = warn_fill
                lines = max(lines, txt.count("\n") + 1)
            sh.row_dimensions[r + i].height = max(42, lines * 16 + 8)
        widths(sh, ncols, r, minimum=14, maximum=30)
        sh.column_dimensions["A"].width = 14
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


_fonts_ready = False


def _register_fonts():
    global _fonts_ready
    if _fonts_ready:
        return
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    pdfmetrics.registerFont(TTFont("Amiri", str(FONT_DIR / "Amiri-Regular.ttf")))
    pdfmetrics.registerFont(TTFont("Amiri-Bold", str(FONT_DIR / "Amiri-Bold.ttf")))
    _fonts_ready = True


def ar(text: str) -> str:
    import arabic_reshaper
    from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(text or ""), base_dir="R")


def _wrap(text: str, font: str, size: float, width: float) -> str:
    from reportlab.pdfbase.pdfmetrics import stringWidth
    out = []
    for para in (text or "").split("\n"):
        line = ""
        for word in para.split(" "):
            cand = f"{line} {word}".strip()
            if line and stringWidth(ar(cand), font, size) > width:
                out.append(line)
                line = word
            else:
                line = cand
        out.append(line)
    return "\n".join(ar(l) for l in out)


def to_pdf(entries: list[dict], logo: bytes | None = None, title: str = TITLE, org: str = "", author: str = "") -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    _register_fonts()
    page_w, _ = landscape(A4)
    margin = 12 * mm
    avail = page_w - 2 * margin
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=margin, rightMargin=margin,
                            topMargin=10 * mm, bottomMargin=10 * mm, title=title)
    h1 = ParagraphStyle("h1", fontName="Amiri-Bold", fontSize=18, leading=26, alignment=2,
                        textColor=colors.HexColor("#1F4E79"))
    sub = ParagraphStyle("sub", fontName="Amiri", fontSize=11, leading=16, alignment=2,
                         textColor=colors.HexColor("#555555"))
    navy, light, warn = colors.HexColor("#1F4E79"), colors.HexColor("#DCE6F1"), colors.HexColor("#F8D7DA")

    slots, days, tables = trainer_tables(entries)
    n = len(slots)
    fs = 10 if n <= 6 else 8.5 if n <= 9 else 7
    day_w = 22 * mm
    slot_w = (avail - day_w) / max(n, 1)
    story = []
    for k, t in enumerate(tables):
        if logo:
            lb, w, h = _logo_image(logo, 160, 480)
            scale = min(18 * mm / h, 60 * mm / w)
            img = Image(lb, width=w * scale, height=h * scale)
            img.hAlign = "RIGHT"
            story.append(img)
            story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(ar(f"جدول المدرب: {t['trainer']}"), h1))
        info = [title] + ([credit_line(org, author)] if org or author else []) + (["التخصص: " + "، ".join(t["specialties"])] if t["specialties"] else [])
        info.append(f"عدد الحصص: {t['count']}")
        story.append(Paragraph(ar(" — ".join(info)), sub))
        story.append(Spacer(1, 3 * mm))

        header = [_wrap(_slot_header(s), "Amiri-Bold", fs, slot_w - 6) for s in reversed(slots)] + [ar("اليوم")]
        data = [header]
        for i, d in enumerate(days):
            row = [_wrap(t["grid"][i][j], "Amiri", fs, slot_w - 6) for j in reversed(range(n))]
            data.append(row + [ar(d)])
        heights = [None] + [max(34, (max(c.count("\n") for c in r) + 1) * fs * 1.45 + 14) for r in data[1:]]
        tbl = Table(data, colWidths=[slot_w] * n + [day_w], rowHeights=heights, repeatRows=1)
        style = [
            ("FONTNAME", (0, 0), (-1, -1), "Amiri"),
            ("FONTNAME", (0, 0), (-1, 0), "Amiri-Bold"),
            ("FONTNAME", (-1, 0), (-1, -1), "Amiri-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), fs),
            ("LEADING", (0, 0), (-1, -1), fs * 1.45),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#7F8C9A")),
            ("BACKGROUND", (0, 0), (-1, 0), navy),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("BACKGROUND", (-1, 1), (-1, -1), light),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ]
        for i in range(len(days)):
            for j in range(n):
                if t["conflict"][i][j]:
                    style.append(("BACKGROUND", (n - 1 - j, i + 1), (n - 1 - j, i + 1), warn))
        tbl.setStyle(TableStyle(style))
        story.append(tbl)
        if k < len(tables) - 1:
            story.append(PageBreak())
    if not story:
        story.append(Paragraph(ar("لا توجد بيانات"), h1))
    doc.build(story)
    return buf.getvalue()
