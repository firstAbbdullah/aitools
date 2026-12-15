"""Study timer: validates the study log kept in the browser, summarises it (focus time, breaks, time per topic)
and builds Excel / PDF reports. Pure Python, no external services.

The countdown itself runs in the browser (static/js/study_core.js) from wall-clock end times, so it keeps
correct time when the tab is in the background. The server never trusts totals sent by the page: it
re-reads every entry, clamps it to sane limits and recomputes everything before exporting.
"""
from __future__ import annotations

import io
import re
from datetime import date
from xml.sax.saxutils import escape

import branding

MAX_ENTRIES = 500
MAX_SECONDS = 4 * 3600          # one logged session can never be longer than this
LIMITS = {"focus": (1, 180), "short": (1, 60), "long": (1, 90), "every": (2, 12)}
DEFAULTS = {"focus": 25, "short": 5, "long": 15, "every": 4}
PRESETS = {"focus": [25, 50], "short": [5, 10], "long": [15, 20, 30]}
KINDS = {"focus": "تركيز", "short": "استراحة قصيرة", "long": "استراحة طويلة"}
STATUS = {"done": "مكتملة", "partial": "مُختصرة"}
NO_TOPIC = "بدون موضوع"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,40}$")


class TimerError(ValueError):
    pass


def text(value, limit: int = 120) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()[:limit]


def _int(value, lo: int, hi: int, default: int | None = None) -> int | None:
    try:
        v = float(str(value).strip())
    except (TypeError, ValueError):
        return default
    if v != v:  # NaN
        return default
    return int(max(lo, min(hi, round(v))))


def settings(data) -> dict:
    """Durations in minutes, clamped to LIMITS; anything missing falls back to DEFAULTS."""
    data = data if isinstance(data, dict) else {}
    return {k: _int(data.get(k), *LIMITS[k], default=DEFAULTS[k]) for k in DEFAULTS}


def entries(data) -> list[dict]:
    """Clean log entries, oldest first. Entries that make no sense are dropped, not guessed."""
    raw = data if isinstance(data, list) else []
    out, seen = [], set()
    for e in raw[:MAX_ENTRIES]:
        if not isinstance(e, dict) or e.get("kind") not in KINDS:
            continue
        seconds = _int(e.get("seconds"), 0, MAX_SECONDS)
        if not seconds:
            continue
        planned = _int(e.get("planned"), 0, 180 * 60, default=0)
        eid = str(e.get("id") or "")
        eid = eid if _ID_RE.match(eid) else f"e{len(out) + 1}"
        if eid in seen:
            continue
        seen.add(eid)
        d = str(e.get("date") or "")
        st, en = str(e.get("start_time") or ""), str(e.get("end_time") or "")
        out.append({"id": eid, "kind": e["kind"], "topic": text(e.get("topic"), 80), "planned": planned, "seconds": seconds,
                    "status": "partial" if e.get("status") == "partial" else "done",
                    "date": d if _DATE_RE.match(d) else "", "start_time": st if _TIME_RE.match(st) else "",
                    "end_time": en if _TIME_RE.match(en) else "", "at": _int(e.get("end"), 0, 10 ** 14, default=0)})
    out.sort(key=lambda x: (x["date"], x["end_time"], x["at"]))
    return out


def minutes(seconds: int) -> float:
    """Seconds as minutes with one decimal (half up): 1530 -> 25.5."""
    return int(seconds * 10 / 60 + 0.5) / 10


def duration_text(seconds: int) -> str:
    """1 س 05 د / 25 د / 40 ث."""
    seconds = int(seconds or 0)
    if seconds < 60:
        return f"{seconds} ث"
    m = int(seconds / 60 + 0.5)
    h, m = divmod(m, 60)
    return f"{h} س {m:02d} د" if h else f"{m} د"


def sessions_text(n: int) -> str:
    """Arabic count: جلسة واحدة / جلستان / 3 جلسات / 11 جلسة."""
    return "جلسة واحدة" if n == 1 else "جلستان" if n == 2 else f"{n} جلسات" if 3 <= n <= 10 else f"{n} جلسة"


def num_text(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:.1f}"


