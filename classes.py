"""صفوفي: what a teacher keeps for each of their grades besides the question bank.

كشف الطلاب (the roster every other tool reads), الغياب والحضور (one record a day, reports for any period),
سجل الدرجات (columns of marks), and شهادات الشكر (a printable certificate per student). Everything is cleaned here
before it is saved, and the files are made here: PDF with ReportLab, Excel with openpyxl."""
import csv
import io
import re
import secrets
from datetime import date, timedelta

import branding
from branding import INK, MUTED, Identity, ar

MAX_STUDENTS = 80
MAX_NAME = 80
MAX_COLUMNS = 30
MAX_MARK = 1000
MAX_DAYS = 400          # attendance days kept per grade
MAX_REPORT_DAYS = 370   # one report covers at most about a school year
MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_CERT_TEXT = 600

STATUSES = {"p": "حاضر", "l": "متأخر", "e": "غائب بعذر", "a": "غائب"}
MARKS = {"p": "ح", "l": "ت", "e": "ع", "a": "غ"}   # in the day columns of a report
WEEKDAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
CALENDARS = {"hijri": "هجري", "gregorian": "ميلادي"}
TONES = ["164E3B", "A8721F", "B4533A", "2D5F8B"]  # the site's four colours

_ID = re.compile(r"^[A-Za-z0-9_-]{1,24}$")
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_LETTER = re.compile(r"[A-Za-z\u0600-\u06FF]")


class ClassError(ValueError):
    pass


def _id(value, seen: set) -> str:
    v = str(value or "")
    if not _ID.match(v) or v in seen:
        v = secrets.token_hex(5)
    seen.add(v)
    return v


def text(value, limit: int) -> str:
    return " ".join(_CTRL.sub(" ", str(value or "")).split())[:limit]


def day(value) -> str:
    try:
        d = date.fromisoformat(str(value or "").strip())
    except ValueError:
        raise ClassError("التاريخ غير صحيح.")
    if not 2000 <= d.year <= 2100:
        raise ClassError("التاريخ خارج النطاق المدعوم.")
    return d.isoformat()


# ---------------------------------------------------------------- cleaning what is saved

def students(items) -> list[dict]:
    """The roster: [{id, name}], names trimmed, blanks dropped, the same name kept once."""
    if not isinstance(items, list):
        raise ClassError("كشف الطلاب غير صالح.")
    out, seen, names = [], set(), set()
    for item in items:
        item = item if isinstance(item, dict) else {"name": item}
        name = text(item.get("name"), MAX_NAME)
        if not name or name in names:
            continue
        if len(out) >= MAX_STUDENTS:
            raise ClassError(f"الحد {MAX_STUDENTS} طالبًا في الصف.")
        names.add(name)
        out.append({"id": _id(item.get("id"), seen), "name": name})
    return out


def day_marks(marks, roster: list[dict]) -> dict:
    """One day's attendance: {student id: status}, only students of the roster and known statuses."""
    if not isinstance(marks, dict):
        raise ClassError("بيانات الحضور غير صالحة.")
    ids = {s["id"] for s in roster}
    return {k: v for k, v in marks.items() if k in ids and v in STATUSES}


