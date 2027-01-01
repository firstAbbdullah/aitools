import logging
import re
import unicodedata
from datetime import date, timedelta

import pdf_text
from analyzer import AnalysisError, norm

log = logging.getLogger("platform.curriculum_planner")

DAYS = ["الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس"]
DEFAULT_WEEKS = 10
MAX_WEEKS = 30
MAX_TOC_PAGES = 40
MAX_CELL = 300
ORDINALS = ["الأول", "الثاني", "الثالث", "الرابع", "الخامس", "السادس", "السابع", "الثامن", "التاسع", "العاشر",
            "الحادي عشر", "الثاني عشر", "الثالث عشر", "الرابع عشر", "الخامس عشر", "السادس عشر", "السابع عشر",
            "الثامن عشر", "التاسع عشر", "العشرون"]
CALENDARS = {"gregorian": "ميلادي", "hijri": "هجري"}

_UNIT_RE = re.compile(r"^(?:ال)?(?:وحده|باب|فصل|محور|جزء|قسم)(?:\s|$|[:：\-])")
_LESSON_RE = re.compile(r"^(?:ال)?(?:درس|موضوع|نشاط|مهاره|تجربه|مشروع)(?:\s|$|[:：\-])")
_NUMBERED_RE = re.compile(r"^\(?\d{1,2}(?:\s*[-.\-/]\s*\d{1,2}){0,2}\)?\s*[-.:)]?\s+(?=\D)")
_PAGE_TAIL = re.compile(r"(?:\s*[.…_ـ·•\-–—]{2,}\s*|\s+)(?:ص\s*\.?\s*)?\d{1,4}\s*$")
_PAGE_HEAD = re.compile(r"^\d{1,4}(?:\s*[.…_ـ·•\-–—]{2,}\s*|\s+)(?=[؀-ۿA-Za-z])")
_LEADER_CUT = re.compile(r"\s*(?:[.…_·•]{3,}|…{2,}|\.{2,}\s*\S{0,4}\s*$)")
_NOISE_TOKEN = re.compile(r"[^\w]+|\w|(\w)\1+|[\d٠-٩۰-۹/+*.\-]+\w?|\w?[\d٠-٩۰-۹/+*.\-]+")
_LEADERS = re.compile(r"[.…_ـ·•]{2,}|[–—-]{3,}")
_JUNK = {"الفهرس", "فهرس", "المحتويات", "فهرس المحتويات", "قائمه المحتويات", "الصفحه", "رقم الصفحه", "الموضوع",
         "الموضوعات", "المقدمه", "مقدمه", "contents", "index", "page", "الصفحة", "صفحه"}
_JUNK_WORDS = {"الموضوع", "الموضوعات", "العنوان", "الصفحه", "الصفحات", "رقم", "ص", "الدرس", "الدروس", "الوحده",
               "الفهرس", "المحتويات", "فهرس", "contents", "page", "unit", "lesson"}
_SKIP_PREFIX = ("مقدمه", "المقدمه", "تمهيد", "التمهيد", "المراجع", "مراجع", "الملاحق", "ملحق", "فهرس", "الفهرس", "قائمه المراجع")
# a review or a test at the end of a unit is not a lesson to teach (numbered contents never list it among them)
_ASSESS_RE = re.compile(r"^(?:ال)?(?:مراجعه|اختبار|تقويم|دليل مراجعه|اسئله|تمارين)(?:\s|$)")
# the term on a page's head ("الفصل الدراسي الأول") is not a unit
_TERM_RE = re.compile(r"^(?:ال)?فصل\s+(?:ال)?دراسي")
_INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def parse_start(value: str | None) -> tuple[date, str | None]:
    try:
        d = date.fromisoformat(str(value or "").strip())
    except ValueError:
        raise AnalysisError("تاريخ بداية الأسبوع الأول غير صحيح.")
    if not 1940 <= d.year <= 2075:
        raise AnalysisError("تاريخ بداية الأسبوع الأول خارج النطاق المدعوم.")
    shift = (d.weekday() + 1) % 7
    if shift:
        return d - timedelta(days=shift), "تم ضبط تاريخ البداية على يوم الأحد من الأسبوع نفسه."
    return d, None