def summarize(items: list[dict]) -> dict:
    focus = [e for e in items if e["kind"] == "focus"]
    breaks = [e for e in items if e["kind"] != "focus"]
    focus_s = sum(e["seconds"] for e in focus)
    topics: dict[str, dict] = {}
    for e in focus:
        t = topics.setdefault(e["topic"] or NO_TOPIC, {"topic": e["topic"] or NO_TOPIC, "sessions": 0, "seconds": 0})
        t["sessions"] += 1
        t["seconds"] += e["seconds"]
    by_topic = sorted(topics.values(), key=lambda t: (-t["seconds"], t["topic"]))
    for t in by_topic:
        t["share"] = round(t["seconds"] * 100 / focus_s) if focus_s else 0
    days = sorted({e["date"] for e in items if e["date"]})
    return {"entries": len(items), "focus_sessions": len(focus), "focus_done": sum(e["status"] == "done" for e in focus),
            "focus_seconds": focus_s, "focus_minutes": minutes(focus_s),
            "break_sessions": len(breaks), "break_seconds": sum(e["seconds"] for e in breaks),
            "longest_focus": max((e["seconds"] for e in focus), default=0), "topics": by_topic,
            "days": days, "first": days[0] if days else "", "last": days[-1] if days else ""}


def summary(payload: dict) -> dict:
    items = entries(payload.get("entries"))
    return {"entries": items, "summary": summarize(items), "settings": settings(payload.get("settings"))}


# ------------------------------------------------------------------ report model

def _header(payload: dict) -> dict:
    h = payload.get("header") if isinstance(payload.get("header"), dict) else {}
    return {k: text(h.get(k), 150) for k in ("title", "name", "organization", "scope", "note")}


def report(payload: dict) -> dict:
    items = entries(payload.get("entries"))
    if not items:
        raise TimerError("السجل فارغ: أكمل جلسة واحدة على الأقل قبل التصدير.")
    s = summarize(items)
    h = _header(payload)
    period = s["first"] if s["first"] == s["last"] else (f"{s['first']} إلى {s['last']}" if s["first"] else "")
    info = [("الاسم", h["name"]), ("الجهة", h["organization"]), ("الفترة", h["scope"] or period),
            ("تاريخ الإصدار", date.today().strftime("%Y-%m-%d"))]
    head = ["#", "التاريخ", "الموضوع", "النوع", "المخطط (د)", "الفعلي (د)", "البداية", "الانتهاء", "الحالة"]
    rows = []
    for i, e in enumerate(items, 1):
        rows.append({"cells": [str(i), e["date"] or "—", e["topic"] or "—", KINDS[e["kind"]],
                               num_text(minutes(e["planned"])) if e["planned"] else "—", num_text(minutes(e["seconds"])),
                               e["start_time"] or "—", e["end_time"] or "—", STATUS[e["status"]]],
                     "break": e["kind"] != "focus", "partial": e["status"] == "partial"})
    summ = [("إجمالي وقت التركيز", f"{duration_text(s['focus_seconds'])} ({num_text(s['focus_minutes'])} دقيقة)"),
            ("جلسات التركيز", f"{s['focus_sessions']} (المكتملة {s['focus_done']})"),
            ("أطول جلسة تركيز", duration_text(s["longest_focus"]) if s["longest_focus"] else "—"),
            ("الاستراحات", f"{s['break_sessions']} ({duration_text(s['break_seconds'])})" if s["break_sessions"] else "—"),
            ("عدد الموضوعات", str(len(s["topics"])))]
    if len(s["days"]) > 1:
        summ.append(("أيام المذاكرة", str(len(s["days"]))))
    topics = [[t["topic"], str(t["sessions"]), num_text(minutes(t["seconds"])), f"{t['share']}%"] for t in s["topics"]]
    return {"title": h["title"] or "سجل المذاكرة", "header": h, "info": [(k, v) for k, v in info if v], "head": head,
            "rows": rows, "summary": summ, "topics": topics, "note": h["note"], "result": s,
            "highlight": (duration_text(s["focus_seconds"]), f"جلسات التركيز: {s['focus_sessions']}"),
            "widths": [5, 12, 26, 15, 11, 11, 9, 9, 11]}


# ------------------------------------------------------------------ Excel

ACCENT, ACCENT_DARK, SOFT, STRIPE, GRID, INK, MUTED, SECOND, BREAK_BG = (
    "164E3B", "0E3829", "EAF3EE", "F7F9F8", "C9D6CE", "1F1D1A", "6E675D", "A8721F", "FBF4E8")
# a new PDF takes the colours of the logo it carries; without one it keeps these
PDF_PALETTE = branding.Palette(primary=ACCENT, secondary=SECOND, dark=ACCENT_DARK, soft=SOFT, stripe=STRIPE)
_NUM_RE = re.compile(r"^\d+(\.\d+)?$")


