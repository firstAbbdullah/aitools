import hashlib
import io
import re
import unicodedata
from collections import OrderedDict, defaultdict
from datetime import datetime, time

import llm
import storage

FIELDS = llm.FIELDS
DAYS = ["الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت"]
WORK_DAYS = DAYS[:5]
UNKNOWN_TRAINER = "غير محدد"
START_MIN = 16 * 60 + 30

_DAY_KEYS = {
    "احد": 0, "sunday": 0, "sun": 0,
    "اثنين": 1, "اثنان": 1, "اتنين": 1, "monday": 1, "mon": 1,
    "ثلاثاء": 2, "ثلاثا": 2, "tuesday": 2, "tue": 2,
    "اربعاء": 3, "اربعا": 3, "wednesday": 3, "wed": 3,
    "خميس": 4, "thursday": 4, "thu": 4,
    "جمعه": 5, "friday": 5, "fri": 5,
    "سبت": 6, "saturday": 6, "sat": 6,
}
_ORDINALS = ["اولي", "ثانيه", "ثالثه", "رابعه", "خامسه", "سادسه", "سابعه", "ثامنه", "تاسعه", "عاشره"]

HEADER_KEYS = {
    "trainer": ["اسم المدرب", "المدرب", "مدرب", "المحاضر", "الاستاذ", "المعلم", "trainer", "instructor", "teacher"],
    "day": ["اليوم", "الايام", "day"],
    "time_slot": ["الفتره", "الوقت", "التوقيت", "الحصه", "الزمن", "time", "period", "slot"],
    "level": ["الشعبه", "المستوي", "الفصل", "المجموعه", "رقم الشعبه", "level", "section", "group"],
    "subject": ["اسم المقرر", "المقرر", "الماده", "اسم الماده", "subject", "course"],
    "room": ["القاعه", "المعمل", "الغرفه", "المكان", "المبني", "room", "lab", "hall"],
    "specialty": ["التخصص", "القسم", "البرنامج", "specialty", "major", "department"],
}
_START_KEYS = {"من", "بدايه", "start", "from"}
_END_KEYS = {"الي", "نهايه", "end", "to"}

_ROOM_RE = re.compile(r"(قاعه|معمل|مختبر|ورشه|غرفه|مبني|\broom\b|\blab\b|\bhall\b)", re.I)
_TRAINER_RE = re.compile(r"^(أ|ا|م|د|م\.م)\s*[./]\s*|^(الاستاذ|المهندس|الدكتور|المدرب)\s", re.I)
_LEVEL_RE = re.compile(r"(شعبه|مستوي|فصل|مجموعه|section|level|group)", re.I)
_TIME_RE = re.compile(r"(\d{1,2})\s*[:.٫]\s*(\d{2})\s*(ص|م|am|pm|a\.m\.|p\.m\.)?", re.I)
_KV_RE = re.compile(r"^\s*(المدرب|مدرب|المقرر|الماده|القاعه|المعمل|الشعبه|المستوي|التخصص)\s*[:：]\s*(.+)$")
_DIACRITICS = re.compile(r"[ً-ْـ]")
_INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

IMAGE_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}
MAX_IMAGE_SIDE = 3072
MSG_IMAGE_UNAVAILABLE = ("قراءة الجداول من الصور غير متاحة حاليًا. "
                         "يرجى رفع الجدول بصيغة Excel أو PDF، أو المحاولة لاحقًا.")

_cache: "OrderedDict[str, list[dict]]" = OrderedDict()


class AnalysisError(Exception):
    pass


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKC", str(text or "")).translate(_INDIC)
    t = _DIACRITICS.sub("", t)
    t = re.sub("[أإآٱ]", "ا", t).replace("ة", "ه").replace("ى", "ي")
    return re.sub(r"\s+", " ", t).strip().lower()


