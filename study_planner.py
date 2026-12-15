"""Exam timetable and study-task planner: validation, ordering (by date and time, or by priority), countdown
labels relative to the student's own "today", and Excel / PDF exports. Pure Python, no external services.

The page keeps the lists itself (static/js/planner_core.js holds the same ordering rules for instant display);
the server re-reads every item, drops what makes no sense and rebuilds the order before exporting.
"""
from __future__ import annotations

import io
import re
from datetime import date, timedelta
from xml.sax.saxutils import escape

import branding

MAX_ITEMS = 300
PRIORITY = {"high": "عاجل", "medium": "متوسط", "normal": "عادي"}
PRIORITY_RANK = {"high": 0, "medium": 1, "normal": 2}
EXAM_KINDS = ["نهائي", "فصلي", "قصير", "عملي", "شفهي", "مشروع"]
WEEKDAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]  # date.weekday() order
SOON_DAYS, NEAR_DAYS = 2, 7

_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,40}$")


class PlannerError(ValueError):
    pass


def text(value, limit: int = 120) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()[:limit]


def parse_date(value) -> date | None:
    m = _DATE_RE.match(str(value or "").strip())
    if not m:
        return None
    try:
        d = date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None
    return d if 2000 <= d.year <= 2100 else None


def parse_time(value) -> str:
    v = str(value or "").strip()
    return v if _TIME_RE.match(v) else ""


def weekday(d: date | None) -> str:
    return WEEKDAYS[d.weekday()] if d else ""


def hijri(d: date | None) -> str:
    if not d:
        return ""
    try:
        from hijridate import Gregorian
        h = Gregorian(d.year, d.month, d.day).to_hijri()
        return f"{h.day:02d}/{h.month:02d}/{h.year}هـ"
    except Exception:  # outside the supported range
        return ""


def days_text(n: int) -> str:
    """Arabic count of days: يوم / يومان / 3 أيام / 11 يومًا."""
    return "يوم" if n == 1 else "يومان" if n == 2 else f"{n} أيام" if 3 <= n <= 10 else f"{n} يومًا"


def rel_text(days: int | None, done: bool = False, kind: str = "exam") -> str:
    """What the countdown column says: اليوم / غدًا / بعد 3 أيام / انتهى / متأخرة يومين."""
    if done:
        return "أُنجزت"
    if days is None:
        return "—"
    if days < 0:
        if kind == "exam":
            return "انتهى"
        n = -days
        return "متأخرة يومًا" if n == 1 else "متأخرة يومين" if n == 2 else f"متأخرة {days_text(n)}"
    if days == 0:
        return "اليوم"
    if days == 1:
        return "غدًا"
    if days == 2:
        return "بعد يومين"
    return f"بعد {days_text(days)}"


def _id(value, prefix: str, n: int, seen: set) -> str:
    v = str(value or "")
    v = v if _ID_RE.match(v) and v not in seen else f"{prefix}{n}"
    seen.add(v)
    return v


def _priority(value) -> str:
    return value if value in PRIORITY else "normal"


def clean_exams(data) -> list[dict]:
    out, seen = [], set()
    for e in (data if isinstance(data, list) else [])[:MAX_ITEMS]:
        if not isinstance(e, dict):
            continue
        subject, title = text(e.get("subject"), 80), text(e.get("title"), 160)
        d = parse_date(e.get("date"))
        if not (subject or title) or not d:
            continue
        out.append({"id": _id(e.get("id"), "x", len(out) + 1, seen), "subject": subject, "title": title, "date": d.isoformat(),
                    "time": parse_time(e.get("time")), "place": text(e.get("place"), 60), "kind": text(e.get("kind"), 30),
                    "priority": _priority(e.get("priority"))})
    return out


def clean_tasks(data) -> list[dict]:
    out, seen = [], set()
    for t in (data if isinstance(data, list) else [])[:MAX_ITEMS]:
        if not isinstance(t, dict):
            continue
        title = text(t.get("title"), 160)
        if not title:
            continue
        d = parse_date(t.get("due"))
        out.append({"id": _id(t.get("id"), "t", len(out) + 1, seen), "title": title, "subject": text(t.get("subject"), 80),
                    "due": d.isoformat() if d else "", "priority": _priority(t.get("priority")), "done": t.get("done") is True})
    return out