def fmt_date(d: date, calendar: str) -> str:
    if calendar == "hijri":
        from hijridate import Gregorian
        h = Gregorian(d.year, d.month, d.day).to_hijri()
        return f"{h.year}/{h.month:02d}/{h.day:02d}هـ"
    return f"{d.year}/{d.month:02d}/{d.day:02d}م"


def week_label(i: int) -> str:
    return f"الأسبوع {ORDINALS[i]}" if i < len(ORDINALS) else f"الأسبوع {i + 1}"


def weeks(start: str | None, count, calendar: str = "gregorian") -> dict:
    calendar = calendar if calendar in CALENDARS else "gregorian"
    try:
        count = max(1, min(MAX_WEEKS, int(count)))
    except (TypeError, ValueError):
        count = DEFAULT_WEEKS
    first, note = parse_start(start)
    notes = [note] if note else []
    off = _off_days()
    out, s, skipped = [], first, []
    while len(out) < count and len(skipped) < 20:
        e = s + timedelta(days=4)
        labels = [off.get((s + timedelta(days=k)).isoformat(), "") for k in range(5)]
        if all(labels):  # a whole week of holiday (التقويم الدراسي): the lessons go on the week after
            skipped.append(labels[0])
            s += timedelta(days=7)
            continue
        i = len(out)
        out.append({"index": i, "label": week_label(i), "start_iso": s.isoformat(), "end_iso": e.isoformat(),
                    "start": fmt_date(s, calendar), "end": fmt_date(e, calendar),
                    "days": [fmt_date(s + timedelta(days=k), calendar) for k in range(5)], "off": labels})
        s += timedelta(days=7)
    if skipped:
        notes.append("تُخطّيت أسابيع الإجازات حسب التقويم الدراسي: " + "، ".join(dict.fromkeys(skipped)) + ".")
    if any(any(w["off"]) for w in out):
        notes.append("أيام الإجازة داخل الأسابيع معلّمة في الجدول؛ اضغط «إزاحة الدروس عن الإجازات» لنقل ما فيها إلى ما بعدها.")
    return {"start": first.isoformat(), "calendar": calendar, "calendar_label": CALENDARS[calendar],
            "weeks": out, "notes": notes}


def _off_days() -> dict[str, str]:
    try:
        import school_calendar
        import terms
        return school_calendar.off_days(None, school_calendar.calendar_for(terms.UID.get()))
    except Exception:  # the plan still works without the calendar
        log.exception("school calendar unavailable")
        return {}


def clean_title(line: str) -> str:
    t = unicodedata.normalize("NFKC", line).translate(_INDIC).strip()
    t = re.sub(r"[​-‏؜‪-‮⁦-⁩﻿]", "", t)
    m = _LEADER_CUT.search(t)
    if m and pdf_text.letters(t[:m.start()]) >= 3:
        t = t[:m.start()]
    for _ in range(2):
        t = _PAGE_TAIL.sub("", t).strip()
        t = _PAGE_HEAD.sub("", t).strip()
    t = _LEADERS.sub(" ", t)
    t = re.sub(r"^[\s•▪◦●○■□◆◇►▶✓✔*\-–—|:.]+|[\s•▪◦●○■□◆◇►▶*\-–—|:.]+$", "", t)
    words = t.split()
    while len(words) > 2 and _NOISE_TOKEN.fullmatch(words[-1]):
        words.pop()
    t = " ".join(words)
    return re.sub(r"\s{2,}", " ", t).strip()


def _is_junk(title: str) -> bool:
    n = norm(title)
    letters = pdf_text.letters(title)
    # a whole word: «مراجعة الوحدة» is not «المراجع»
    skip = any(n == p or n.startswith(p + " ") for p in _SKIP_PREFIX)
    return (letters < 3 or n in _JUNK or set(n.split()) <= _JUNK_WORDS or skip or len(title) > 90 or len(title.split()) > 12
            or _TERM_RE.match(n) is not None
            or re.fullmatch(r"[\d\s/.\-]+", title) is not None or (title.endswith(".") and len(title.split()) > 8))