def _number(value, top: float):
    if value in (None, ""):
        return None
    try:
        x = float(str(value).replace(",", ".").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")))
    except ValueError:
        return None
    if x != x or x in (float("inf"), float("-inf")):
        return None
    return round(max(0.0, min(top, x)), 2)


def marks(data, roster: list[dict]) -> dict:
    """The grade book: columns [{id, name, max}] and values {student id: {column id: mark}}."""
    data = data if isinstance(data, dict) else {}
    cols_in = data.get("columns") if isinstance(data.get("columns"), list) else []
    if len(cols_in) > MAX_COLUMNS:
        raise ClassError(f"الحد {MAX_COLUMNS} عمودًا في سجل الدرجات.")
    seen, cols = set(), []
    for i, c in enumerate(cols_in):
        c = c if isinstance(c, dict) else {}
        top = _number(c.get("max"), MAX_MARK) or 10
        cols.append({"id": _id(c.get("id"), seen), "name": text(c.get("name"), 40) or f"درجة {i + 1}", "max": top})
    ids, values = {s["id"] for s in roster}, {}
    raw = data.get("values") if isinstance(data.get("values"), dict) else {}
    for sid, row in raw.items():
        if sid not in ids or not isinstance(row, dict):
            continue
        kept = {c["id"]: v for c in cols if (v := _number(row.get(c["id"]), c["max"])) is not None}
        if kept:
            values[sid] = kept
    return {"columns": cols, "values": values}


MAX_BOOKS = 12


def books(data, roster: list[dict]) -> dict:
    """Every grade book of the grade (one per subject, say): {"books": [{id, name, columns, values}]}."""
    items = data.get("books") if isinstance(data, dict) and isinstance(data.get("books"), list) else []
    if len(items) > MAX_BOOKS:
        raise ClassError(f"الحد {MAX_BOOKS} سجلًا في الصف.")
    seen, out = set(), []
    for i, b in enumerate(items):
        b = b if isinstance(b, dict) else {}
        out.append({"id": _id(b.get("id"), seen), "name": text(b.get("name"), MAX_NAME) or f"سجل {i + 1}", **marks(b, roster)})
    return {"books": out}


MAX_REASONS = 12
MAX_POINTS = 100000
DEFAULT_REASONS = [("مشاركة", 1), ("انضباط", 1), ("واجب", 1), ("تعاون", 1), ("إزعاج", -1)]


def points(data, roster: list[dict]) -> dict:
    """نقاط الطلاب: the reasons a teacher gives points for (each worth -5..+5) and, per student, the sum per reason."""
    data = data if isinstance(data, dict) else {}
    raw = data.get("reasons") if isinstance(data.get("reasons"), list) else None
    if raw is None:
        raw = [{"name": n, "value": v} for n, v in DEFAULT_REASONS]
    if len(raw) > MAX_REASONS:
        raise ClassError(f"الحد {MAX_REASONS} سببًا للنقاط.")
    seen, reasons = set(), []
    for r in raw:
        r = r if isinstance(r, dict) else {}
        try:
            v = int(float(r.get("value", 1)))
        except (TypeError, ValueError):
            v = 1
        v = max(-5, min(5, v)) or 1
        reasons.append({"id": _id(r.get("id"), seen), "name": text(r.get("name"), 30) or "نقطة", "value": v})
    ids, rids, scores = {s["id"] for s in roster}, {r["id"] for r in reasons}, {}
    got = data.get("scores") if isinstance(data.get("scores"), dict) else {}
    for sid, row in got.items():
        if sid not in ids or not isinstance(row, dict):
            continue
        kept = {}
        for rid, n in row.items():
            try:
                n = int(n)
            except (TypeError, ValueError):
                continue
            if rid in rids and n:
                kept[rid] = max(-MAX_POINTS, min(MAX_POINTS, n))
        if kept:
            scores[sid] = kept
    since = data.get("since")
    try:
        since = day(since) if since else ""
    except ClassError:
        since = ""
    return {"reasons": reasons, "scores": scores, "since": since}


# ---------------------------------------------------------------- لوحة الشرف
# Each student's points this term: those of «نقاط الطلاب», and those their team won in the games (every
# member of a team gets the points the team won). A new term keeps the old board and starts from zero.
MAX_HONOR_PAST = 12
MAX_AWARD = 100
MEDALS = ("FFC21A", "B8C2CC", "D08A4E")  # gold, silver, bronze


def honor(data, roster: list[dict]) -> dict:
    data = data if isinstance(data, dict) else {}
    ids, games = {s["id"] for s in roster}, {}
    got = data.get("games") if isinstance(data.get("games"), dict) else {}
    for sid, n in got.items():
        try:
            n = int(n)
        except (TypeError, ValueError):
            continue
        if sid in ids and n:
            games[sid] = max(-MAX_POINTS, min(MAX_POINTS, n))
    try:
        since = day(data.get("since")) if data.get("since") else ""
    except ClassError:
        since = ""
    past = []
    for b in (data.get("past") if isinstance(data.get("past"), list) else [])[-MAX_HONOR_PAST:]:
        if not isinstance(b, dict):
            continue
        rows = []
        for r in (b.get("rows") if isinstance(b.get("rows"), list) else [])[:MAX_STUDENTS]:
            if isinstance(r, dict) and text(r.get("name"), MAX_NAME):
                try:
                    rows.append({"name": text(r.get("name"), MAX_NAME), "total": int(r.get("total") or 0)})
                except (TypeError, ValueError):
                    continue
        past.append({"term": text(b.get("term"), 40), "since": text(b.get("since"), 10), "until": text(b.get("until"), 10), "rows": rows})
    return {"term": text(data.get("term"), 40), "since": since, "games": games, "past": past}


def honor_award(doc: dict, awards, roster: list[dict]) -> dict:
    """Adds the points a game gave ({student id: n}) to the term's board."""
    if not isinstance(awards, dict):
        raise ClassError("لا توجد نقاط لإضافتها.")
    ids = {s["id"] for s in roster}
    for sid, n in awards.items():
        try:
            n = max(-MAX_AWARD, min(MAX_AWARD, int(n)))
        except (TypeError, ValueError):
            continue
        if sid in ids and n:
            doc["games"][sid] = max(-MAX_POINTS, min(MAX_POINTS, doc["games"].get(sid, 0) + n))
            if not doc["games"][sid]:
                del doc["games"][sid]
    return doc


def honor_rows(roster: list[dict], pts: dict, doc: dict, notes: dict | None = None) -> list[dict]:
    """Every student with their points (in class, in the games, and from behaviour notes), best first; equal totals share a rank."""
    rows, notes = [], notes or {}
    for i, s in enumerate(roster):
        p = sum(pts["scores"].get(s["id"], {}).values())
        g = doc["games"].get(s["id"], 0)
        n = notes.get(s["id"], 0)
        rows.append({"id": s["id"], "name": s["name"], "points": p, "games": g, "notes": n, "total": p + g + n, "i": i})
    rows.sort(key=lambda r: (-r["total"], r["i"]))
    rank, prev = 0, None
    for k, r in enumerate(rows, 1):
        if r["total"] != prev:
            rank, prev = k, r["total"]
        r["rank"] = rank
        del r["i"]
    return rows


def honor_file(ident: Identity, grade: str, term: str, rows: list[dict]) -> bytes:
    """The board to hang in the classroom: the first three in their medal colours, then everyone ranked."""
    if not rows:
        raise ClassError("أضف طلاب الصف أولًا في «كشف الطلاب».")
    ident.title = ident.title or "لوحة الشرف"
    ident.extra = [("الصف", grade)] + ([("الفصل", term)] if term else [])

    def story(width):
        from reportlab.lib import colors
        from reportlab.lib.units import mm
        from reportlab.platypus import Spacer, Table, TableStyle
        top = [r for r in rows if r["rank"] <= 3 and r["total"] > 0][:3]
        out = []
        if top:
            places = ["المركز الأول", "المركز الثاني", "المركز الثالث"]
            data = [[ar(places[r["rank"] - 1]) for r in top], [ar(r["name"]) for r in top], [ar(f"{r['total']} نقطة") for r in top]]
            t = Table([list(reversed(x)) for x in data], colWidths=[width / len(top)] * len(top))
            style = [("FONTNAME", (0, 0), (-1, -1), "Amiri-Bold"), ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                     ("FONTSIZE", (0, 0), (-1, 0), 12), ("FONTSIZE", (0, 1), (-1, 1), 17), ("FONTSIZE", (0, 2), (-1, 2), 12),
                     ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]
            for k, r in enumerate(reversed(top)):
                c = colors.HexColor("#" + MEDALS[r["rank"] - 1])
                style += [("BACKGROUND", (k, 0), (k, -1), c.clone(alpha=0.22)), ("LINEABOVE", (k, 0), (k, 0), 4, c),
                          ("BOX", (k, 0), (k, -1), 0.8, c)]
            t.setStyle(TableStyle(style))
            out += [t, Spacer(1, 6 * mm)]
        data = [["الترتيب", "اسم الطالب", "نقاط الصف", "نقاط الألعاب", "الملاحظات", "المجموع"]] + [
            [str(r["rank"]), r["name"], str(r["points"]), str(r["games"]), str(r.get("notes", 0)), str(r["total"])] for r in rows]
        t = _pdf_table(data, [18 * mm, width - 18 * mm - 4 * 24 * mm, 24 * mm, 24 * mm, 24 * mm, 24 * mm], ident, 10.5)
        extra = []
        for k, r in enumerate(rows, 1):
            if r["rank"] <= 3 and r["total"] > 0:
                extra += [("BACKGROUND", (0, k), (-1, k), colors.HexColor("#" + MEDALS[r["rank"] - 1]).clone(alpha=0.25)),
                          ("FONTNAME", (0, k), (-1, k), "Amiri-Bold")]
        if extra:
            t.setStyle(TableStyle(extra))
        return out + [t]

    return _pdf(ident, story, landscape_=False)


# ---------------------------------------------------------------- reading a roster from a file

def roster_from_file(name: str, data: bytes) -> list[str]:
    """Names read from an Excel, CSV or text file: the column with the most names in it, header cells left out."""
    if len(data) > MAX_IMPORT_BYTES:
        raise ClassError("حجم الملف أكبر من 2 ميجابايت.")
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    try:
        if ext == "xlsx":
            from openpyxl import load_workbook
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            try:
                rows = [list(r) for ws in wb.worksheets[:3] for r in ws.iter_rows(max_row=500, max_col=30, values_only=True)]
            finally:
                wb.close()
        elif ext == "xls":
            import xlrd
            book = xlrd.open_workbook(file_contents=data, on_demand=True)
            try:
                sh = book.sheet_by_index(0)
                rows = [sh.row_values(i)[:30] for i in range(min(sh.nrows, 500))]
            finally:
                book.release_resources()
        elif ext in ("csv", "txt"):
            raw = None
            for enc in ("utf-8-sig", "cp1256"):
                try:
                    raw = data.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            if raw is None:
                raise ClassError("تعذّرت قراءة النص في الملف.")
            rows = list(csv.reader(io.StringIO(raw))) if ext == "csv" else [[line] for line in raw.splitlines()]
        else:
            raise ClassError("ارفع ملف Excel أو CSV أو ملفًا نصيًا فيه الأسماء.")
    except ClassError:
        raise
    except Exception:
        raise ClassError("تعذّرت قراءة الملف؛ تأكد أنه ملف Excel سليم.")

    def is_name(v) -> bool:
        v = text(v, 200)
        return (3 <= len(v) <= MAX_NAME and len(_LETTER.findall(v)) >= 3 and not re.search(r"\d{3,}", v)
                and v not in {"اسم الطالب", "الاسم", "اسم الطالبة", "الطالب", "الطالبة", "اسم", "name", "Name", "الاسم الكامل",
                              "الاسم الرباعي", "اسم الطالب رباعي"})

    width = max((len(r) for r in rows), default=0)
    # a header that says "name" decides; otherwise the column with the most different full names (two words or more)
    best = next((c for r in rows[:15] for c, v in enumerate(r) if isinstance(v, str) and re.search(r"اسم|name", v, re.I)
                 and len(v) <= 30), None)
    if best is None:
        def score(c):
            vals = {text(r[c], 200) for r in rows if c < len(r) and is_name(r[c])}
            return (sum(1 for v in vals if len(v.split()) >= 2), len(vals))
        best = max(range(width), key=score, default=None)
    if best is None:
        return []
    out, seen = [], set()
    for r in rows:
        if best < len(r) and is_name(r[best]):
            v = text(r[best], MAX_NAME)
            if v not in seen:
                seen.add(v)
                out.append(v)
    return out[:MAX_STUDENTS]


# ---------------------------------------------------------------- shared by the files

def _label(d: date, calendar: str) -> str:
    if calendar == "hijri":
        from hijridate import Gregorian
        h = Gregorian(d.year, d.month, d.day).to_hijri()
        return f"{h.day}/{h.month}"
    return f"{d.day}/{d.month}"


def full_date(d: date, calendar: str) -> str:
    if calendar == "hijri":
        from hijridate import Gregorian
        h = Gregorian(d.year, d.month, d.day).to_hijri()
        return f"{h.year}/{h.month:02d}/{h.day:02d}هـ"
    return f"{d.year}/{d.month:02d}/{d.day:02d}م"


def period(start: str, end: str) -> tuple[date, date]:
    a, b = date.fromisoformat(day(start)), date.fromisoformat(day(end))
    if b < a:
        a, b = b, a
    if (b - a).days + 1 > MAX_REPORT_DAYS:
        raise ClassError("الفترة أطول من سنة؛ اختر فترة أقصر.")
    return a, b


def summary(roster: list[dict], days: dict[str, dict]) -> list[dict]:
    """Per student: how many days of each status, out of the days recorded, and the attendance rate."""
    out = []
    for s in roster:
        n = {k: 0 for k in STATUSES}
        for marks_ in days.values():
            if s["id"] in marks_:
                n[marks_[s["id"]]] += 1
        recorded = sum(n.values())
        rate = round(100 * (n["p"] + n["l"]) / recorded) if recorded else None
        out.append({"id": s["id"], "name": s["name"], "counts": n, "recorded": recorded, "rate": rate})
    return out


def _rtl(row: list) -> list:
    return list(reversed(row))


def _pdf_table(rows: list[list], widths: list[float], ident: Identity, size: float = 10, first_wide: int = 1):
    """A right-to-left table: rows given in reading order, the first row a header in the identity colour."""
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle
    import terms
    data = [_rtl([ar(terms.apply(str(c)) if k == 0 else str(c)) if isinstance(c, str) else c for c in r]) for k, r in enumerate(rows)]
    t = Table(data, colWidths=_rtl(widths), repeatRows=1)
    pal = ident.palette
    style = [("FONTNAME", (0, 0), (-1, -1), "Amiri"), ("FONTSIZE", (0, 0), (-1, -1), size),
             ("FONTNAME", (0, 0), (-1, 0), "Amiri-Bold"), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
             ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + pal.primary)),
             ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
             ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#" + branding.GRID)),
             ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#" + pal.stripe)]),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
             ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
    n = len(widths)
    for k in range(first_wide):  # the name columns read from the right edge
        style.append(("ALIGN", (n - 1 - k, 1), (n - 1 - k, -1), "RIGHT"))
    t.setStyle(TableStyle(style))
    return t