def today_of(payload: dict) -> date:
    """The student's own date (sent by the browser), so 'today' matches their clock; the server's otherwise."""
    d = parse_date(payload.get("today"))
    return d if d and abs((d - date.today()).days) <= 2 else date.today()


def exam_state(days: int) -> str:
    return "past" if days < 0 else "soon" if days <= SOON_DAYS else "near" if days <= NEAR_DAYS else "later"


def order_exams(exams: list[dict], today: date) -> list[dict]:
    out = []
    for e in exams:
        d = parse_date(e["date"])
        days = (d - today).days
        out.append({**e, "day": weekday(d), "hijri": hijri(d), "days": days, "rel": rel_text(days), "state": exam_state(days)})
    # upcoming first in date/time order (an exam with no time sorts last that day), then the finished ones,
    # most recent first
    upcoming = sorted((x for x in out if x["days"] >= 0),
                      key=lambda x: (x["date"], x["time"] or "99:99", PRIORITY_RANK[x["priority"]], x["subject"], x["title"]))
    past = sorted((x for x in out if x["days"] < 0), key=lambda x: (x["date"], x["time"] or "99:99"), reverse=True)
    return upcoming + past


def order_tasks(tasks: list[dict], today: date, by: str = "due") -> list[dict]:
    out = []
    for t in tasks:
        d = parse_date(t["due"])
        days = (d - today).days if d else None
        overdue = not t["done"] and days is not None and days < 0
        out.append({**t, "day": weekday(d), "days": days, "overdue": overdue, "rel": rel_text(days, t["done"], "task")})
    far = 10 ** 6

    def key(t):
        due = t["days"] if t["days"] is not None else far
        rank = PRIORITY_RANK[t["priority"]]
        return (t["done"], rank, due, t["title"]) if by == "priority" else (t["done"], due, rank, t["title"])
    out.sort(key=key)
    return out


def summarize(exams: list[dict], tasks: list[dict]) -> dict:
    upcoming = [e for e in exams if e["days"] >= 0]
    open_tasks = [t for t in tasks if not t["done"]]
    subjects: dict[str, dict] = {}
    for e in upcoming:
        subjects.setdefault(e["subject"] or "بدون مادة", {"subject": e["subject"] or "بدون مادة", "exams": 0, "tasks": 0})["exams"] += 1
    for t in open_tasks:
        subjects.setdefault(t["subject"] or "بدون مادة", {"subject": t["subject"] or "بدون مادة", "exams": 0, "tasks": 0})["tasks"] += 1
    nxt = upcoming[0] if upcoming else None
    return {"exams": len(exams), "exams_upcoming": len(upcoming), "exams_week": sum(e["days"] <= NEAR_DAYS for e in upcoming),
            "next_exam": {k: nxt[k] for k in ("subject", "title", "date", "day", "time", "days", "rel")} if nxt else None,
            "tasks": len(tasks), "tasks_open": len(open_tasks), "tasks_done": len(tasks) - len(open_tasks),
            "tasks_overdue": sum(t["overdue"] for t in tasks), "tasks_week": sum(t["days"] is not None and 0 <= t["days"] <= NEAR_DAYS for t in open_tasks),
            "subjects": sorted(subjects.values(), key=lambda s: (-(s["exams"] + s["tasks"]), s["subject"]))}


def options(payload: dict) -> dict:
    o = payload.get("options") if isinstance(payload.get("options"), dict) else {}
    return {"include": o.get("include") if o.get("include") in ("both", "exams", "tasks") else "both",
            "task_order": "priority" if o.get("task_order") == "priority" else "due",
            "hide_past": bool(o.get("hide_past")), "hide_done": bool(o.get("hide_done"))}


def plan(payload: dict) -> dict:
    today = today_of(payload)
    opt = options(payload)
    exams = order_exams(clean_exams(payload.get("exams")), today)
    tasks = order_tasks(clean_tasks(payload.get("tasks")), today, opt["task_order"])
    return {"today": today.isoformat(), "today_day": weekday(today), "exams": exams, "tasks": tasks,
            "summary": summarize(exams, tasks), "options": opt}


# ------------------------------------------------------------------ report model

def _header(payload: dict) -> dict:
    h = payload.get("header") if isinstance(payload.get("header"), dict) else {}
    return {k: text(h.get(k), 150) for k in ("title", "name", "organization", "term")}


