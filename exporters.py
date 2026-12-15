import io
import re
from collections import defaultdict

import branding
from analyzer import conflicts, order_days, order_slots
from branding import ACCENT, GRID, INK, MUTED, SOFT, STRIPE, WARN_BG, Identity
from branding import ar, wrap as _wrap

# the shared helpers keep their old names here: other exporters import them from this module
_logo_image = branding.logo_image
_register_fonts = branding.register_fonts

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
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    thin = Side(style="thin", color=GRID)
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True, readingOrder=2)
    head_fill = PatternFill("solid", fgColor=ACCENT)
    day_fill = PatternFill("solid", fgColor=SOFT)
    alt_fill = PatternFill("solid", fgColor=STRIPE)
    warn_fill = PatternFill("solid", fgColor=WARN_BG)
    font = Font(name="Arial", size=11, color=INK)
    bold_white = Font(name="Arial", size=12, bold=True, color="FFFFFF")

    def setup(ws, ncols: int, ident: Identity, heading: str) -> int:
        branding.xl_page(ws, ident, landscape=True)
        return branding.xl_letterhead(ws, ncols, ident, heading)

    def widths(ws, ncols: int, start_row: int, minimum=10, maximum=42):
        for j in range(1, ncols + 1):
            longest = 0
            for (v,) in ws.iter_rows(min_row=start_row, min_col=j, max_col=j, values_only=True):
                if v:
                    longest = max(longest, *(len(x) for x in str(v).split("\n")))
            ws.column_dimensions[get_column_letter(j)].width = max(minimum, min(maximum, longest * 1.15 + 3))

    base = Identity(title, org, author, logo)
    wb = Workbook()
    branding.xl_properties(wb, base, "جداول المدربين")
    ws = wb.active
    ws.title = "الجدول الشامل"
    slots, days, tables = trainer_tables(entries)
    overview = Identity(title, org, author, logo, [("عدد الحصص", str(len(entries))), ("عدد المدربين", str(len(tables)))])
    cols = ["trainer", "day", "time_slot", "subject", "level", "room", "specialty"]
    r0 = setup(ws, len(cols), overview, title)
    for j, f in enumerate(cols, 1):
        c = ws.cell(r0, j, LABELS[f])
        c.font, c.fill, c.alignment, c.border = bold_white, head_fill, center, border
    ws.row_dimensions[r0].height = 24
    slot_rank = {s: i for i, s in enumerate(order_slots(e["time_slot"] for e in entries))}
    day_rank = {d: i for i, d in enumerate(order_days(e["day"] for e in entries))}
    bad = {i for c in conflicts(entries) for i in c["indexes"]}
    ordered = sorted(range(len(entries)), key=lambda i: (entries[i]["trainer"], day_rank[entries[i]["day"]],
                                                         slot_rank[entries[i]["time_slot"]]))
    for k, i in enumerate(ordered, 1):
        for j, f in enumerate(cols, 1):
            c = ws.cell(r0 + k, j, entries[i][f] or None)
            c.font, c.alignment, c.border = font, center, border
            if i in bad:
                c.fill = warn_fill
            elif k % 2 == 0:
                c.fill = alt_fill
    ws.freeze_panes = ws.cell(r0 + 1, 1)
    ws.print_title_rows = f"{r0}:{r0}"
    ws.auto_filter.ref = f"A{r0}:{get_column_letter(len(cols))}{r0 + len(entries)}"
    widths(ws, len(cols), r0)

    used = {ws.title}
    for t in tables:
        sh = wb.create_sheet(_sheet_name(t["trainer"], used))
        ncols = len(slots) + 1
        extra = ([("التخصص", "، ".join(t["specialties"]))] if t["specialties"] else []) + [("عدد الحصص", str(t["count"]))]
        r = setup(sh, ncols, Identity(title, org, author, logo, extra), f"جدول المدرب: {t['trainer']}")
        c = sh.cell(r, 1, "اليوم / الفترة")
        c.font, c.fill, c.alignment, c.border = bold_white, head_fill, center, border
        for j, s in enumerate(slots, 2):
            c = sh.cell(r, j, _slot_header(s))
            c.font, c.fill, c.alignment, c.border = bold_white, head_fill, center, border
        sh.row_dimensions[r].height = 36
        for i, d in enumerate(days, 1):
            c = sh.cell(r + i, 1, d)
            c.font, c.fill, c.alignment, c.border = Font(name="Arial", size=12, bold=True, color=ACCENT), day_fill, center, border
            lines = 1
            for j, s in enumerate(slots, 2):
                txt = t["grid"][i - 1][j - 2]
                c = sh.cell(r + i, j, txt or None)
                c.font, c.alignment, c.border = font, center, border
                if t["conflict"][i - 1][j - 2]:
                    c.fill = warn_fill
                lines = max(lines, txt.count("\n") + 1)
            sh.row_dimensions[r + i].height = max(42, lines * 16 + 8)
        sh.print_title_rows = f"{r}:{r}"
        widths(sh, ncols, r, minimum=14, maximum=30)
        sh.column_dimensions["A"].width = 14
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def to_pdf(entries: list[dict], logo: bytes | None = None, title: str = TITLE, org: str = "", author: str = "") -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Table, TableStyle

    page_w, _ = landscape(A4)
    margin = 12 * mm
    avail = page_w - 2 * margin
    buf = io.BytesIO()
    pal = branding.logo_palette(logo)  # the logo's colours; the platform's when there is none
    base = Identity(title, org, author, logo, palette=pal)
    doc = branding.pdf_document(buf, landscape(A4), base, margin)
    hx = lambda c: colors.HexColor("#" + c)

    slots, days, tables = trainer_tables(entries)
    n = len(slots)
    fs = 10 if n <= 6 else 8.5 if n <= 9 else 7
    day_w = 22 * mm
    slot_w = (avail - day_w) / max(n, 1)
    story = []
    for k, t in enumerate(tables):
        extra = ([("التخصص", "، ".join(t["specialties"]))] if t["specialties"] else []) + [("عدد الحصص", str(t["count"]))]
        story += branding.pdf_letterhead(Identity(title, org, author, logo, extra, pal), avail, f"جدول المدرب: {t['trainer']}")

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
            ("GRID", (0, 0), (-1, -1), 0.6, hx(GRID)),
            ("TEXTCOLOR", (0, 1), (-2, -1), hx(INK)),
            ("BACKGROUND", (0, 0), (-1, 0), hx(pal.primary)),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("BACKGROUND", (-1, 1), (-1, -1), hx(pal.soft)),
            ("TEXTCOLOR", (-1, 1), (-1, -1), hx(pal.primary)),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ]
        for i in range(len(days)):
            for j in range(n):
                if t["conflict"][i][j]:
                    style.append(("BACKGROUND", (n - 1 - j, i + 1), (n - 1 - j, i + 1), hx(WARN_BG)))
        tbl.setStyle(TableStyle(style))
        story.append(tbl)
        if any(any(r) for r in t["conflict"]):
            story.append(branding.pdf_paragraph("الخلايا المظللة: تعارض في وقت المدرب (حصتان أو أكثر في الفترة نفسها).",
                                                "Amiri", 9, 2, MUTED, avail))
        if k < len(tables) - 1:
            story.append(PageBreak())
    if not story:
        story += branding.pdf_letterhead(base, avail)
        story.append(branding.pdf_paragraph("لا توجد بيانات", "Amiri-Bold", 14, 1, MUTED))
    branding.pdf_build(doc, story, base)
    return buf.getvalue()
