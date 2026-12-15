"""Grade and GPA calculator: subject totals and percentages, semester and cumulative GPA (out of 4 or 5),
and Excel / PDF reports. Pure Python, no external services.

The same rules live in static/js/grade_core.js for instant results while typing; the server recomputes
everything from the raw inputs before exporting, so a report never trusts numbers sent by the page.
"""
from __future__ import annotations

import io
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from xml.sax.saxutils import escape

import branding

MAX_ROWS = 60
MAX_PARTS = 8
MAX_HOURS = 30

# Letter grades used by Saudi universities (minimum percentage, Arabic name, points out of 5, out of 4)
LETTERS = [
    ("A+", 95, "ممتاز مرتفع", 5.0, 4.0),
    ("A", 90, "ممتاز", 4.75, 3.75),
    ("B+", 85, "جيد جدًا مرتفع", 4.5, 3.5),
    ("B", 80, "جيد جدًا", 4.0, 3.0),
    ("C+", 75, "جيد مرتفع", 3.5, 2.5),
    ("C", 70, "جيد", 3.0, 2.0),
    ("D+", 65, "مقبول مرتفع", 2.5, 1.5),
    ("D", 60, "مقبول", 2.0, 1.0),
    ("F", 0, "راسب", 1.0, 0.0),
]
LETTER = {code: {"min": m, "name": n, 5: p5, 4: p4} for code, m, n, p5, p4 in LETTERS}
# Overall standing for a GPA: (minimum, label) from the top
GPA_STANDING = {
    5: [(4.5, "ممتاز"), (3.75, "جيد جدًا"), (2.75, "جيد"), (2.0, "مقبول"), (0, "دون الحد الأدنى")],
    4: [(3.5, "ممتاز"), (2.75, "جيد جدًا"), (1.75, "جيد"), (1.0, "مقبول"), (0, "دون الحد الأدنى")],
}
TO_LATIN = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "0123456789" * 2 + ".")


class CalcError(ValueError):
    pass