def _xl(value):
    if isinstance(value, str) and _NUM_RE.match(value):
        return float(value) if "." in value else int(value)
    return value


def to_excel(payload: dict, logo: bytes | None = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    from exporters import _logo_image

    rep = report(payload)
    ncol = len(rep["head"])
    wb = Workbook()
    ws = wb.active
    ws.title = "سجل المذاكرة"
    ws.sheet_view.rightToLeft = True
    ws.sheet_view.showGridLines = False
    ps = ws.page_setup
    ps.orientation, ps.paperSize, ps.fitToWidth, ps.fitToHeight = "portrait", ws.PAPERSIZE_A4, 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.oddFooter.center.text = "صفحة &P من &N"
    for i, w in enumerate(rep["widths"], 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    thin = Side(style="thin", color=GRID)
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    dark = Side(style="thin", color=ACCENT_DARK)
    dark_box = Border(left=dark, right=dark, top=dark, bottom=dark)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True, readingOrder=2)
    right = Alignment(horizontal="right", vertical="center", wrap_text=True, readingOrder=2)
    fill = lambda c: PatternFill("solid", fgColor=c)
    F = lambda size=11, bold=False, color=INK, italic=False: Font(name="Arial", size=size, bold=bold, color=color, italic=italic)

    def band(r, label, color=ACCENT_DARK):
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
        c = ws.cell(r, 1, label)
        c.font, c.fill, c.alignment = F(12, True, "FFFFFF"), fill(color), center
        ws.row_dimensions[r].height = 22

    r = 1
    if logo:
        buf, _, h = _logo_image(logo, 64, 220)
        ws.add_image(XLImage(buf), "A1")
        ws.row_dimensions[1].height = h * 0.78 + 8
        r = 2
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
    c = ws.cell(r, 1, rep["title"])
    c.font, c.alignment = F(17, True, ACCENT), center
    ws.row_dimensions[r].height = 32
    r += 1
    half = ncol // 2
    for k in range(0, len(rep["info"]), 2):
        for j, (label, value) in enumerate(rep["info"][k:k + 2]):
            start = 1 + j * half
            end = half if j == 0 else ncol
            ws.merge_cells(start_row=r, start_column=start, end_row=r, end_column=end)
            ws.cell(r, start, f"{label}: {value}").font = F(10.5)
            ws.cell(r, start).alignment = right
            for col in range(start, end + 1):
                ws.cell(r, col).fill, ws.cell(r, col).border = fill(STRIPE), box
        ws.row_dimensions[r].height = 20
        r += 1
    r += 1

    head_row = r
    for col, label in enumerate(rep["head"], 1):
        cell = ws.cell(r, col, label)
        cell.font, cell.fill, cell.alignment, cell.border = F(11, True, "FFFFFF"), fill(ACCENT), center, dark_box
    ws.row_dimensions[r].height = 24
    r += 1
    for n, row in enumerate(rep["rows"]):
        for col, value in enumerate(row["cells"], 1):
            cell = ws.cell(r, col, _xl(value) if col in (1, 5, 6) else value)
            cell.border = box
            cell.alignment = right if col == 3 else center
            color = SECOND if row["break"] and col == 4 else (MUTED if row["break"] or row["partial"] else INK)
            cell.font = F(10.5, col == 3 and not row["break"], color, italic=row["partial"] and col == 9)
            cell.fill = fill(BREAK_BG if row["break"] else (STRIPE if n % 2 else "FFFFFF"))
        ws.row_dimensions[r].height = 21
        r += 1
    ws.print_title_rows = f"{head_row}:{head_row}"
    ws.auto_filter.ref = f"A{head_row}:{get_column_letter(ncol)}{r - 1}"

    r += 1
    band(r, "الملخص")
    r += 1
    for label, value in rep["summary"]:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
        ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=ncol)
        a, b = ws.cell(r, 1, label), ws.cell(r, 4, value)
        a.font, a.fill, a.alignment = F(10.5, True, ACCENT), fill(SOFT), right
        b.font, b.alignment = F(11, label == "إجمالي وقت التركيز"), right
        for col in range(1, ncol + 1):
            ws.cell(r, col).border = box
        ws.row_dimensions[r].height = 21
        r += 1

    if rep["topics"]:
        r += 1
        band(r, "وقت التركيز حسب الموضوع")
        r += 1
        spans = [(1, 3), (4, 5), (6, 7), (8, 9)]
        for col, label in zip(spans, ["الموضوع", "جلسات التركيز", "الدقائق", "النسبة"]):
            ws.merge_cells(start_row=r, start_column=col[0], end_row=r, end_column=col[1])
            ws.cell(r, col[0], label).font = F(10.5, True, ACCENT)
            for cc in range(col[0], col[1] + 1):
                ws.cell(r, cc).fill, ws.cell(r, cc).border, ws.cell(r, cc).alignment = fill(SOFT), box, center
        r += 1
        for t in rep["topics"]:
            for (a, b), value in zip(spans, t):
                ws.merge_cells(start_row=r, start_column=a, end_row=r, end_column=b)
                is_pct = value.endswith("%")
                cell = ws.cell(r, a, int(value[:-1]) if is_pct else (_xl(value) if a > 1 else value))
                if is_pct:
                    cell.number_format = 'General"%"'
                cell.font, cell.alignment = F(10.5, a == 1), right if a == 1 else center
                for cc in range(a, b + 1):
                    ws.cell(r, cc).border = box
            ws.row_dimensions[r].height = 20
            r += 1
    if rep["note"]:
        r += 1
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
        c = ws.cell(r, 1, "ملاحظات: " + rep["note"])
        c.font, c.alignment = F(10, False, INK), right
        ws.row_dimensions[r].height = 30
    r += 2
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
    c = ws.cell(r, 1, "المدة الفعلية تُحسب من وقت العدّ الفعلي دون فترات الإيقاف المؤقت. الجلسة «المُختصرة» جلسة تُخطّيت قبل انتهائها.")
    c.font, c.alignment = F(9, False, MUTED), right
    ws.row_dimensions[r].height = 26
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ------------------------------------------------------------------ PDF