def clean(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%H:%M") if value.year < 1901 or (value.hour or value.minute) else value.strftime("%Y-%m-%d")
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    t = unicodedata.normalize("NFKC", str(value)).replace("\r", "\n")
    return "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in t.split("\n") if ln.strip())


def day_index(text: str) -> int | None:
    t = norm(text).replace("يوم", "").strip(" :-")
    if not t or len(t) > 14:
        return None
    if t.startswith("ال"):
        t = t[2:]
    return _DAY_KEYS.get(t)


def _parse_times(text: str) -> list[tuple[int, int, str]]:
    out = []
    for h, m, mark in _TIME_RE.findall(norm(text)):
        h, m = int(h), int(m)
        if h <= 24 and m < 60:
            mk = "pm" if mark and mark[0] in "مp" else ("am" if mark else "")
            out.append((h, m, mk))
    return out


def is_time(text: str) -> bool:
    t = norm(text)
    if not t or len(t) > 40:
        return False
    if _parse_times(t):
        return True
    return any(o in t for o in _ORDINALS) and ("فتره" in t or "حصه" in t)


def _to_min(h: int, m: int, mark: str, evening: bool, has_noon: bool) -> int:
    if mark == "pm" and h < 12:
        h += 12
    elif mark == "am" and h == 12:
        h = 0
    elif not mark:
        if 1 <= h <= 6:
            h += 12
        elif 7 <= h <= 11 and evening and not has_noon:
            h += 12
    return h * 60 + m


def _fmt(mins: int) -> str:
    h, m = divmod(mins % 1440, 60)
    return f"{(h % 12) or 12:02d}:{m:02d} {'م' if h >= 12 else 'ص'}"


def normalize_slots(raw_slots: list[str]) -> dict[str, tuple[str, float]]:
    hours = [(h, mk) for s in raw_slots for h, _, mk in _parse_times(s)[:1]]
    has_noon = any(h == 12 and not mk for h, mk in hours)
    evening = any((1 <= h <= 6 and not mk) or mk == "pm" for h, mk in hours)
    out = {}
    for raw in raw_slots:
        ts = _parse_times(raw)
        if ts:
            start = _to_min(*ts[0], evening, has_noon)
            label = _fmt(start)
            if len(ts) > 1:
                end = _to_min(*ts[1], evening, has_noon)
                if end < start:
                    end += 12 * 60
                label = f"{_fmt(start)} - {_fmt(end)}"
            out[raw] = (label, float((start - START_MIN) % 1440))
        else:
            t = norm(raw)
            idx = next((i for i, o in enumerate(_ORDINALS) if o in t), None)
            if idx is None:
                d = re.search(r"\d+", t)
                idx = int(d.group()) - 1 if d else 99
            out[raw] = (clean(raw), 2000 + idx)
    return out


def order_slots(labels) -> list[str]:
    labels = list(dict.fromkeys(l for l in labels if l))
    mapping = normalize_slots(labels)
    return sorted(labels, key=lambda l: (mapping[l][1], l))


def order_days(days) -> list[str]:
    present = set(days)
    extra = sorted(d for d in present if d not in DAYS)
    return WORK_DAYS + [d for d in DAYS[5:] if d in present] + extra


def _header_field(text: str) -> str | None:
    t = norm(text).strip(" :")
    if not t or len(t) > 30:
        return None
    if t in _START_KEYS:
        return "_start"
    if t in _END_KEYS:
        return "_end"
    best, best_len = None, 0
    for field, keys in HEADER_KEYS.items():
        for k in keys:
            if (t == k or k in t) and len(k) > best_len:
                best, best_len = field, len(k)
    return best


def _is_reversed(text: str) -> bool:
    score = 0
    for word in re.findall(r"[\u0600-\u06FF\uFB50-\uFEFF]{2,}", text):
        first, last = unicodedata.name(word[0], ""), unicodedata.name(word[-1], "")
        score += ("INITIAL" in first) - ("INITIAL" in last) + ("FINAL" in last) - ("FINAL" in first)
        n = norm(word)
        score += n.startswith("ال") - n.endswith("لا")
    return score < 0


def _reverse_rtl(text: str) -> str:
    lines = []
    for line in text.split("\n"):
        toks = line.split(" ")[::-1]
        lines.append(" ".join(tok[::-1] if re.search(r"[\u0600-\u06FF\uFB50-\uFEFF]", tok) else tok for tok in toks))
    return "\n".join(lines)


MAX_PDF_PAGES = 60


def read_xlsx(data: bytes) -> list[tuple[str, list[list[str]]]]:
    from openpyxl import load_workbook
    import safety
    try:
        safety.check_xlsx(data)
    except safety.UnsafeFile as exc:
        raise AnalysisError(str(exc))
    wb = load_workbook(io.BytesIO(data), data_only=True)
    tables = []
    for ws in wb.worksheets:
        rows, cols = safety.sheet_bounds(ws)
        grid = [[clean(c) for c in row] for row in ws.iter_rows(max_row=rows, max_col=cols, values_only=True)] if rows and cols else []
        for rng in ws.merged_cells.ranges:
            v = clean(ws.cell(rng.min_row, rng.min_col).value)
            for r in range(rng.min_row - 1, min(rng.max_row, len(grid))):
                for c in range(rng.min_col - 1, min(rng.max_col, len(grid[r]))):
                    grid[r][c] = v
        tables.append((ws.title, grid))
    return tables


def read_xls(data: bytes) -> list[tuple[str, list[list[str]]]]:
    import xlrd
    try:
        book = xlrd.open_workbook(file_contents=data, formatting_info=True)
    except NotImplementedError:
        book = xlrd.open_workbook(file_contents=data)
    import safety
    tables = []
    for sh in book.sheets():
        grid = []
        for r in range(min(sh.nrows, safety.MAX_SHEET_ROWS)):
            row = []
            for c in range(min(sh.ncols, safety.MAX_SHEET_COLS)):
                cell = sh.cell(r, c)
                v = cell.value
                if cell.ctype == xlrd.XL_CELL_DATE:
                    tup = xlrd.xldate_as_tuple(v, book.datemode)
                    v = time(tup[3], tup[4]) if tup[0] == 0 else datetime(*tup)
                row.append(clean(v))
            grid.append(row)
        for r0, r1, c0, c1 in getattr(sh, "merged_cells", []):
            if r0 >= len(grid) or c0 >= len(grid[r0]):
                continue
            v = grid[r0][c0]
            for r in range(r0, min(r1, len(grid))):
                for c in range(c0, min(c1, len(grid[r]))):
                    grid[r][c] = v
        tables.append((sh.name, grid))
    return tables


def read_pdf(data: bytes) -> tuple[list[tuple[str, list[list[str]]]], str]:
    import pdfplumber
    tables, text_len = [], 0
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for pno, page in enumerate(pdf.pages[:MAX_PDF_PAGES], 1):  # a schedule never needs more; caps CPU per upload
            text = page.extract_text() or ""
            text_len += len(text.strip())
            raw_tables = page.extract_tables()
            sample = text + " ".join(str(v) for t in raw_tables for r in t for v in r if v)
            rev = _is_reversed(sample)
            fix = (lambda v: clean(_reverse_rtl(str(v).replace("\r", "\n")))) if rev else clean
            title = fix(text.split("\n")[0]) if text.strip() else ""
            for t in raw_tables:
                grid = []
                for r, row in enumerate(t):
                    out = []
                    for c, v in enumerate(row):
                        if v is None:
                            v = out[c - 1] if c > 0 else (grid[r - 1][c] if r > 0 and c < len(grid[r - 1]) else "")
                        else:
                            v = fix(v)
                        out.append(v)
                    grid.append(out)
                tables.append((title or f"صفحة {pno}", grid))
    return tables, ("text" if text_len > 20 else "scanned")


_CTX_RE = re.compile(
    r"(?:^|\s)(?:ال)?(مدرب|تخصص|شعب[ةه]|مستو[ىي]|قاع[ةه])(?=[\s:：])\s*(?:رقم)?\s*[:：]?\s*(.+)$")
_CTX_FIELDS = {"مدرب": "trainer", "تخصص": "specialty", "قاع": "room"}


def _context_from_title(text: str, ctx: dict) -> None:
    for part in re.split(r"[\n|،,]+|\s[-–]\s", text):
        m = _CTX_RE.search(unicodedata.normalize("NFKC", part).strip())
        if m:
            key, val = m.group(1), m.group(2).strip(" :-")
            field = next((f for k, f in _CTX_FIELDS.items() if key.startswith(k)), "level")
            if val:
                ctx[field] = val


def _parse_cell(text: str, known: dict) -> dict:
    out = {}
    parts = [p.strip() for p in re.split(r"\n| - | – |\|", text) if p.strip()]
    rest = []
    for p in parts:
        kv = _KV_RE.match(norm(p))
        if kv:
            key = kv.group(1)
            val = p.split(":", 1)[-1].split("：", 1)[-1].strip()
            field = ("trainer" if "مدرب" in key else "room" if key in ("القاعه", "المعمل") else
                     "level" if key in ("الشعبه", "المستوي") else "specialty" if key == "التخصص" else "subject")
            out[field] = val
            continue
        n = norm(p)
        if "room" not in out and "room" not in known and _ROOM_RE.search(n):
            out["room"] = p
        elif "level" not in out and "level" not in known and _LEVEL_RE.search(n):
            out["level"] = p
        elif "trainer" not in out and "trainer" not in known and _TRAINER_RE.search(n):
            out["trainer"] = p
        else:
            rest.append(p)
    for p in rest:
        if "subject" not in out and "subject" not in known and not re.fullmatch(r"[\w\-]*\d[\w\-]*", p):
            out["subject"] = p
        elif re.fullmatch(r"[A-Za-z]?\d{2,5}[A-Za-z]?", p):
            if "level" not in out and "level" not in known:
                out["level"] = p
            elif "room" not in out and "room" not in known:
                out["room"] = p
        elif "trainer" not in out and "trainer" not in known:
            out["trainer"] = p
        elif "subject" not in out and "subject" not in known:
            out["subject"] = p
        elif "room" not in out and "room" not in known:
            out["room"] = p
    return out


def _parse_long(grid, hr, colfield, ctx) -> list[dict]:
    entries, carry = [], {}
    for row in grid[hr + 1:]:
        if not any(row):
            continue
        if sum(1 for v in row if v) == 1 and len(set(v for v in row if v)) == 1 and not colfield.get(row.index(next(v for v in row if v))):
            _context_from_title(next(v for v in row if v), ctx)
            continue
        e = dict(ctx)
        start = end = ""
        for j, f in colfield.items():
            v = row[j] if j < len(row) else ""
            if f == "_start":
                start = v
            elif f == "_end":
                end = v
            elif v:
                e[f] = v
        if start:
            e["time_slot"] = f"{start} - {end}" if end else start
        if not (e.get("subject") or e.get("trainer")):
            continue
        for f in ("specialty", "day", "trainer", "level", "time_slot"):
            if e.get(f):
                carry[f] = e[f]
            elif f in carry:
                e[f] = carry[f]
        entries.append(e)
    return entries


def _find_long_header(grid) -> tuple[int, dict] | None:
    for i, row in enumerate(grid[:25]):
        if sum(1 for v in row if day_index(v) is not None) >= 2 or sum(1 for v in row if is_time(v)) >= 2:
            continue
        colfield = {}
        for j, v in enumerate(row):
            f = _header_field(v)
            if f and f not in colfield.values():
                colfield[j] = f
            elif f and f in colfield.values():
                prev = next(k for k, x in colfield.items() if x == f)
                if "اسم" in norm(v) and "اسم" not in norm(row[prev]):
                    del colfield[prev]
                    colfield[j] = f
        fields = set(colfield.values())
        has_time = "time_slot" in fields or "_start" in fields
        if "day" in fields and has_time and len(fields & {"trainer", "subject", "level"}) >= 1 and len(fields) >= 3:
            return i, colfield
    return None


def _parse_grid(grid, ctx0: dict) -> list[dict]:
    entries = []
    ncols = max((len(r) for r in grid), default=0)
    colday: dict[int, int] = {}
    coltime: dict[int, str] = {}
    colfield: dict[int, str] = {}
    ctx = dict(ctx0)
    for row in grid:
        row = row + [""] * (ncols - len(row))
        vals = [v for v in row if v]
        if not vals:
            continue
        distinct = list(dict.fromkeys(vals))
        days = {j: day_index(v) for j, v in enumerate(row) if v and day_index(v) is not None}
        times = {j: v for j, v in enumerate(row) if v and is_time(v)}
        if len(distinct) == 1:
            if day_index(distinct[0]) is not None:
                ctx["_day"] = day_index(distinct[0])
            elif not is_time(distinct[0]):
                _context_from_title(distinct[0], ctx)
            continue
        if len(set(days.values())) >= 2 and len(days) >= len(vals) / 2:
            colday = days
            for j, v in enumerate(row):
                if v and j not in days and _header_field(v):
                    colfield[j] = _header_field(v)
            continue
        if len(times) >= 2 and len(times) >= (len(vals) - 2) / 2:
            coltime = times
            for j, v in enumerate(row):
                if v and j not in times and j not in days:
                    f = _header_field(v)
                    if f:
                        colfield[j] = f
            continue
        if not coltime and not colday:
            hdr = {j: _header_field(v) for j, v in enumerate(row) if v}
            if sum(1 for f in hdr.values() if f) >= 2:
                colfield = {j: f for j, f in hdr.items() if f}
                continue
        rowday = next((d for j, d in days.items() if j not in coltime), ctx.get("_day"))
        rowtime = next((v for j, v in times.items() if j not in coltime), None)
        labels = {}
        for j, v in enumerate(row):
            if not v or j in coltime or (j in days and j not in colday) or (j in times):
                continue
            f = colfield.get(j)
            if f and f not in ("day", "time_slot", "_start", "_end") and j not in colday:
                labels[f] = v
        if "trainer" not in labels and "trainer" not in ctx:
            free = [v for j, v in enumerate(row) if v and j not in coltime and j not in colday and j not in colfield
                    and j not in days and j not in times]
            if len(free) == 1 and not re.fullmatch(r"\d+", free[0]):
                labels["trainer"] = free[0]
        known = {k: v for k, v in ctx.items() if not k.startswith("_")} | labels
        for j, v in enumerate(row):
            if not v or j in days or j in times:
                continue
            d = colday.get(j, rowday)
            t = coltime.get(j, rowtime)
            if d is None or t is None or (j not in coltime and j not in colday):
                continue
            if colfield.get(j) and j not in coltime:
                continue
            e = dict(known)
            e.update(_parse_cell(v, known))
            e["day"], e["time_slot"] = DAYS[d], t
            entries.append(e)
    return entries


def _table_text(grid) -> str:
    rows = ["\t".join(c.replace("\n", " / ") for c in r) for r in grid if any(r)]
    return "\n".join(rows)[:60000]


def _quality(entries: list[dict]) -> float:
    if not entries:
        return 0.0
    ok = sum(1 for e in entries if e.get("trainer") and e.get("subject"))
    return ok / len(entries)


def parse_table(title: str, grid: list[list[str]], use_ai: bool) -> tuple[list[dict], str]:
    grid = [r for r in grid if any(r)]
    if not grid:
        return [], "empty"
    ctx = {}
    _context_from_title(title, ctx)
    found = _find_long_header(grid)
    if found:
        for row in grid[:found[0]]:
            for v in dict.fromkeys(x for x in row if x):
                _context_from_title(v, ctx)
        return _parse_long(grid, found[0], found[1], ctx), "list"
    entries = _parse_grid(grid, ctx)
    if use_ai and _quality(entries) < 0.7:
        try:
            ai = llm.structure_table(_table_text(grid), hint=title)
            if ai and _quality(ai) >= _quality(entries):
                return ai, "assisted"
        except Exception as exc:
            storage.log_error("analyzer.ai_table", exc, {"title": title})
    return entries, "grid"


def _finalize(entries: list[dict]) -> list[dict]:
    raw_slots = list(dict.fromkeys(clean(e.get("time_slot", "")) for e in entries))
    slot_map = normalize_slots([s for s in raw_slots if s])
    out, seen = [], set()
    for e in entries:
        rec = {f: clean(e.get(f, "")).replace("\n", " ") for f in FIELDS}
        d = day_index(rec["day"])
        if d is None or not rec["time_slot"]:
            continue
        rec["day"] = DAYS[d]
        rec["time_slot"] = slot_map.get(clean(e.get("time_slot", "")), (rec["time_slot"], 0))[0]
        rec["trainer"] = rec["trainer"] or UNKNOWN_TRAINER
        if not (rec["subject"] or rec["trainer"] != UNKNOWN_TRAINER):
            continue
        key = tuple(rec[f] for f in FIELDS)
        if key not in seen:
            seen.add(key)
            out.append(rec)
    return out


def conflicts(entries: list[dict]) -> list[dict]:
    groups = defaultdict(list)
    for i, e in enumerate(entries):
        if e.get("trainer") and e["trainer"] != UNKNOWN_TRAINER:
            groups[(e["trainer"], e["day"], e["time_slot"])].append(i)
    out = []
    for (trainer, day, slot), idx in groups.items():
        levels = {(entries[i].get("level"), entries[i].get("subject")) for i in idx}
        if len(levels) > 1:
            out.append({"trainer": trainer, "day": day, "time_slot": slot, "indexes": idx,
                        "levels": sorted({entries[i].get("level") or entries[i].get("subject") for i in idx})})
    return out


def build_result(entries: list[dict], warnings: list[str] | None = None) -> dict:
    return {
        "entries": entries,
        "slots": order_slots(e["time_slot"] for e in entries),
        "days": order_days(e["day"] for e in entries),
        "trainers": sorted({e["trainer"] for e in entries}),
        "specialties": sorted({e["specialty"] for e in entries if e["specialty"]}),
        "conflicts": conflicts(entries),
        "warnings": warnings or [],
    }


def prepare_image(data: bytes) -> tuple[bytes, str]:
    from PIL import Image, ImageOps
    try:
        img = Image.open(io.BytesIO(data))
        fmt = (img.format or "").upper()
        img.load()
    except Exception:
        raise AnalysisError("الصورة المرفوعة غير صالحة أو تالفة.")
    if fmt not in ("PNG", "JPEG", "WEBP"):
        raise AnalysisError("صيغة الصورة غير مدعومة. الصيغ المدعومة: png، jpg، jpeg، webp")
    img = ImageOps.exif_transpose(img)
    if max(img.size) <= MAX_IMAGE_SIDE and fmt != "WEBP" and img.mode in ("RGB", "L", "RGBA", "P"):
        return data, IMAGE_TYPES["jpg" if fmt == "JPEG" else "png"]
    img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=90)
    return buf.getvalue(), "image/jpeg"