def _pdf(ident: Identity, story_fn, landscape_: bool = True) -> bytes:
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    buf = io.BytesIO()
    size = landscape(A4) if landscape_ else A4
    doc = branding.pdf_document(buf, size, ident, 12 * mm)
    width = size[0] - 24 * mm
    story = branding.pdf_letterhead(ident, width)
    story += story_fn(width)
    branding.pdf_build(doc, story, ident)
    return buf.getvalue()


def _xl_head(ws, ncols: int, ident: Identity, header: list[str], widths: list[int]) -> int:
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    branding.xl_page(ws, ident)
    row = branding.xl_letterhead(ws, ncols, ident)
    thin = Side(style="thin", color=branding.GRID)
    import terms
    for i, (h, w) in enumerate(zip(header, widths), 1):
        c = ws.cell(row, i, terms.apply(h))
        c.font = Font(name="Arial", bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=ident.palette.primary)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True, readingOrder=2)
        c.border = Border(top=thin, bottom=thin, left=thin, right=thin)
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[row].height = 30
    ws.freeze_panes = ws.cell(row + 1, 3)
    return row


def _xl_rows(ws, start: int, rows: list[list], name_cols: int = 2) -> None:
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    thin = Side(style="thin", color=branding.GRID)
    for r, values in enumerate(rows, start):
        for i, v in enumerate(values, 1):
            c = ws.cell(r, i, v)
            c.font = Font(name="Arial", color=INK)
            c.alignment = Alignment(horizontal="right" if i == name_cols else "center", vertical="center", readingOrder=2)
            c.border = Border(top=thin, bottom=thin, left=thin, right=thin)
            if (r - start) % 2:
                c.fill = PatternFill("solid", fgColor=branding.STRIPE)