def report(payload: dict) -> dict:
    res = plan(payload)
    opt, h, s = res["options"], _header(payload), res["summary"]
    exams = [e for e in res["exams"] if not (opt["hide_past"] and e["days"] < 0)] if opt["include"] != "tasks" else []
    tasks = [t for t in res["tasks"] if not (opt["hide_done"] and t["done"])] if opt["include"] != "exams" else []
    if not exams and not tasks:
        raise PlannerError("لا يوجد ما يُصدَّر: أضف اختبارًا (بمادته وتاريخه) أو مهمة واحدة على الأقل، أو غيّر خيارات التصدير.")
    info = [("الاسم", h["name"]), ("الجهة", h["organization"]), ("الفصل / الفترة", h["term"]),
            ("تاريخ الإصدار", f"{res['today_day']} {res['today']}")]
    nxt = s["next_exam"]
    stats = [("اختبارات قادمة", str(s["exams_upcoming"])), ("خلال 7 أيام", str(s["exams_week"])),
             ("مهام متبقية", str(s["tasks_open"])), ("متأخرة", str(s["tasks_overdue"]))]
    title = h["title"] or ("جدول الاختبارات والمهام الدراسية" if exams and tasks else "جدول الاختبارات" if exams else "قائمة المهام الدراسية")
    return {"title": title, "header": h, "info": [(k, v) for k, v in info if v], "exams": exams, "tasks": tasks, "summary": s,
            "stats": stats, "next": f"أقرب اختبار: {nxt['subject'] or nxt['title']} — {nxt['day']} {nxt['date']} ({nxt['rel']})" if nxt else "",
            "options": opt, "today": res["today"]}


EXAM_HEAD = ["#", "المادة", "الاختبار / المحتوى", "اليوم", "التاريخ", "التاريخ الهجري", "الوقت", "القاعة / النوع", "الأولوية", "المتبقي"]
TASK_HEAD = ["#", "المهمة", "المادة", "تاريخ الاستحقاق", "اليوم", "الأولوية", "الحالة", "المتبقي"]


def place_text(e: dict) -> str:
    return " — ".join(x for x in (e["place"], e["kind"]) if x) or "—"


# ------------------------------------------------------------------ Excel

ACCENT, ACCENT_DARK, SOFT, STRIPE, GRID, INK, MUTED = "164E3B", "0E3829", "EAF3EE", "F7F9F8", "C9D6CE", "1F1D1A", "8A8378"
SECOND, THIRD = "A8721F", "B4533A"
# a new PDF takes the colours of the logo it carries; without one it keeps these
PDF_PALETTE = branding.Palette(primary=ACCENT, secondary=SECOND, dark=ACCENT_DARK, soft=SOFT, stripe=STRIPE)
SOON_BG, NEAR_BG, DONE_BG = "F9E9E4", "FBF4E8", "F1F4F2"
PRIORITY_COLOR = {"high": THIRD, "medium": SECOND, "normal": "5D6B63"}