def _extract_image(name: str, data: bytes, use_ai: bool) -> list[dict]:
    if not use_ai:
        raise AnalysisError(f"«{name}»: {MSG_IMAGE_UNAVAILABLE}")
    payload, mime = prepare_image(data)
    try:
        return llm.extract_image(payload, mime)
    except Exception as exc:
        storage.log_error("analyzer.ai_image", exc, {"file": name, "mime": mime, "bytes": len(payload)})
        raise AnalysisError(f"تعذر قراءة الجدول من الصورة «{name}». تأكد من وضوح الصورة أو جرّب لاحقًا.")


def _extract_file(name: str, data: bytes, use_ai: bool) -> tuple[list[dict], list[str]]:
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    warnings = []
    if ext in IMAGE_TYPES:
        return _extract_image(name, data, use_ai), warnings
    if ext in ("xlsx", "xlsm"):
        tables = read_xlsx(data)
    elif ext == "xls":
        tables = read_xls(data)
    elif ext == "pdf":
        tables, kind = read_pdf(data)
        if kind == "scanned" or not tables:
            if not use_ai:
                raise AnalysisError(f"الملف «{name}» عبارة عن صورة ممسوحة ولا يمكن قراءته حاليًا، يرجى رفع نسخة Excel أو PDF نصي.")
            return llm.extract_pdf(data), warnings
    else:
        raise AnalysisError(f"صيغة الملف «{name}» غير مدعومة. الصيغ المدعومة: xlsx, xls, pdf, png, jpg, jpeg, webp")
    entries = []
    for title, grid in tables:
        found, _ = parse_table(title, grid, use_ai)
        entries.extend(found)
    if not entries and ext == "pdf" and use_ai:
        entries = llm.extract_pdf(data)
    return entries, warnings