def _xlsx(wb, ident: Identity, subject: str) -> bytes:
    branding.xl_properties(wb, ident, subject)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- attendance

def attendance_file(ident: Identity, grade: str, roster: list[dict], days: dict[str, dict], start: str, end: str,
                    fmt: str, calendar: str = "hijri", blank: bool = False, off: dict | None = None) -> bytes:
    """تقرير الحضور: a summary per student and a day-by-day sheet for the period.
    With blank, a كشف to print and fill by hand: the roster and an empty column for each school day (Sun–Thu)."""
    calendar = calendar if calendar in CALENDARS else "hijri"
    a, b = period(start, end)
    if not roster:
        raise ClassError("أضف طلاب الصف أولًا في «كشف الطلاب».")
    span = f"من {full_date(a, calendar)} إلى {full_date(b, calendar)}"
    if blank:
        cols = [a + timedelta(n) for n in range((b - a).days + 1)
                if (a + timedelta(n)).weekday() in (6, 0, 1, 2, 3) and (a + timedelta(n)).isoformat() not in (off or {})][:31]
    else:
        days = {d: m for d, m in days.items() if d not in (off or {})}  # a day marked by mistake in a holiday is not counted
        cols = sorted(date.fromisoformat(d) for d in days if a.isoformat() <= d <= b.isoformat())
    ident.title = ident.title or ("كشف الحضور والغياب" if blank else "تقرير الحضور والغياب")
    ident.extra = [("الصف", grade), ("الفترة", span)] + ([("أيام مسجّلة", str(len(cols)))] if not blank else [])
    heads = [f"{WEEKDAYS[d.weekday()]}\n{_label(d, calendar)}" for d in cols]
    summ = summary(roster, {d.isoformat(): days[d.isoformat()] for d in cols}) if not blank else []
    if fmt == "xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        if blank:
            ws.title = "الكشف"
            header = ["م", "اسم الطالب"] + [h.replace("\n", " ") for h in heads]
            row = _xl_head(ws, len(header), ident, header, [5, 30] + [9] * len(heads))
            _xl_rows(ws, row + 1, [[i, s["name"]] + [""] * len(heads) for i, s in enumerate(roster, 1)])
            for r in range(row + 1, row + 1 + len(roster)):
                ws.row_dimensions[r].height = 22
        else:
            ws.title = "الملخص"
            header = ["م", "اسم الطالب"] + list(STATUSES.values()) + ["أيام مسجّلة", "نسبة الحضور"]
            row = _xl_head(ws, len(header), ident, header, [5, 30, 10, 10, 12, 10, 12, 12])
            _xl_rows(ws, row + 1, [[i, s["name"]] + [s["counts"][k] for k in STATUSES] + [s["recorded"],
                                    f"{s['rate']}%" if s["rate"] is not None else "—"] for i, s in enumerate(summ, 1)])
            ws2 = wb.create_sheet("الأيام")
            header2 = ["م", "اسم الطالب"] + [h.replace("\n", " ") for h in heads]
            row2 = _xl_head(ws2, len(header2), ident, header2, [5, 30] + [10] * len(heads))
            _xl_rows(ws2, row2 + 1, [[i, s["name"]] + [STATUSES.get(days[d.isoformat()].get(s["id"]), "") for d in cols]
                                     for i, s in enumerate(roster, 1)])
            ws3 = wb.create_sheet("الرموز")
            for i, (k, v) in enumerate(STATUSES.items(), 1):
                ws3.cell(i, 1, v)
            ws3.sheet_view.rightToLeft = True
        return _xlsx(wb, ident, "الحضور والغياب")
    if fmt != "pdf":
        raise ClassError("صيغة غير مدعومة.")

    def story(width):
        from reportlab.lib.units import mm
        from reportlab.platypus import PageBreak, Spacer
        out = []
        chunk = 16  # day columns that fit across one landscape page beside the names
        if not blank:
            rows = [["م", "اسم الطالب"] + list(STATUSES.values()) + ["أيام مسجّلة", "نسبة الحضور"]]
            rows += [[str(i), s["name"]] + [str(s["counts"][k]) for k in STATUSES]
                     + [str(s["recorded"]), f"{s['rate']}%" if s["rate"] is not None else "—"] for i, s in enumerate(summ, 1)]
            w = [10 * mm, width - 10 * mm - 6 * 24 * mm] + [24 * mm] * 6
            out.append(_pdf_table(rows, w, ident, 10.5))
            if not cols:
                out += [Spacer(1, 6 * mm), branding.pdf_paragraph("لم يُسجَّل حضور في هذه الفترة.", "Amiri", 11, 1, MUTED)]
                return out
        for n in range(0, max(len(cols), 1), chunk):
            part, ph = cols[n:n + chunk], heads[n:n + chunk]
            if out:
                out.append(PageBreak())
            if not blank:
                out.append(branding.pdf_paragraph("الرموز: ح حاضر، ت متأخر، ع غائب بعذر، غ غائب", "Amiri", 10, 2, MUTED))
                out.append(Spacer(1, 2 * mm))
            name_w = max(45 * mm, width - 10 * mm - len(part) * 9.5 * mm)
            day_w = (width - 10 * mm - name_w) / max(len(part), 1)
            rows = [["م", "اسم الطالب"] + ph]
            for i, s in enumerate(roster, 1):
                rows.append([str(i), s["name"]] + ["" if blank else MARKS.get(days[d.isoformat()].get(s["id"]), "") for d in part])
            t = _pdf_table(rows, [10 * mm, name_w] + [day_w] * len(part), ident, 9)
            from reportlab.platypus import TableStyle
            t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, 0), 8), ("LEADING", (0, 0), (-1, 0), 10)]))
            if blank:
                from reportlab.platypus import TableStyle
                t.setStyle(TableStyle([("BOTTOMPADDING", (0, 1), (-1, -1), 7), ("TOPPADDING", (0, 1), (-1, -1), 6)]))
            out.append(t)
        return out

    return _pdf(ident, story)