# two columns of contents read as one line: «الدرس الأول: أجهزة الحاسب 14 •خصائص الملفات 32» is two rows.
# A row ends at its page number when another begins after it (a bullet, or a lesson or unit word), and a lesson
# or unit word with its colon starts a row even in the middle of a line
_COLUMN_CUT = re.compile(r"(?<=\d)\s+(?=[•·▪◦●]|(?:ال)?(?:درس|وحدة|فصل)\s)|\s+(?=(?:الدرس|الوحدة|الفصل)\s+\S+\s*[:：])")
_BULLET = re.compile(r"^\s*[•·▪◦●○■□◆◇►▶✓✔*«»٠ه©]+\s*|^\s*[0-9]{1,2}\s+(?=[•·▪◦●«»٠ه])")
# the parts of every unit that are not lessons, as book contents list them under a lesson
_UNIT_PARTS = {norm(x) for x in ("هل تذكر؟", "هل تذكر", "لنطبق معا", "لنطبق معًا", "مشروع الوحدة", "برامج أخرى",
                                 "في الختام", "جدول المهارات", "المصطلحات", "اختبر نفسك")}


def _rows_of(text: str) -> list[str]:
    import lesson_local
    repeated = lesson_local._repeated_lines(text)  # a running head or foot printed on every page
    out = []
    for raw in text.split("\n"):
        raw = raw.strip()
        if not raw or raw.startswith("[صفحة ") or lesson_local._meta_line(raw):
            continue
        # a running head is dropped, never a unit or lesson title (a short contents page is all «edges»)
        if norm(raw) in repeated and not (_UNIT_RE.match(norm(raw)) or _LESSON_RE.match(norm(raw))):
            continue
        out += [x.strip() for x in _COLUMN_CUT.split(raw) if x.strip()]
    return out


def parse_toc(text: str) -> dict:
    rows = []
    for raw in _rows_of(text):
        had_page = bool(_PAGE_TAIL.search(unicodedata.normalize("NFKC", raw).translate(_INDIC))
                        or _PAGE_HEAD.match(unicodedata.normalize("NFKC", raw).translate(_INDIC)))
        bullet = bool(_BULLET.match(raw))
        title = clean_title(_BULLET.sub("", raw))
        n = norm(title)
        # the second line of a long title («الوحدة الثانية: معالجة» / «النصوص المتقدمة»): short, with no bullet,
        # no page of its own before it and no colon, right under a unit or lesson title that had no page number
        prev = rows[-1] if rows else None
        if (prev and prev["kind"] in ("unit", "lesson") and not prev["page"] and not prev.get("joined") and not bullet
                and title and len(title.split()) <= 4 and ":" not in title and n not in _UNIT_PARTS
                and not _UNIT_RE.match(n) and not _LESSON_RE.match(n) and not _is_junk(title)):
            prev.update(title=f"{prev['title']} {title}", page=had_page, joined=True)
            continue
        if _is_junk(title) or n in _UNIT_PARTS:
            continue
        if _ASSESS_RE.match(n):
            continue
        kind = "unit" if _UNIT_RE.match(n) else "lesson" if _LESSON_RE.match(n) else (
            "numbered" if _NUMBERED_RE.match(title) else "plain")
        rows.append({"title": title, "kind": kind, "page": had_page, "bullet": bullet})

    explicit = [r for r in rows if r["kind"] == "lesson"]
    lessons_named = [r for r in explicit if re.match(r"^(?:ال)?درس", norm(r["title"]))]
    if len(lessons_named) >= 3:  # the book names its lessons: a project or an activity is not one of them
        picked = lambda r: r["kind"] == "lesson" and re.match(r"^(?:ال)?درس", norm(r["title"])) is not None
        mode = "lesson-keywords"
    elif len(explicit) >= 3:
        picked = lambda r: r["kind"] == "lesson"
        mode = "lesson-keywords"
    elif sum(1 for r in rows if r["kind"] == "numbered") >= 3:
        picked = lambda r: r["kind"] == "numbered"
        mode = "numbered"
    elif sum(1 for r in rows if r["page"] and r["kind"] != "unit") >= 3:
        picked = lambda r: r["page"] and r["kind"] != "unit"
        mode = "toc-pages"
    else:
        picked = lambda r: r["kind"] in ("plain", "numbered", "lesson") and len(r["title"].split()) <= 8
        mode = "headings"

    units, lessons, seen = [], [], set()
    current = None
    for r in rows:
        if r["kind"] == "unit":
            current = {"title": r["title"], "lessons": []}
            units.append(current)
            continue
        if not picked(r):
            continue
        title = _NUMBERED_RE.sub("", r["title"]).strip() if mode == "numbered" else r["title"]
        key = (current["title"] if current else "", norm(title))  # two units may each have a lesson of one name
        if not title or key in seen:
            continue
        seen.add(key)
        lessons.append({"title": title, "unit": current["title"] if current else ""})
        if current:
            current["lessons"].append(title)
    log.info("toc parsed mode=%s rows=%d units=%d lessons=%d", mode, len(rows), len(units), len(lessons))
    return {"units": units, "lessons": lessons, "mode": mode}