def analyze(files: list[tuple[str, bytes]]) -> dict:
    use_ai = llm.available()
    raw, warnings = [], []
    for name, data in files:
        key = hashlib.sha256(data).hexdigest() + str(use_ai)
        try:
            if key in _cache:
                found = _cache[key]
            else:
                found, w = _extract_file(name, data, use_ai)
                warnings.extend(w)
                _cache[key] = found
                while len(_cache) > 50:
                    _cache.popitem(last=False)
        except AnalysisError as exc:
            warnings.append(str(exc))
            continue
        except Exception as exc:
            storage.log_error("analyzer.file", exc, {"file": name})
            warnings.append(f"تعذر قراءة الملف «{name}». تأكد من سلامة الملف وصيغته.")
            continue
        if not found:
            warnings.append(f"لم يتم العثور على حصص في الملف «{name}». تأكد من احتواء الملف على جدول بالأيام والفترات.")
        raw.extend(found)
    entries = _finalize(raw)
    if not entries:
        raise AnalysisError(" ".join(warnings) or "لم يتم العثور على بيانات قابلة للتنظيم في الملفات المرفوعة.")
    if any(e["trainer"] == UNKNOWN_TRAINER for e in entries):
        warnings.append("بعض الحصص بدون اسم مدرب وتم وضعها تحت «غير محدد»، يمكنك تعديلها من المعاينة.")
    return build_result(entries, warnings)


def sanitize(entries) -> list[dict]:
    out = []
    for e in entries or []:
        if isinstance(e, dict):
            rec = {f: clean(e.get(f, ""))[:300].replace("\n", " ") for f in FIELDS}
            if rec["day"] and rec["time_slot"]:
                rec["trainer"] = rec["trainer"] or UNKNOWN_TRAINER
                out.append(rec)
    return out[:20000]