# ---------------------------------------------------------------- the grade book

def marks_file(ident: Identity, grade: str, subject: str, roster: list[dict], book: dict, fmt: str) -> bytes:
    if not roster:
        raise ClassError("أضف طلاب الصف أولًا في «كشف الطلاب».")
    cols = book["columns"]
    if not cols:
        raise ClassError("أضف عمودًا واحدًا على الأقل في سجل الدرجات.")
    total_max = sum(c["max"] for c in cols)
    fmt_n = lambda x: "" if x is None else (str(int(x)) if float(x).is_integer() else f"{x:g}")
    rows = []
    for i, s in enumerate(roster, 1):
        vals = [book["values"].get(s["id"], {}).get(c["id"]) for c in cols]
        got = [v for v in vals if v is not None]
        total = round(sum(got), 2) if got else None
        rows.append((i, s["name"], vals, total, round(100 * total / total_max) if total is not None and total_max else None))
    ident.title = ident.title or "سجل الدرجات"
    ident.extra = [("الصف", grade)] + ([("المادة", subject)] if subject else [])
    header = ["م", "اسم الطالب"] + [f"{c['name']} ({fmt_n(c['max'])})" for c in cols] + [f"المجموع ({fmt_n(total_max)})", "النسبة"]
    if fmt == "xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "الدرجات"
        row = _xl_head(ws, len(header), ident, header, [5, 30] + [12] * len(cols) + [14, 10])
        _xl_rows(ws, row + 1, [[i, n] + [v for v in vals] + [t, f"{p}%" if p is not None else ""] for i, n, vals, t, p in rows])
        return _xlsx(wb, ident, "سجل الدرجات")
    if fmt != "pdf":
        raise ClassError("صيغة غير مدعومة.")

    def story(width):
        from reportlab.lib.units import mm
        cell = min(26 * mm, (width - 10 * mm - 55 * mm) / (len(cols) + 2))
        name_w = width - 10 * mm - cell * (len(cols) + 2)
        data = [header] + [[str(i), n] + [fmt_n(v) for v in vals] + [fmt_n(t), f"{p}%" if p is not None else ""]
                           for i, n, vals, t, p in rows]
        return [_pdf_table(data, [10 * mm, name_w] + [cell] * (len(cols) + 2), ident, 9.5 if len(cols) < 10 else 8)]

    return _pdf(ident, story, landscape_=len(cols) > 4)