def to_excel(payload: dict, logo: bytes | None = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    from exporters import _logo_image

    rep = report(payload)
    wb = Workbook()
    thin = Side(style="thin", color=GRID)
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    dark = Side(style="thin", color=ACCENT_DARK)
    dark_box = Border(left=dark, right=dark, top=dark, bottom=dark)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True, readingOrder=2)
    right = Alignment(horizontal="right", vertical="center", wrap_text=True, readingOrder=2)
    fill = lambda c: PatternFill("solid", fgColor=c)
    F = lambda size=11, bold=False, color=INK, strike=False: Font(name="Arial", size=size, bold=bold, color=color, strike=strike)

    def sheet(ws, title, head, widths, rows):
        """rows: list of (cells, style dict). Returns nothing; lays out header, table and print setup."""
        ncol = len(head)
        ws.sheet_view.rightToLeft = True
        ws.sheet_view.showGridLines = False
        ps = ws.page_setup
        ps.orientation, ps.paperSize, ps.fitToWidth, ps.fitToHeight = "landscape", ws.PAPERSIZE_A4, 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_options.horizontalCentered = True
        ws.oddFooter.center.text = "صفحة &P من &N"
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        r = 1
        if logo:
            buf, _, h = _logo_image(logo, 64, 220)
            ws.add_image(XLImage(buf), "A1")
            ws.row_dimensions[1].height = h * 0.78 + 8
            r = 2
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
        c = ws.cell(r, 1, title)
        c.font, c.alignment = F(16, True, ACCENT), center
        ws.row_dimensions[r].height = 30
        r += 1
        info = rep["info"] + ([("", rep["next"])] if rep["next"] and head is EXAM_HEAD else [])
        half = ncol // 2
        for k in range(0, len(info), 2):
            for j, (label, value) in enumerate(info[k:k + 2]):
                start = 1 + j * half
                end = half if j == 0 else ncol
                ws.merge_cells(start_row=r, start_column=start, end_row=r, end_column=end)
                cell = ws.cell(r, start, f"{label}: {value}" if label else value)
                cell.font, cell.alignment = F(10.5, not label, ACCENT if not label else INK), right
                for col in range(start, end + 1):
                    ws.cell(r, col).fill, ws.cell(r, col).border = fill(STRIPE), box
            ws.row_dimensions[r].height = 20
            r += 1
        r += 1
        head_row = r
        for col, label in enumerate(head, 1):
            cell = ws.cell(r, col, label)
            cell.font, cell.fill, cell.alignment, cell.border = F(11, True, "FFFFFF"), fill(ACCENT), center, dark_box
        ws.row_dimensions[r].height = 26
        r += 1
        for n, (cells, st) in enumerate(rows):
            for col, value in enumerate(cells, 1):
                cell = ws.cell(r, col, value)
                cell.border = box
                cell.alignment = right if col in st.get("right", ()) else center
                if isinstance(value, date):
                    cell.number_format = "yyyy-mm-dd"
                color = st.get("colors", {}).get(col, st.get("color", INK))
                cell.font = F(10.5, col in st.get("bold", ()), color, st.get("strike", False) and col == 2)
                cell.fill = fill(st.get("bg") or (STRIPE if n % 2 else "FFFFFF"))
            ws.row_dimensions[r].height = 22
            r += 1
        ws.freeze_panes = ws.cell(head_row + 1, 1)
        ws.print_title_rows = f"{head_row}:{head_row}"
        if rows:
            ws.auto_filter.ref = f"A{head_row}:{get_column_letter(ncol)}{r - 1}"
        return r

    ws = wb.active
    first = True
    if rep["exams"]:
        ws.title = "جدول الاختبارات"
        rows = []
        for i, e in enumerate(rep["exams"], 1):
            d = parse_date(e["date"])
            st = {"right": (2, 3), "bold": (2,), "colors": {9: PRIORITY_COLOR[e["priority"]], 10: THIRD if e["state"] == "soon" else INK}}
            if e["state"] == "past":
                st.update(color=MUTED, colors={}, bg=DONE_BG)
            elif e["state"] == "soon":
                st["bg"] = SOON_BG
            elif e["state"] == "near":
                st["bg"] = NEAR_BG
            rows.append(([i, e["subject"] or "—", e["title"] or "—", e["day"], d, e["hijri"] or "—", e["time"] or "—",
                          place_text(e), PRIORITY[e["priority"]], e["rel"]], st))
        r = sheet(ws, rep["title"] if not rep["tasks"] else "جدول الاختبارات", EXAM_HEAD, [5, 18, 34, 11, 13, 15, 9, 20, 10, 13], rows)
        ws.merge_cells(start_row=r + 1, start_column=1, end_row=r + 1, end_column=len(EXAM_HEAD))
        c = ws.cell(r + 1, 1, "مرتبة حسب التاريخ والوقت؛ تظهر المنتهية في آخر الجدول. تلوين الصف: أحمر فاتح خلال يومين، وأصفر فاتح خلال أسبوع.")
        c.font, c.alignment = F(9, False, MUTED), right
        first = False
    if rep["tasks"]:
        ws2 = ws if first else wb.create_sheet()
        ws2.title = "المهام الدراسية"
        rows = []
        for i, t in enumerate(rep["tasks"], 1):
            d = parse_date(t["due"])
            st = {"right": (2,), "bold": (2,), "colors": {6: PRIORITY_COLOR[t["priority"]], 7: ACCENT if t["done"] else INK,
                                                         8: THIRD if t["overdue"] else INK}}
            if t["done"]:
                st.update(color=MUTED, colors={7: ACCENT}, bg=DONE_BG, strike=True)
            elif t["overdue"]:
                st["bg"] = SOON_BG
            rows.append(([i, t["title"], t["subject"] or "—", d or "—", t["day"] or "—", PRIORITY[t["priority"]],
                          "مكتملة" if t["done"] else "قيد التنفيذ", t["rel"]], st))
        order = "الأولوية ثم تاريخ الاستحقاق" if rep["options"]["task_order"] == "priority" else "تاريخ الاستحقاق ثم الأولوية"
        r = sheet(ws2, rep["title"] if not rep["exams"] else "قائمة المهام الدراسية", TASK_HEAD, [5, 40, 18, 15, 11, 10, 13, 16], rows)
        ws2.merge_cells(start_row=r + 1, start_column=1, end_row=r + 1, end_column=len(TASK_HEAD))
        c = ws2.cell(r + 1, 1, f"مرتبة حسب {order}، والمكتملة في آخر القائمة. المتبقية: {rep['summary']['tasks_open']}، المتأخرة: {rep['summary']['tasks_overdue']}.")
        c.font, c.alignment = F(9, False, MUTED), right
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ------------------------------------------------------------------ PDF