def to_pdf(payload: dict, logo: bytes | None = None) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from exporters import _logo_image, _register_fonts, _wrap, ar

    rep = report(payload)
    _register_fonts()
    pal = branding.logo_palette(logo, PDF_PALETTE)
    ACCENT, ACCENT_DARK, SOFT, STRIPE, SECOND = pal.primary, pal.dark, pal.soft, pal.stripe, pal.secondary
    page_w, _ = A4
    margin = 14 * mm
    width = page_w - 2 * margin
    hx = lambda c: colors.HexColor("#" + c)
    buf = io.BytesIO()

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(hx(GRID))
        canvas.line(margin, 11 * mm, page_w - margin, 11 * mm)
        canvas.setFont("Amiri", 9)
        canvas.setFillColor(hx(MUTED))
        canvas.drawCentredString(page_w / 2, 6.5 * mm, ar(f"صفحة {doc.page}"))
        canvas.drawRightString(page_w - margin, 6.5 * mm, ar(rep["title"]))
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=12 * mm,
                            bottomMargin=16 * mm, title=rep["title"], author=rep["header"]["name"] or "")

    def para(value, font="Amiri", size=10.5, align=1, color=INK, w=None):
        st = ParagraphStyle(f"p{font}{size}{align}{color}", fontName=font, fontSize=size, leading=size * 1.5,
                            alignment=align, textColor=hx(color))
        if w:
            return Paragraph("<br/>".join(escape(x) for x in _wrap(str(value), font, size, w).split("\n")), st)
        return Paragraph(escape(ar(str(value))), st)

    story = []
    title_cell = [para(rep["title"], "Amiri-Bold", 18, 2, ACCENT)]
    if rep["info"]:
        title_cell.append(para("  •  ".join(f"{k}: {v}" for k, v in rep["info"][:2]), "Amiri", 10.5, 2, MUTED, width * 0.7))
    if logo:
        lb, w, h = _logo_image(logo, 220, 600)
        sc = min(20 * mm / h, 48 * mm / w)
        top = Table([[Image(lb, width=w * sc, height=h * sc), title_cell]], colWidths=[width * 0.28, width * 0.72])
    else:
        top = Table([[title_cell]], colWidths=[width])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 0), (-1, 0), 1.6, hx(ACCENT)),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    story += [top, Spacer(1, 4 * mm)]
    info = rep["info"][2:]
    if info:
        row = [para(f"{k}: {v}", "Amiri", 10, 2, INK, width / 2 - 14) for k, v in info[:2]]
        row += [""] * (2 - len(row))
        t = Table([list(reversed(row))], colWidths=[width / 2] * 2)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), hx(STRIPE)), ("BOX", (0, 0), (-1, -1), 0.6, hx(GRID)),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        story += [t, Spacer(1, 4 * mm)]

    big, label = rep["highlight"]
    band = Table([[para(label, "Amiri-Bold", 14, 1, SECOND), para(big, "Amiri-Bold", 22, 1, ACCENT),
                   para("إجمالي وقت التركيز", "Amiri-Bold", 12, 1, INK)]], colWidths=[width / 3] * 3, rowHeights=[16 * mm])
    band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), hx(SOFT)), ("BOX", (0, 0), (-1, -1), 0.8, hx(ACCENT)),
                              ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEAFTER", (0, 0), (1, 0), 0.6, hx(GRID))]))
    story += [band, Spacer(1, 5 * mm)]

    total = sum(rep["widths"])
    col_w = [width * w / total for w in rep["widths"]]
    data = [list(reversed([para(h, "Amiri-Bold", 9.5, 1, "FFFFFF", cw - 6) for h, cw in zip(rep["head"], col_w)]))]
    styles = [("GRID", (0, 0), (-1, -1), 0.5, hx(GRID)), ("BACKGROUND", (0, 0), (-1, 0), hx(ACCENT)),
              ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
              ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
    for n, row in enumerate(rep["rows"], 1):
        cells = []
        for j, (value, cw) in enumerate(zip(row["cells"], col_w)):
            color = SECOND if row["break"] and j == 3 else (MUTED if row["break"] or row["partial"] else INK)
            cells.append(para(value, "Amiri-Bold" if j == 2 and not row["break"] else "Amiri", 9.5, 2 if j == 2 else 1, color, cw - 6))
        data.append(list(reversed(cells)))
        if row["break"]:
            styles.append(("BACKGROUND", (0, n), (-1, n), hx(BREAK_BG)))
        elif n % 2 == 0:
            styles.append(("BACKGROUND", (0, n), (-1, n), hx(STRIPE)))
    t = Table(data, colWidths=list(reversed(col_w)), repeatRows=1)
    t.setStyle(TableStyle(styles))
    story += [t, Spacer(1, 5 * mm)]

    srows = [[para(v, "Amiri", 11, 2, INK, width * 0.6 - 12), para(k, "Amiri-Bold", 11, 2, ACCENT, width * 0.4 - 12)]
             for k, v in rep["summary"]]
    st = Table([[para("الملخص", "Amiri-Bold", 12, 2, "FFFFFF"), ""]] + srows, colWidths=[width * 0.6, width * 0.4])
    st.setStyle(TableStyle([("SPAN", (0, 0), (-1, 0)), ("BACKGROUND", (0, 0), (-1, 0), hx(ACCENT_DARK)),
                            ("GRID", (0, 1), (-1, -1), 0.5, hx(GRID)), ("BACKGROUND", (1, 1), (1, -1), hx(SOFT)),
                            ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story += [KeepTogether([st]), Spacer(1, 5 * mm)]

    if rep["topics"]:
        tw = [width * 0.46, width * 0.18, width * 0.18, width * 0.18]
        head = [para(h, "Amiri-Bold", 10.5, 1, "FFFFFF") for h in ["الموضوع", "جلسات التركيز", "الدقائق", "النسبة"]]
        trows = [list(reversed(head))]
        for t_ in rep["topics"]:
            trows.append(list(reversed([para(t_[0], "Amiri-Bold", 10.5, 2, INK, tw[0] - 12)] +
                                       [para(v, "Amiri", 10.5, 1, INK) for v in t_[1:]])))
        tt = Table([[para("وقت التركيز حسب الموضوع", "Amiri-Bold", 12, 2, "FFFFFF"), "", "", ""]] + trows,
                   colWidths=list(reversed(tw)), repeatRows=2)
        tt.setStyle(TableStyle([("SPAN", (0, 0), (-1, 0)), ("BACKGROUND", (0, 0), (-1, 0), hx(ACCENT_DARK)),
                                ("BACKGROUND", (0, 1), (-1, 1), hx(ACCENT)), ("GRID", (0, 1), (-1, -1), 0.5, hx(GRID)),
                                ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        story += [tt, Spacer(1, 4 * mm)]
    if rep["note"]:
        story.append(para("ملاحظات: " + rep["note"], "Amiri", 10, 2, INK, width))
    story += [Spacer(1, 2 * mm), para("المدة الفعلية تُحسب من وقت العدّ الفعلي دون فترات الإيقاف المؤقت. الجلسة «المُختصرة» جلسة تُخطّيت قبل انتهائها.",
                                      "Amiri", 9, 2, MUTED, width)]
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