# ---------------------------------------------------------------- certificates

DEFAULT_TEXT = {
    "m": "يسرّنا أن نقدّم هذه الشهادة للطالب {الاسم} في {الصف}، تقديرًا لتميّزه وجهوده المبذولة، متمنّين له دوام التفوّق والنجاح.",
    "f": "يسرّنا أن نقدّم هذه الشهادة للطالبة {الاسم} في {الصف}، تقديرًا لتميّزها وجهودها المبذولة، متمنّين لها دوام التفوّق والنجاح.",
}


def certificates(ident: Identity, grade: str, names: list[str], title: str, body: str, signer: str, role: str,
                 when: str) -> bytes:
    """One landscape A4 page per student: a frame in the site's colours, the logo, the title, the name and the text."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    if not names:
        raise ClassError("اختر طالبًا واحدًا على الأقل.")
    branding.register_fonts()
    title = text(title, 80) or "شهادة شكر وتقدير"
    body = text(body, MAX_CERT_TEXT) or DEFAULT_TEXT["m"]
    W, H = landscape(A4)
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=(W, H))
    c.setTitle(f"{title} — {grade}")
    c.setAuthor(ident.author or ident.organization or branding.PLATFORM)
    c.setCreator(branding.PLATFORM)
    primary = ident.palette.primary if ident.palette.from_logo else TONES[0]
    gold = ident.palette.secondary if ident.palette.from_logo else TONES[1]
    logo = None
    if ident.logo:
        from reportlab.lib.utils import ImageReader
        lb, lw, lh = branding.logo_image(ident.logo, 260, 600)
        logo = (ImageReader(lb), lw, lh)
    hx = lambda h: colors.HexColor("#" + h)
    for name in names:
        c.setFillColor(hx("FBF8F1"))
        c.rect(0, 0, W, H, stroke=0, fill=1)
        c.setStrokeColor(hx(primary))
        c.setLineWidth(5)
        c.rect(10 * mm, 10 * mm, W - 20 * mm, H - 20 * mm)
        c.setStrokeColor(hx(gold))
        c.setLineWidth(1.2)
        c.rect(14 * mm, 14 * mm, W - 28 * mm, H - 28 * mm)
        s = 9 * mm
        for (x, y), tone in zip([(10 * mm, H - 10 * mm - s), (W - 10 * mm - s, H - 10 * mm - s), (W - 10 * mm - s, 10 * mm),
                                 (10 * mm, 10 * mm)], TONES):
            c.setFillColor(hx(tone))
            c.rect(x, y, s, s, stroke=0, fill=1)
        top = H - 24 * mm
        if logo:
            reader, w, h = logo
            sc = min(24 * mm / h, 60 * mm / w)
            c.drawImage(reader, (W - w * sc) / 2, top - h * sc, w * sc, h * sc, mask="auto")
            top -= h * sc + 4 * mm
        if ident.organization:
            c.setFont("Amiri", 13)
            c.setFillColor(hx(MUTED))
            c.drawCentredString(W / 2, top - 4 * mm, ar(ident.organization))
            top -= 10 * mm
        c.setFont("Amiri-Bold", 38)
        c.setFillColor(hx(primary))
        c.drawCentredString(W / 2, top - 16 * mm, ar(title))
        c.setStrokeColor(hx(gold))
        c.setLineWidth(1.5)
        c.line(W / 2 - 40 * mm, top - 21 * mm, W / 2 + 40 * mm, top - 21 * mm)
        c.setFont("Amiri", 15)
        c.setFillColor(hx(MUTED))
        c.drawCentredString(W / 2, top - 36 * mm, ar("تُمنح إلى"))
        c.setFont("Amiri-Bold", 34)
        c.setFillColor(hx(INK))
        c.drawCentredString(W / 2, top - 52 * mm, ar(name))
        filled = body.replace("{الاسم}", name).replace("{الصف}", grade)
        lines = branding.wrap(filled, "Amiri", 19, W - 90 * mm).split("\n")
        c.setFont("Amiri", 19)
        c.setFillColor(hx("3A3631"))
        y = top - 72 * mm
        for line in lines[:6]:
            c.drawCentredString(W / 2, y, line)
            y -= 11 * mm
        c.setFont("Amiri", 13)
        c.setFillColor(hx(MUTED))
        base = 30 * mm
        if when:
            c.drawCentredString(W - 70 * mm, base + 8 * mm, ar("التاريخ"))
            c.setFillColor(hx(INK))
            c.drawCentredString(W - 70 * mm, base, ar(when))
        if signer or role:
            c.setFillColor(hx(MUTED))
            c.drawCentredString(70 * mm, base + 8 * mm, ar(role or "المعلم"))
            c.setFillColor(hx(INK))
            c.drawCentredString(70 * mm, base, ar(signer))
            c.setStrokeColor(hx(branding.GRID))
            c.line(45 * mm, base - 4 * mm, 95 * mm, base - 4 * mm)
        c.showPage()
    c.save()
    return buf.getvalue()


MAX_BINGO_WORDS = 80
MAX_BINGO_WORD = 30
MAX_BINGO_CARDS = 80
FREE = "★"


def bingo_cards(data) -> dict:
    """Cleans a bingo game sent by the page: the words, the size (3, 4 or 5) and the cards, each with its number,
    the student's name and size×size cells taken from the words (the middle of a 5×5 card may be the free ★)."""
    data = data if isinstance(data, dict) else {}
    try:
        size = int(data.get("size") or 4)
    except (TypeError, ValueError):
        size = 4
    if size not in (3, 4, 5):
        raise ClassError("حجم البطاقة 3 أو 4 أو 5.")
    words, seen = [], set()
    for w in data.get("words") if isinstance(data.get("words"), list) else []:
        w = text(w, MAX_BINGO_WORD)
        if w and w not in seen:
            seen.add(w)
            words.append(w)
    if len(words) > MAX_BINGO_WORDS:
        raise ClassError(f"الحد {MAX_BINGO_WORDS} كلمة.")
    need = size * size - (1 if size == 5 else 0)
    if len(words) < need:
        raise ClassError(f"تحتاج {need} كلمة على الأقل لبطاقة {size}×{size}.")
    raw = data.get("cards") if isinstance(data.get("cards"), list) else []
    if not raw:
        raise ClassError("لا توجد بطاقات.")
    if len(raw) > MAX_BINGO_CARDS:
        raise ClassError(f"الحد {MAX_BINGO_CARDS} بطاقة.")
    cards = []
    for i, card in enumerate(raw, 1):
        card = card if isinstance(card, dict) else {}
        cells = card.get("cells") if isinstance(card.get("cells"), list) else []
        cells = [text(c, MAX_BINGO_WORD) for c in cells]
        mid = size * size // 2 if size == 5 else -1
        if len(cells) != size * size or any((c != FREE if k == mid else c not in seen) for k, c in enumerate(cells)) \
                or len(set(cells)) != len(cells):
            raise ClassError("بطاقة غير صحيحة؛ أعد إنشاء البطاقات.")
        cards.append({"n": i, "name": text(card.get("name"), MAX_NAME), "cells": cells})
    return {"size": size, "words": words, "cards": cards, "title": text(data.get("title"), 60) or "بنغو"}