def round2(x: float) -> float:
    """Round half up to 2 decimals (the way results are usually printed), not banker's rounding."""
    return float(Decimal(repr(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def num(value) -> float | None:
    """A number from user input: accepts Arabic digits and the Arabic decimal mark; blank -> None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value == value and abs(value) != float("inf") else None
    text = str(value).translate(TO_LATIN).replace(",", ".").strip()
    if not text or not re.fullmatch(r"-?\d+(\.\d+)?|-?\.\d+", text):
        return None
    return float(text)


def text(value, limit: int = 120) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def letter_for(percent: float) -> str:
    return next(code for code, m, *_ in LETTERS if percent >= m)


def describe(percent: float, pass_mark: float) -> str:
    """Arabic standing for a percentage in school-style reports."""
    if percent < pass_mark:
        return "راسب"
    for floor, label in ((90, "ممتاز"), (80, "جيد جدًا"), (70, "جيد")):
        if percent >= floor:
            return label
    return "مقبول"


def gpa_standing(gpa: float, scale: int) -> str:
    return next(label for floor, label in GPA_STANDING[scale] if gpa >= floor)


# ------------------------------------------------------------------ grades & percentages

def calc_grades(data: dict) -> dict:
    data = data if isinstance(data, dict) else {}
    pass_mark = num(data.get("pass_mark"))
    pass_mark = 50.0 if pass_mark is None else min(100.0, max(0.0, pass_mark))
    subjects = data.get("subjects") if isinstance(data.get("subjects"), list) else []
    out, total_e, total_m, problems = [], 0.0, 0.0, []
    for i, s in enumerate(subjects[:MAX_ROWS]):
        s = s if isinstance(s, dict) else {}
        name = text(s.get("name")) or f"المادة {i + 1}"
        parts_in = s.get("parts") if isinstance(s.get("parts"), list) else []
        parts, errors, earned, maximum, complete = [], [], 0.0, 0.0, True
        for j, p in enumerate(parts_in[:MAX_PARTS]):
            p = p if isinstance(p, dict) else {}
            e, m = num(p.get("earned")), num(p.get("max"))
            label = text(p.get("label"), 60)
            err = ""
            if m is not None and m <= 0:
                err = "الدرجة العظمى يجب أن تكون أكبر من صفر"
            elif e is not None and e < 0:
                err = "الدرجة لا تكون سالبة"
            elif e is not None and m is not None and e > m:
                err = "الدرجة المكتسبة أكبر من العظمى"
            if err:
                errors.append({"part": j, "message": err})
            if e is None or m is None or err:
                complete = False
            else:
                earned += e
                maximum += m
            parts.append({"label": label, "earned": e, "max": m})
        row = {"name": name, "parts": parts, "errors": errors, "complete": complete and maximum > 0,
               "earned": round2(earned), "max": round2(maximum)}
        if row["complete"]:
            pct = round2(earned / maximum * 100)
            row.update(percent=pct, grade=describe(pct, pass_mark), letter=letter_for(pct), passed=pct >= pass_mark)
            total_e += earned
            total_m += maximum
        else:
            row.update(percent=None, grade="", letter="", passed=None)
        if errors:
            problems.append(f"{name}: {errors[0]['message']}")
        out.append(row)
    done = [r for r in out if r["complete"]]
    summary = {"count": len(done), "rows": len(out), "earned": round2(total_e), "max": round2(total_m),
               "percent": None, "grade": "", "letter": "", "passed": sum(1 for r in done if r["passed"]),
               "failed": sum(1 for r in done if not r["passed"]), "best": "", "weakest": "", "pass_mark": pass_mark}
    if total_m > 0:
        pct = round2(total_e / total_m * 100)
        summary.update(percent=pct, grade=describe(pct, pass_mark), letter=letter_for(pct))
        best = max(done, key=lambda r: r["percent"])
        worst = min(done, key=lambda r: r["percent"])
        summary.update(best=best["name"], weakest=worst["name"] if len(done) > 1 else "")
    return {"subjects": out, "summary": summary, "problems": problems}


# ------------------------------------------------------------------ GPA

def calc_gpa(data: dict) -> dict:
    data = data if isinstance(data, dict) else {}
    scale = 4 if str(data.get("scale")) == "4" else 5
    courses = data.get("courses") if isinstance(data.get("courses"), list) else []
    out, problems = [], []
    hours = earned_hours = qp = 0.0
    for i, c in enumerate(courses[:MAX_ROWS]):
        c = c if isinstance(c, dict) else {}
        name = text(c.get("name")) or f"المقرر {i + 1}"
        h, pct = num(c.get("hours")), num(c.get("percent"))
        code = str(c.get("letter") or "").strip().upper()
        err = ""
        if h is not None and not 0 <= h <= MAX_HOURS:  # 0 hours = a non-credit course, simply not counted
            err = f"عدد الساعات بين 0 و{MAX_HOURS}"
        elif pct is not None and not 0 <= pct <= 100:
            err = "الدرجة بين 0 و100"
        if pct is not None and not err:
            code = letter_for(pct)
        if code not in LETTER:
            code = ""
        counted = bool(h and code and not err)
        row = {"name": name, "hours": h, "percent": pct, "letter": code, "error": err, "counted": counted,
               "grade": LETTER[code]["name"] if code else "", "points": LETTER[code][scale] if code else None,
               "quality": None}
        if counted:
            row["quality"] = round2(h * row["points"])
            hours += h
            qp += h * row["points"]
            if code != "F":
                earned_hours += h
        if err:
            problems.append(f"{name}: {err}")
        out.append(row)

    prev_gpa, prev_hours = num(data.get("prev_gpa")), num(data.get("prev_hours"))
    prev_ok = False
    if prev_gpa is not None or prev_hours is not None:
        if prev_gpa is None or prev_hours is None:
            problems.append("أدخل المعدل التراكمي السابق وعدد ساعاته معًا لحساب المعدل التراكمي الجديد")
        elif not 0 <= prev_gpa <= scale:
            problems.append(f"المعدل التراكمي السابق يجب أن يكون بين 0 و{scale}")
        elif not 0 <= prev_hours <= 400:
            problems.append("عدد الساعات السابقة غير صحيح")
        else:
            prev_ok = prev_hours > 0
    semester = round2(qp / hours) if hours else None
    cumulative = None
    total_hours = hours + (prev_hours if prev_ok else 0)
    if prev_ok and total_hours:
        cumulative = round2((prev_gpa * prev_hours + qp) / total_hours)
    elif semester is not None:
        cumulative = semester
    summary = {
        "scale": scale, "courses": sum(1 for r in out if r["counted"]), "hours": round2(hours),
        "earned_hours": round2(earned_hours), "quality_points": round2(qp), "semester_gpa": semester,
        "semester_standing": gpa_standing(semester, scale) if semester is not None else "",
        "prev_gpa": prev_gpa if prev_ok else None, "prev_hours": prev_hours if prev_ok else None,
        "cumulative_gpa": cumulative, "cumulative_standing": gpa_standing(cumulative, scale) if cumulative is not None else "",
        "total_hours": round2(total_hours), "total_earned_hours": round2(earned_hours + (prev_hours if prev_ok else 0)),
    }
    return {"courses": out, "summary": summary, "problems": problems}


def calculate(payload: dict) -> dict:
    mode = payload.get("mode")
    if mode == "grades":
        return {"mode": mode, **calc_grades(payload.get("grades"))}
    if mode == "gpa":
        return {"mode": mode, **calc_gpa(payload.get("gpa"))}
    raise CalcError("نوع الحساب غير معروف")


def scale_table(scale: int) -> list[dict]:
    return [{"letter": code, "min": m, "max": 100 if i == 0 else LETTERS[i - 1][1] - 0.01, "name": n,
             "points": (p5 if scale == 5 else p4)} for i, (code, m, n, p5, p4) in enumerate(LETTERS)]


# ------------------------------------------------------------------ report helpers

def fmt(x) -> str:
    """87.5 -> "87.5", 90.0 -> "90", None -> "—"."""
    if x is None:
        return "—"
    v = round2(x)
    return str(int(v)) if v.is_integer() else f"{v:.2f}".rstrip("0").rstrip(".")


def gpa_text(x) -> str:
    """GPAs are always printed with two decimals: 4.50."""
    return "—" if x is None else f"{round2(x):.2f}"


def _header(payload: dict) -> dict:
    h = payload.get("header") if isinstance(payload.get("header"), dict) else {}
    return {k: text(h.get(k), 150) for k in ("title", "student", "organization", "stage", "term", "author")}


def _info(h: dict) -> list[tuple[str, str]]:
    pairs = [("الاسم", h["student"]), ("الجهة", h["organization"]), ("الصف / التخصص", h["stage"]),
             ("الفصل الدراسي", h["term"]), ("إعداد", h["author"]), ("تاريخ الإصدار", date.today().strftime("%Y-%m-%d"))]
    return [(k, v) for k, v in pairs if v]


def report(payload: dict) -> dict:
    """Everything an export needs, recomputed from the raw inputs."""
    res = calculate(payload)
    h = _header(payload)
    if res["mode"] == "grades":
        s = res["summary"]
        if not s["count"]:
            raise CalcError("أدخل درجة مادة واحدة على الأقل (المكتسبة والعظمى) قبل التصدير.")
        multi = any(len([p for p in r["parts"] if p["label"] or p["earned"] is not None]) > 1 for r in res["subjects"])
        head = ["#", "المادة", "التفصيل", "الدرجة", "العظمى", "النسبة", "التقدير"] if multi else \
            ["#", "المادة", "الدرجة", "العظمى", "النسبة", "التقدير"]
        rows = []
        for i, r in enumerate(res["subjects"], 1):
            parts = " | ".join(f"{p['label'] or 'جزء'}: {fmt(p['earned'])}/{fmt(p['max'])}" for p in r["parts"]
                               if p["earned"] is not None or p["max"] is not None) if multi and len(r["parts"]) > 1 else None
            cells = [str(i), r["name"]] + ([parts or "—"] if multi else []) + \
                    [fmt(r["earned"]) if r["complete"] else "—", fmt(r["max"]) if r["complete"] else "—",
                     f"{fmt(r['percent'])}%" if r["complete"] else "غير مكتمل", r["grade"] or "—"]
            rows.append({"cells": cells, "fail": r["passed"] is False, "incomplete": not r["complete"]})
        summary = [("المجموع الكلي", f"{fmt(s['earned'])} من {fmt(s['max'])}"), ("النسبة المئوية", f"{fmt(s['percent'])}%"),
                   ("التقدير العام", s["grade"]), ("المواد المحتسبة", str(s["count"])),
                   ("الناجح فيها / الراسب", f"{s['passed']} / {s['failed']}"), ("درجة النجاح", f"{fmt(s['pass_mark'])}%")]
        if s["best"]:
            summary.append(("أعلى مادة", s["best"]))
        title = h["title"] or "كشف الدرجات والنسبة المئوية"
        highlight = (f"{fmt(s['percent'])}%", s["grade"])
        widths = [5, 30, 42, 11, 11, 12, 16] if multi else [5, 34, 12, 12, 13, 18]
    else:
        s = res["summary"]
        if not s["courses"]:
            raise CalcError("أدخل مقررًا واحدًا على الأقل بساعاته وتقديره قبل التصدير.")
        head = ["#", "المقرر", "الساعات", "الدرجة", "التقدير", "النقاط", "النقاط × الساعات"]
        rows = []
        for i, r in enumerate(res["courses"], 1):
            cells = [str(i), r["name"], fmt(r["hours"]) if r["hours"] else "—",
                     f"{fmt(r['percent'])}%" if r["percent"] is not None else "—",
                     f"{r['letter']} — {r['grade']}" if r["letter"] else "—",
                     fmt(r["points"]) if r["points"] is not None else "—", fmt(r["quality"]) if r["quality"] is not None else "—"]
            rows.append({"cells": cells, "fail": r["letter"] == "F", "incomplete": not r["counted"]})
        summary = [("المعدل الفصلي", f"{gpa_text(s['semester_gpa'])} من {s['scale']} ({s['semester_standing']})"),
                   ("ساعات الفصل", fmt(s["hours"])), ("الساعات المجتازة هذا الفصل", fmt(s["earned_hours"])),
                   ("مجموع النقاط", fmt(s["quality_points"]))]
        if s["prev_gpa"] is not None:
            summary += [("المعدل التراكمي السابق", f"{gpa_text(s['prev_gpa'])} ({fmt(s['prev_hours'])} ساعة)")]
        summary += [("المعدل التراكمي", f"{gpa_text(s['cumulative_gpa'])} من {s['scale']} ({s['cumulative_standing']})"),
                    ("إجمالي الساعات المحتسبة", fmt(s["total_hours"])), ("إجمالي الساعات المكتسبة", fmt(s["total_earned_hours"]))]
        title = h["title"] or f"كشف المعدل الفصلي والتراكمي (من {s['scale']})"
        highlight = (gpa_text(s["cumulative_gpa"]), s["cumulative_standing"])
        widths = [5, 34, 10, 11, 24, 10, 16]
    return {"mode": res["mode"], "header": h, "title": title, "info": _info(h), "head": head, "rows": rows,
            "summary": summary, "highlight": highlight, "widths": widths, "problems": res["problems"],
            "scale": res["summary"].get("scale"), "result": res}


# ------------------------------------------------------------------ Excel

_NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")


def _xl_value(value):
    """Numbers (and percentages) as real numbers so they can be summed and sorted in Excel."""
    if isinstance(value, str):
        raw = value[:-1] if value.endswith("%") else value
        if _NUM_RE.match(raw):
            return float(raw) if "." in raw else int(raw)
    return value


ACCENT, ACCENT_DARK, SOFT, STRIPE, GRID, INK, MUTED, FAIL, FAIL_BG, SECOND = (
    "164E3B", "0E3829", "EAF3EE", "F7F9F8", "C9D6CE", "1F1D1A", "6E675D", "A13D2D", "F8ECE8", "A8721F")
# a new PDF takes the colours of the logo it carries; without one it keeps these
PDF_PALETTE = branding.Palette(primary=ACCENT, secondary=SECOND, dark=ACCENT_DARK, soft=SOFT, stripe=STRIPE)


def to_excel(payload: dict, logo: bytes | None = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    from exporters import _logo_image

    rep = report(payload)
    ncol = len(rep["head"])
    last = get_column_letter(ncol)
    wb = Workbook()
    ws = wb.active
    ws.title = "الدرجات" if rep["mode"] == "grades" else "المعدل"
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
    center = Alignment(horizontal="center", vertical="center", wrap_text=True, readingOrder=2)
    right = Alignment(horizontal="right", vertical="center", wrap_text=True, readingOrder=2)
    fill = lambda c: PatternFill("solid", fgColor=c)
    F = lambda size=11, bold=False, color=INK: Font(name="Arial", size=size, bold=bold, color=color)

    r = 1
    if logo:
        buf, _, h = _logo_image(logo, 64, 220)
        img = XLImage(buf)
        ws.add_image(img, "A1")
        ws.row_dimensions[1].height = h * 0.78 + 8
        r = 2
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
    c = ws.cell(r, 1, rep["title"])
    c.font, c.alignment = F(17, True, ACCENT), center
    ws.row_dimensions[r].height = 32
    r += 1
    # identity block: label / value pairs, two per row
    info = rep["info"]
    half = max(1, ncol // 2)
    for k in range(0, len(info), 2):
        for j, (label, value) in enumerate(info[k:k + 2]):
            start = 1 + j * half
            end = start + half - 1 if j == 0 else ncol
            ws.merge_cells(start_row=r, start_column=start, end_row=r, end_column=end)
            cell = ws.cell(r, start, f"{label}: {value}")
            cell.font, cell.alignment = F(10.5, False, INK), right
            for col in range(start, end + 1):
                ws.cell(r, col).fill = fill(STRIPE)
                ws.cell(r, col).border = box
        ws.row_dimensions[r].height = 20
        r += 1
    r += 1

    head_row = r
    for col, label in enumerate(rep["head"], 1):
        cell = ws.cell(r, col, label)
        cell.font, cell.fill, cell.alignment = F(11, True, "FFFFFF"), fill(ACCENT), center
        cell.border = Border(left=Side(style="thin", color=ACCENT_DARK), right=Side(style="thin", color=ACCENT_DARK),
                             top=Side(style="thin", color=ACCENT_DARK), bottom=Side(style="thin", color=ACCENT_DARK))
    ws.row_dimensions[r].height = 24
    r += 1
    for n, row in enumerate(rep["rows"]):
        for col, value in enumerate(row["cells"], 1):
            cell = ws.cell(r, col, _xl_value(value) if col > 2 else value)
            if isinstance(value, str) and value.endswith("%") and _NUM_RE.match(value[:-1]):
                cell.number_format = 'General"%"'  # 87.5 shown as 87.5%, still a number
            cell.border = box
            cell.alignment = right if col == 2 or (col == 3 and len(rep["head"]) == 7 and rep["mode"] == "grades") else center
            cell.font = F(10.5, col == 2, FAIL if row["fail"] and col >= ncol - 1 else (MUTED if row["incomplete"] else INK))
            cell.fill = fill(FAIL_BG if row["fail"] else (STRIPE if n % 2 else "FFFFFF"))
        ws.row_dimensions[r].height = 22
        r += 1
    ws.print_title_rows = f"{head_row}:{head_row}"

    r += 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
    c = ws.cell(r, 1, "الملخص")
    c.font, c.fill, c.alignment = F(12, True, "FFFFFF"), fill(ACCENT_DARK), center
    ws.row_dimensions[r].height = 22
    r += 1
    split = 3 if ncol >= 6 else 2
    for label, value in rep["summary"]:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=split)
        ws.merge_cells(start_row=r, start_column=split + 1, end_row=r, end_column=ncol)
        a, b = ws.cell(r, 1, label), ws.cell(r, split + 1, value)
        a.font, a.fill, a.alignment = F(10.5, True, ACCENT), fill(SOFT), right
        b.font, b.alignment = F(11, label in ("النسبة المئوية", "المعدل التراكمي", "المعدل الفصلي", "التقدير العام"), INK), right
        for col in range(1, ncol + 1):
            ws.cell(r, col).border = box
        ws.row_dimensions[r].height = 21
        r += 1
    if rep["problems"]:
        r += 1
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
        c = ws.cell(r, 1, "ملاحظات: " + " — ".join(rep["problems"]))
        c.font, c.alignment = F(9.5, False, FAIL), right
        ws.row_dimensions[r].height = 30
    r += 2
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
    note = ("تُحسب النسبة من مجموع الدرجات المكتسبة إلى مجموع العظمى للمواد المكتملة."
            if rep["mode"] == "grades" else
            "المعدل = مجموع (نقاط التقدير × الساعات) ÷ مجموع الساعات. سلّم التقديرات: A+ ‏95، A ‏90، B+ ‏85، B ‏80، C+ ‏75، C ‏70، D+ ‏65، D ‏60، F أقل من 60.")
    c = ws.cell(r, 1, note)
    c.font, c.alignment = F(9, False, MUTED), right
    ws.row_dimensions[r].height = 28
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
    page_w, page_h = A4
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
                            bottomMargin=16 * mm, title=rep["title"], author=rep["header"]["author"] or "")

    def para(value, font="Amiri", size=10.5, align=1, color=INK, w=None):
        st = ParagraphStyle(f"p{font}{size}{align}{color}", fontName=font, fontSize=size, leading=size * 1.5,
                            alignment=align, textColor=hx(color))
        if w:
            lines = _wrap(str(value), font, size, w).split("\n")
            return Paragraph("<br/>".join(escape(x) for x in lines), st)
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

    info = rep["info"][2:] if len(rep["info"]) > 2 else []
    if info:
        cells = [[para(f"{k}: {v}", "Amiri", 10, 2, INK, width / 3 - 14) for k, v in info[i:i + 3]] for i in range(0, len(info), 3)]
        for row in cells:
            row += [""] * (3 - len(row))
            row.reverse()
        t = Table(cells, colWidths=[width / 3] * 3)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), hx(STRIPE)), ("BOX", (0, 0), (-1, -1), 0.6, hx(GRID)),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        story += [t, Spacer(1, 4 * mm)]

    # highlight band: the headline number
    big, label = rep["highlight"]
    caption = "النسبة المئوية العامة" if rep["mode"] == "grades" else f"المعدل التراكمي (من {rep['scale']})"
    band = Table([[para(label, "Amiri-Bold", 15, 1, SECOND), para(big, "Amiri-Bold", 24, 1, ACCENT), para(caption, "Amiri-Bold", 12, 1, INK)]],
                 colWidths=[width / 3] * 3, rowHeights=[16 * mm])
    band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), hx(SOFT)), ("BOX", (0, 0), (-1, -1), 0.8, hx(ACCENT)),
                              ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEAFTER", (0, 0), (1, 0), 0.6, hx(GRID))]))
    story += [band, Spacer(1, 5 * mm)]

    total = sum(rep["widths"])
    col_w = [width * w / total for w in rep["widths"]]
    head = [para(h, "Amiri-Bold", 10.5, 1, "FFFFFF", cw - 8) for h, cw in zip(rep["head"], col_w)]
    data = [list(reversed(head))]
    styles = [("GRID", (0, 0), (-1, -1), 0.5, hx(GRID)), ("BACKGROUND", (0, 0), (-1, 0), hx(ACCENT)),
              ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
    for n, row in enumerate(rep["rows"], 1):
        cells = []
        for j, (value, cw) in enumerate(zip(row["cells"], col_w)):
            align = 2 if j == 1 or (rep["mode"] == "grades" and len(rep["head"]) == 7 and j == 2) else 1
            color = FAIL if row["fail"] and j >= len(rep["head"]) - 2 else (MUTED if row["incomplete"] else INK)
            cells.append(para(value, "Amiri-Bold" if j == 1 else "Amiri", 10, align, color, cw - 8))
        data.append(list(reversed(cells)))
        if row["fail"]:
            styles.append(("BACKGROUND", (0, n), (-1, n), hx(FAIL_BG)))
        elif n % 2 == 0:
            styles.append(("BACKGROUND", (0, n), (-1, n), hx(STRIPE)))
    t = Table(data, colWidths=list(reversed(col_w)), repeatRows=1)
    t.setStyle(TableStyle(styles))
    story += [t, Spacer(1, 5 * mm)]

    srows = [[para(v, "Amiri", 11, 2, INK, width * 0.6 - 12), para(k, "Amiri-Bold", 11, 2, ACCENT, width * 0.4 - 12)]
             for k, v in rep["summary"]]
    head_row = [[para("الملخص", "Amiri-Bold", 12, 2, "FFFFFF"), ""]]
    st = Table(head_row + srows, colWidths=[width * 0.6, width * 0.4])
    st.setStyle(TableStyle([("SPAN", (0, 0), (-1, 0)), ("BACKGROUND", (0, 0), (-1, 0), hx(ACCENT_DARK)),
                            ("GRID", (0, 1), (-1, -1), 0.5, hx(GRID)), ("BACKGROUND", (1, 1), (1, -1), hx(SOFT)),
                            ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story += [KeepTogether([st]), Spacer(1, 4 * mm)]
    if rep["problems"]:
        story.append(para("ملاحظات: " + " — ".join(rep["problems"]), "Amiri", 9.5, 2, FAIL, width))
    note = ("تُحسب النسبة من مجموع الدرجات المكتسبة إلى مجموع العظمى للمواد المكتملة." if rep["mode"] == "grades" else
            "المعدل = مجموع (نقاط التقدير × الساعات) ÷ مجموع الساعات. سلّم التقديرات: A+ 95، A 90، B+ 85، B 80، C+ 75، C 70، D+ 65، D 60، F أقل من 60.")
    story += [Spacer(1, 2 * mm), para(note, "Amiri", 9, 2, MUTED, width), Spacer(1, 10 * mm)]
    sig_st = lambda s: para(s, "Amiri-Bold", 11, 1, ACCENT)
    sig = Table([[sig_st("الختم: ............"), sig_st("التوقيع: ....................")]], colWidths=[width / 2] * 2)
    story.append(KeepTogether([sig]))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