def to_pdf(payload: dict, logo: bytes | None = None) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import CondPageBreak, Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from exporters import _logo_image, _register_fonts, _wrap, ar

    rep = report(payload)
    _register_fonts()
    pal = branding.logo_palette(logo, PDF_PALETTE)
    ACCENT, ACCENT_DARK, SOFT, STRIPE, SECOND = pal.primary, pal.dark, pal.soft, pal.stripe, pal.secondary
    page_w, page_h = landscape(A4)
    margin = 12 * mm
    width = page_w - 2 * margin
    hx = lambda c: colors.HexColor("#" + c)
    buf = io.BytesIO()

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(hx(GRID))
        canvas.line(margin, 10 * mm, page_w - margin, 10 * mm)
        canvas.setFont("Amiri", 9)
        canvas.setFillColor(hx(MUTED))
        canvas.drawCentredString(page_w / 2, 5.5 * mm, ar(f"صفحة {doc.page}"))
        canvas.drawRightString(page_w - margin, 5.5 * mm, ar(rep["title"]))
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=margin, rightMargin=margin, topMargin=10 * mm,
                            bottomMargin=14 * mm, title=rep["title"], author=rep["header"]["name"] or "")

    def para(value, font="Amiri", size=10, align=1, color=INK, w=None, strike=False):
        st = ParagraphStyle(f"p{font}{size}{align}{color}", fontName=font, fontSize=size, leading=size * 1.45,
                            alignment=align, textColor=hx(color))
        body = "<br/>".join(escape(x) for x in _wrap(str(value), font, size, w).split("\n")) if w else escape(ar(str(value)))
        return Paragraph(f"<strike>{body}</strike>" if strike else body, st)

    story = []
    title_cell = [para(rep["title"], "Amiri-Bold", 18, 2, ACCENT)]
    if rep["info"]:
        title_cell.append(para("  •  ".join(f"{k}: {v}" for k, v in rep["info"]), "Amiri", 10.5, 2, MUTED, width * 0.72))
    if logo:
        lb, w, h = _logo_image(logo, 220, 600)
        sc = min(18 * mm / h, 46 * mm / w)
        top = Table([[Image(lb, width=w * sc, height=h * sc), title_cell]], colWidths=[width * 0.22, width * 0.78])
    else:
        top = Table([[title_cell]], colWidths=[width])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 0), (-1, 0), 1.6, hx(ACCENT)),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    story += [top, Spacer(1, 3.5 * mm)]

    # counters band: next exam on the right, then the four counts
    cells = [[para(v, "Amiri-Bold", 17, 1, ACCENT), para(k, "Amiri", 9.5, 2, MUTED)] for k, v in rep["stats"]]
    nxt = para(rep["next"] or "لا اختبارات قادمة", "Amiri-Bold", 11, 2, SECOND if rep["next"] else MUTED, width * 0.4 - 16)
    band = Table([[Table([c], colWidths=[width * 0.15 * 0.36, width * 0.15 * 0.64]) for c in reversed(cells)] + [nxt]],
                 colWidths=[width * 0.15] * 4 + [width * 0.4], rowHeights=[13 * mm])
    band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), hx(SOFT)), ("BOX", (0, 0), (-1, -1), 0.8, hx(ACCENT)),
                              ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEAFTER", (0, 0), (3, 0), 0.6, hx(GRID))]))
    story += [band, Spacer(1, 5 * mm)]

    def section(label, count):
        t = Table([[para(f"{label} ({count})", "Amiri-Bold", 13, 2, "FFFFFF")]], colWidths=[width])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), hx(ACCENT_DARK)), ("TOPPADDING", (0, 0), (-1, -1), 3),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        return t

    def grid(head, widths, rows):
        total = sum(widths)
        col_w = [width * w / total for w in widths]
        data = [list(reversed([para(h, "Amiri-Bold", 10, 1, "FFFFFF", cw - 6) for h, cw in zip(head, col_w)]))]
        styles = [("GRID", (0, 0), (-1, -1), 0.5, hx(GRID)), ("BACKGROUND", (0, 0), (-1, 0), hx(ACCENT)),
                  ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                  ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
        for n, (values, st) in enumerate(rows, 1):
            row = []
            for j, (v, cw) in enumerate(zip(values, col_w)):
                color = st.get("colors", {}).get(j, st.get("color", INK))
                row.append(para(v, "Amiri-Bold" if j in st.get("bold", ()) else "Amiri", 10, 2 if j in st.get("right", ()) else 1,
                                color, cw - 6, strike=st.get("strike") and j == 1))
            data.append(list(reversed(row)))
            bg = st.get("bg") or (STRIPE if n % 2 == 0 else None)
            if bg:
                styles.append(("BACKGROUND", (0, n), (-1, n), hx(bg)))
        t = Table(data, colWidths=list(reversed(col_w)), repeatRows=1)
        t.setStyle(TableStyle(styles))
        return t

    if rep["exams"]:
        rows = []
        for i, e in enumerate(rep["exams"], 1):
            st = {"right": (1, 2), "bold": (1,), "colors": {7: PRIORITY_COLOR[e["priority"]], 8: THIRD if e["state"] == "soon" else INK}}
            if e["state"] == "past":
                st.update(color=MUTED, colors={}, bg=DONE_BG)
            elif e["state"] in ("soon", "near"):
                st["bg"] = SOON_BG if e["state"] == "soon" else NEAR_BG
            date_cell = e["date"] + (f"\n{e['hijri']}" if e["hijri"] else "")
            rows.append(([str(i), e["subject"] or "—", e["title"] or "—", e["day"], date_cell, e["time"] or "—", place_text(e),
                          PRIORITY[e["priority"]], e["rel"], ""], st))
        story += [section("جدول الاختبارات", len(rep["exams"])), Spacer(1, 1.5 * mm),
                  grid(["#", "المادة", "الاختبار / المحتوى", "اليوم", "التاريخ", "الوقت", "القاعة / النوع", "الأولوية", "المتبقي", "ملاحظات"],
                       [4, 15, 28, 9, 14, 7, 15, 8, 10, 18], rows), Spacer(1, 2 * mm),
                  para("الصفوف الملوّنة: أحمر فاتح لاختبار خلال يومين، وأصفر فاتح خلال أسبوع؛ والمنتهية باللون الباهت في آخر الجدول.",
                       "Amiri", 8.5, 2, MUTED, width), Spacer(1, 5 * mm)]
    if rep["tasks"]:
        rows = []
        for i, t in enumerate(rep["tasks"], 1):
            st = {"right": (1,), "bold": (1,), "colors": {5: PRIORITY_COLOR[t["priority"]], 7: THIRD if t["overdue"] else INK}}
            if t["done"]:
                st.update(color=MUTED, colors={6: ACCENT}, bg=DONE_BG, strike=True)
            elif t["overdue"]:
                st["bg"] = SOON_BG
            rows.append(([str(i), t["title"], t["subject"] or "—", t["due"] or "—", t["day"] or "—", PRIORITY[t["priority"]],
                          "مكتملة" if t["done"] else "قيد التنفيذ", t["rel"], ""], st))
        if rep["exams"]:
            story.append(CondPageBreak(45 * mm))
        order = "الأولوية" if rep["options"]["task_order"] == "priority" else "تاريخ الاستحقاق"
        story += [section("المهام الدراسية", len(rep["tasks"])), Spacer(1, 1.5 * mm),
                  grid(["#", "المهمة", "المادة", "الاستحقاق", "اليوم", "الأولوية", "الحالة", "المتبقي", "ملاحظات"],
                       [4, 34, 15, 12, 9, 8, 10, 12, 18], rows), Spacer(1, 2 * mm),
                  para(f"مرتبة حسب {order}، والمكتملة في آخر القائمة. المتبقية: {rep['summary']['tasks_open']} • المتأخرة: {rep['summary']['tasks_overdue']} • المكتملة: {rep['summary']['tasks_done']}.",
                       "Amiri", 8.5, 2, MUTED, width)]
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