def bingo_file(ident: Identity, grade: str, game: dict) -> bytes:
    """Two cards on each A4 page, to print and cut: the title, the card's number and the student's name, the grid."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen.canvas import Canvas
    branding.register_fonts()
    W, H = A4
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=(W, H))
    c.setTitle(f"{game['title']} — {grade}")
    c.setAuthor(ident.author or ident.organization or branding.PLATFORM)
    c.setCreator(branding.PLATFORM)
    hx = lambda h: colors.HexColor("#" + h)
    primary = ident.palette.primary if ident.palette.from_logo else TONES[0]
    n = game["size"]
    half = H / 2
    for k, card in enumerate(game["cards"]):
        if k and k % 2 == 0:
            c.showPage()
        y0 = half if k % 2 == 0 else 0
        if k % 2 == 0:
            c.setDash(3, 3)
            c.setStrokeColor(hx("BBBBBB"))
            c.setLineWidth(0.6)
            c.line(10 * mm, half, W - 10 * mm, half)
            c.setDash()
        top = y0 + half - 14 * mm
        c.setFillColor(hx(primary))
        c.setFont("Amiri-Bold", 24)
        c.drawRightString(W - 18 * mm, top - 4 * mm, ar(game["title"]))
        c.setFont("Amiri-Bold", 16)
        c.setFillColor(hx(INK))
        c.drawString(18 * mm, top - 4 * mm, ar(f"بطاقة رقم {card['n']}"))
        sub = " — ".join(x for x in (card["name"], grade) if x)
        if sub:
            c.setFillColor(hx(INK))
            c.setFont("Amiri", 14)
            c.drawRightString(W - 18 * mm, top - 13 * mm, ar(sub))
        side = min(W - 40 * mm, half - 40 * mm)
        cell = side / n
        gx, gy = (W - side) / 2, y0 + 10 * mm
        for i, word in enumerate(card["cells"]):
            r, col = divmod(i, n)
            x = gx + side - (col + 1) * cell  # right to left
            y = gy + side - (r + 1) * cell
            tone = TONES[(r + col) % 4]
            c.setFillColor(hx(tone))
            c.setFillAlpha(0.07)
            c.rect(x, y, cell, cell, stroke=0, fill=1)
            c.setFillAlpha(1)
            c.setStrokeColor(hx(tone))
            c.setLineWidth(1.4)
            c.rect(x, y, cell, cell, stroke=1, fill=0)
            if word == FREE:
                c.setFillColor(hx(TONES[1]))
                c.setFont("Amiri-Bold", 14)
                c.drawCentredString(x + cell / 2, y + cell / 2 - 5, ar("مجاني"))
                continue
            size = 20 if n <= 4 else 16
            while size > 9 and stringWidth(ar(word), "Amiri-Bold", size) > cell - 6 * mm and " " not in word:
                size -= 1
            lines = branding.wrap(word, "Amiri-Bold", size, cell - 5 * mm).split("\n")[:3]
            c.setFillColor(hx(INK))
            c.setFont("Amiri-Bold", size)
            yy = y + cell / 2 + (len(lines) - 1) * size * 0.6 - size * 0.35
            for line in lines:
                c.drawCentredString(x + cell / 2, yy, line)
                yy -= size * 1.2
    c.save()
    return buf.getvalue()


def preview_pages(pdf: bytes, width: int = 900) -> list[str]:
    """The certificates as small JPEG pictures (data URLs), one per page, for the preview on the screen."""
    import base64
    import pymupdf
    out = []
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        for page in doc:
            pix = page.get_pixmap(matrix=pymupdf.Matrix(width / page.rect.width, width / page.rect.width), alpha=False)
            out.append("data:image/jpeg;base64," + base64.b64encode(pix.tobytes("jpeg", jpg_quality=78)).decode())
    return out


def today_label(calendar: str) -> str:
    return full_date(date.today(), calendar if calendar in CALENDARS else "hijri")