def parse_days(value) -> list[int]:
    """The subject's teaching days (0 = الأحد … 4 = الخميس) from a list or "0,2"; none or bad → all five."""
    if isinstance(value, str):
        value = value.split(",")
    try:
        days = sorted({int(d) for d in value or [] if str(d).strip() != ""} & set(range(5)))
    except (TypeError, ValueError):
        days = []
    return days or list(range(5))


def review_title(unit: str) -> str:
    """«مراجعة الوحدة الأولى» for «الوحدة الأولى: تعلم الأساسيات»."""
    head = re.split(r"\s*[:：]\s*", unit.strip(), maxsplit=1)[0].strip()
    return f"مراجعة {head[:60]}"


def sequence(lessons: list[str], slots: int, days_per_lesson: int = 0, units=None, review: bool = False) -> list[str]:
    """The lessons in order, one entry per class. days_per_lesson 0 spreads them over every class of the term
    (13 lessons in 50 classes: 3 or 4 classes each); a review class follows the last lesson of each unit when
    asked and when there is room for it."""
    n = len(lessons)
    units = list(units or [""] * n) + [""] * n
    ends = [i for i in range(n) if units[i] and (i + 1 == n or units[i + 1] != units[i])] if review else []
    if n + len(ends) > slots:
        ends = []
    free = max(n, slots - len(ends))
    if days_per_lesson <= 0:
        base, extra = divmod(free, max(1, n))
        counts = [base + (1 if i < extra else 0) for i in range(n)]
    else:
        counts = [max(1, min(days_per_lesson, free // max(1, n)))] * n
    seq = []
    for i, title in enumerate(lessons):
        seq += [title] * counts[i]
        if i in ends:
            seq.append(review_title(units[i]))
    return seq


def distribute(lessons: list[str], n_weeks: int, days_per_lesson: int = 0, days=None, units=None,
               review: bool = False) -> tuple[list[list[str]], int]:
    """Lessons in order on the teaching days only; the grid stays five days wide, the other days left empty."""
    days = parse_days(days)
    nd = len(days)
    if days_per_lesson >= 5:  # «أسبوع كامل»: every teaching day of a week
        days_per_lesson = nd
    slots = n_weeks * nd
    seq = sequence(lessons, slots, days_per_lesson, units, review)
    grid_flat = [""] * slots
    overflow = 0
    if len(seq) <= slots:
        for i, t in enumerate(seq):
            grid_flat[i] = t
    else:
        per, extra = divmod(len(seq), slots)
        pos = 0
        for i in range(slots):
            take = per + (1 if i < extra else 0)
            items = list(dict.fromkeys(seq[pos:pos + take]))
            grid_flat[i] = "\n".join(items)
            pos += take
        overflow = len(seq) - slots
    grid = []
    for w in range(n_weeks):
        row = [""] * 5
        for k, d in enumerate(days):
            row[d] = grid_flat[w * nd + k]
        grid.append(row)
    return grid, overflow


SOURCE_CHARS = 20000  # the text read from the file, shown beside the lessons found in it


def extract_lessons(data: bytes, start=None, end=None) -> dict:
    ext = pdf_text.extract(data, start, end, max_pages=MAX_TOC_PAGES, min_chars=15)
    if pdf_text.letters(ext["text"]) < 20:
        raise AnalysisError(pdf_text.no_text_message(
            ext, "تعذر قراءة نص واضح من الصفحات المحددة. حدّد صفحات الفهرس بدقة أو استخدم نسخة أوضح من الملف."))
    toc = parse_toc(ext["text"])
    if not toc["lessons"]:
        raise AnalysisError("لم يتم العثور على عناوين دروس في الصفحات المحددة. جرّب تحديد صفحات الفهرس فقط.")
    toc.update({"pages": [ext["start"], ext["end"]], "warnings": ext["warnings"], "source": ext["text"][:SOURCE_CHARS],
                "ocr_pages": sum(1 for p in ext["pages"] if p["method"].startswith("ocr"))})
    return toc


def build(files, options: dict) -> dict:
    if len(files) != 1 or not files[0][0].lower().endswith(".pdf"):
        raise AnalysisError("يرجى رفع ملف PDF واحد للكتاب أو الفهرس.")
    name, data = files[0]
    log.info("start file=%s range=%s-%s", name, options.get("start_page") or "", options.get("end_page") or "")
    toc = extract_lessons(data, options.get("start_page"), options.get("end_page"))
    try:
        n_weeks = max(1, min(MAX_WEEKS, int(options.get("weeks") or DEFAULT_WEEKS)))
        dpl = max(0, min(5, int(options.get("days_per_lesson") or 0)))  # 0: spread over the whole term
    except ValueError:
        n_weeks, dpl = DEFAULT_WEEKS, 0
    titles = [l["title"] for l in toc["lessons"]]
    days = parse_days(options.get("days"))
    review = str(options.get("review", "1")).lower() not in ("0", "false", "off", "")
    grid, overflow = distribute(titles, n_weeks, dpl, days, [l["unit"] for l in toc["lessons"]], review)
    warnings = list(toc["warnings"])
    if 1 < dpl < 5 and len(titles) * dpl > n_weeks * len(days):
        warnings.append("عدد الأيام غير كافٍ لتخصيص الأيام المطلوبة لكل درس، فتم تقليلها تلقائيًا لتتسع الدروس في الأسابيع المحددة.")
    if overflow:
        warnings.append("عدد الدروس أكبر من الأيام المتاحة، فتم وضع أكثر من درس في بعض الأيام. يمكنك زيادة عدد الأسابيع أو تعديل التوزيع.")
    log.info("done file=%s lessons=%d units=%d weeks=%d days_per_lesson=%d overflow=%d ocr_pages=%d",
             name, len(titles), len(toc["units"]), n_weeks, dpl, overflow, toc["ocr_pages"])
    return {"lessons": toc["lessons"], "units": toc["units"], "grid": grid, "warnings": warnings, "source": toc["source"],
            "meta": {"file": name, "pages": toc["pages"], "ocr_pages": toc["ocr_pages"], "mode": toc["mode"]}}


def sanitize_plan(payload: dict) -> dict:
    h = payload.get("header") or {}
    header = {k: re.sub(r"\s+", " ", str(h.get(k) or "")).strip()[:150]
              for k in ("subject", "stage", "teacher", "organization", "term", "title")}
    cal = weeks(h.get("start_date"), h.get("weeks") or DEFAULT_WEEKS, h.get("calendar") or "gregorian")
    raw = payload.get("grid") or []
    grid = []
    for w in range(len(cal["weeks"])):
        row = raw[w] if w < len(raw) and isinstance(raw[w], list) else []
        grid.append([str(row[d] if d < len(row) and row[d] is not None else "").strip()[:MAX_CELL] for d in range(5)])
    return {"header": header, "calendar": cal, "grid": grid, "days": parse_days(h.get("days"))}
