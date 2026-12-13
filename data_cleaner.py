"""Excel / CSV data organiser: read a sheet, clean it with pandas and export it with openpyxl.

Everything runs locally in Python. An uploaded file is parsed once and kept in a short-lived
disk cache under an unguessable token, so the page can re-run the cleaning on every option
change without sending the file again.
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import secrets
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import pandas as pd

import safety
import storage
import tempfiles
from analyzer import AnalysisError

MAX_ROWS = 100_000
MAX_COLS = 200
MAX_CELLS = 2_000_000
PREVIEW_ROWS = 15
PREVIEW_CHARS = 160
CACHE_TTL = 3 * 3600
CACHE_MAX_BYTES = 600 * 1024 * 1024
CACHE_DIR = storage.DATA_DIR / "cache" / "data_cleaner"
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,48}$")
EXPIRED_MSG = "انتهت صلاحية الملف المرفوع (يُحتفظ به 3 ساعات)، ارفعه مرة أخرى."

ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
TO_LATIN = str.maketrans(ARABIC_DIGITS + PERSIAN_DIGITS + "٫٬", "0123456789" * 2 + ".,")
TO_ARABIC = str.maketrans("0123456789", ARABIC_DIGITS)
INVISIBLE_RE = re.compile("[​‌‍‎‏‪-‮⁦-⁩﻿]")
SPACES_RE = re.compile(r"[^\S\n]+")
LATIN_TEXT_RE = re.compile(r"[A-Za-z@/:\\]")
PHONE_NAME_RE = re.compile(r"جوال|هاتف|موبايل|محمول|اتصال|phone|mobile|tel|cell|whats", re.I)
DATE_NAME_RE = re.compile(r"تاريخ|ميلاد|date|birth|dob", re.I)
ENCODING_LABEL = {"utf-8-sig": "UTF-8 (مع BOM)", "utf-8": "UTF-8", "utf-16": "UTF-16", "cp1256": "Windows-1256"}
DELIMITER_LABEL = {",": "فاصلة ,", ";": "فاصلة منقوطة ;", "\t": "مسافة جدولة (Tab)", "|": "خط عمودي |", "؛": "فاصلة منقوطة عربية ؛"}

DEFAULT_OPTIONS = {
    "header_row": 0, "drop_empty_rows": False, "drop_empty_cols": False,
    "dedupe": "none", "dedupe_col": "", "keep": "first",
    "trim": False, "collapse": False, "digits": "keep",
    "phone_cols": [], "phone_format": "local", "date_cols": [], "date_format": "iso",
    "sort_col": "", "sort_dir": "asc", "columns": [],
}


# ---------------------------------------------------------------- reading

def _decode(data: bytes) -> tuple[str, str]:
    """Text of a CSV file and the encoding it was written in (Arabic files are often Windows-1256)."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace"), "utf-8-sig"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace"), "utf-16"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    return data.decode("cp1256", errors="replace"), "cp1256"


def _delimiter(text: str) -> str:
    sample = "\n".join(text.splitlines()[:40])[:20000]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|؛").delimiter
    except csv.Error:
        lines = [ln for ln in sample.splitlines() if ln.strip()][:20] or [""]
        scores = {d: min(ln.count(d) for ln in lines) for d in ",;\t|؛"}
        best = max(scores, key=scores.get)
        return best if scores[best] > 0 else ","


def _grid_from_rows(rows) -> pd.DataFrame:
    out, width = [], 0
    for row in rows:
        if len(out) > MAX_ROWS + 50:
            raise AnalysisError(f"الملف يحتوي على أكثر من {MAX_ROWS:,} صف؛ قسّمه إلى ملفات أصغر ثم ارفعه.".replace(",", "٬"))
        row = [_cell_text(v) for v in row]
        while row and row[-1] == "":
            row.pop()
        width = max(width, len(row))
        if width > MAX_COLS:
            raise AnalysisError(f"الملف يحتوي على أكثر من {MAX_COLS} عمودًا، وهذا أكثر مما تدعمه الأداة.")
        out.append(row)
    while out and not any(out[-1]):
        out.pop()
    if not out or width == 0:
        raise AnalysisError("لم نجد أي بيانات في الملف أو في ورقة العمل المختارة.")
    if len(out) * width > MAX_CELLS:
        raise AnalysisError("حجم البيانات كبير جدًا (أكثر من مليوني خلية)؛ قسّم الملف إلى ملفات أصغر.")
    return pd.DataFrame([r + [""] * (width - len(r)) for r in out], dtype=object).astype(str)


def _cell_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (pd.Timestamp, datetime)):
        if pd.isna(v):
            return ""
        return v.strftime("%Y-%m-%d") if (v.hour, v.minute, v.second) == (0, 0, 0) else v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return ""
        if v.is_integer() and abs(v) < 1e15:
            return str(int(v))
        return ("%.10f" % v).rstrip("0").rstrip(".")
    try:
        if pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    return str(v)


def read_source(name: str, data: bytes) -> dict:
    """Parse an upload into raw grids (no header yet). Returns meta + {sheet name: DataFrame}."""
    ext = name.lower().rsplit(".", 1)[-1]
    if ext == "csv":
        text, enc = _decode(data)
        delim = _delimiter(text)
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delim)
        try:
            grid = _grid_from_rows(reader)
        except csv.Error:
            raise AnalysisError("تعذر قراءة ملف CSV؛ تأكد من أنه ملف نصي مفصول بفواصل.")
        return {"kind": "csv", "encoding": enc, "delimiter": delim, "sheets": ["البيانات"], "grids": {0: grid}}
    if ext not in ("xlsx", "xls"):
        raise AnalysisError("صيغة الملف غير مدعومة؛ ارفع ملف Excel (xlsx أو xls) أو CSV.")
    if ext == "xlsx":
        import safety
        try:
            safety.check_xlsx(data)
        except safety.UnsafeFile as exc:
            raise AnalysisError(str(exc))
    try:
        book = pd.ExcelFile(io.BytesIO(data), engine="openpyxl" if ext == "xlsx" else "xlrd")
    except Exception:
        raise AnalysisError("تعذر فتح ملف Excel؛ تأكد من أنه سليم وغير محمي بكلمة مرور.")
    with book:
        sheets = [str(s) for s in book.sheet_names]
        if not sheets:
            raise AnalysisError("ملف Excel لا يحتوي على أي ورقة عمل.")
        return {"kind": ext, "encoding": "", "delimiter": "", "sheets": sheets, "book": data}


def _sheet_grid(meta: dict, data: bytes, index: int) -> pd.DataFrame:
    engine = "openpyxl" if meta["kind"] == "xlsx" else "xlrd"
    try:
        raw = pd.read_excel(io.BytesIO(data), sheet_name=index, header=None, dtype=object, engine=engine,
                            nrows=MAX_ROWS + 60)
    except Exception:
        raise AnalysisError("تعذر قراءة ورقة العمل المختارة.")
    return _grid_from_rows(raw.itertuples(index=False, name=None))


# ---------------------------------------------------------------- cache

def _cache() -> tempfiles.Cache:
    """This tool's cache, registered with the shared sweeper (re-read so the limits can be changed at runtime)."""
    return tempfiles.register("data_cleaner", CACHE_DIR, CACHE_TTL, CACHE_MAX_BYTES, ('json',))


def _clean_cache() -> None:
    tempfiles.sweep(_cache())


_cache()  # known to the background sweeper from the start


def _cache_path(token: str, suffix: str) -> Path:
    if not isinstance(token, str) or not _TOKEN_RE.match(token):
        raise ValueError(EXPIRED_MSG)
    path = safety.contained(CACHE_DIR, CACHE_DIR / f"{token}.{suffix}")
    if path is None:
        raise ValueError(EXPIRED_MSG)
    return path


def _write_pickle(path: Path, grid: pd.DataFrame) -> None:
    buf = io.BytesIO()
    grid.to_pickle(buf, compression=None)
    tempfiles.write_atomic(path, buf.getvalue())


def _store(name: str, data: bytes, src: dict) -> str:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _clean_cache()
    token = secrets.token_urlsafe(24)
    meta = {k: src[k] for k in ("kind", "encoding", "delimiter", "sheets")} | {"name": name}
    if "book" in src:
        tempfiles.write_atomic(_cache_path(token, "src"), data)
    for idx, grid in src.get("grids", {}).items():
        _write_pickle(_cache_path(token, f"{idx}.pkl"), grid)
    tempfiles.write_atomic(_cache_path(token, "json"), json.dumps(meta, ensure_ascii=False))
    return token


def _meta(token: str) -> dict:
    path = _cache_path(token, "json")
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(EXPIRED_MSG)
    path.touch()
    return meta


def _grid(token: str, meta: dict, sheet: int) -> pd.DataFrame:
    if not 0 <= sheet < len(meta["sheets"]):
        raise ValueError("ورقة العمل المختارة غير موجودة في الملف.")
    pkl = _cache_path(token, f"{sheet}.pkl")
    if pkl.exists():
        pkl.touch()
        return pd.read_pickle(pkl)  # written by this module only, under a random token
    src = _cache_path(token, "src")
    if not src.exists():
        raise ValueError(EXPIRED_MSG)
    try:
        grid = _sheet_grid(meta, src.read_bytes(), sheet)
    except AnalysisError as exc:
        raise ValueError(str(exc))
    _write_pickle(pkl, grid)
    return grid


# ---------------------------------------------------------------- header & table

def _blank(df: pd.DataFrame) -> pd.DataFrame:
    return df.apply(lambda s: s.str.replace(INVISIBLE_RE, "", regex=True).str.strip().eq(""))


def guess_header(grid: pd.DataFrame) -> int:
    """Index of the header row: skip title rows that fill only a cell or two above the table."""
    filled = (~_blank(grid.head(12))).sum(axis=1).tolist()
    best = max(filled) if filled else 0
    for i, n in enumerate(filled):
        if n and n >= max(2, math.ceil(best * 0.5)):
            return i
    return next((i for i, n in enumerate(filled) if n), 0)


def unique_names(values) -> list[str]:
    names, seen = [], {}
    for i, v in enumerate(values):
        base = SPACES_RE.sub(" ", INVISIBLE_RE.sub("", str(v))).strip()[:80] or f"عمود {i + 1}"
        name, k = base, 2
        while name.casefold() in seen:
            name, k = f"{base} ({k})", k + 1
        seen[name.casefold()] = True
        names.append(name)
    return names


def table(grid: pd.DataFrame, header_row: int) -> tuple[pd.DataFrame, int]:
    """DataFrame with the chosen row as column names (header_row is 1-based; 0 = detect)."""
    idx = header_row - 1 if header_row and 0 < header_row <= min(len(grid), 50) else guess_header(grid)
    df = grid.iloc[idx + 1:].reset_index(drop=True)
    df.columns = unique_names(grid.iloc[idx].tolist())
    return df, idx + 1


# ---------------------------------------------------------------- cleaning helpers

@lru_cache(maxsize=200_000)
def phone_value(value: str, fmt: str) -> tuple[str, bool]:
    """Saudi mobile numbers in one format (05XXXXXXXX or +9665XXXXXXXX). Returns (value, recognised)."""
    raw = value.translate(TO_LATIN).strip()
    if not raw:
        return value, True
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("00"):
        digits = digits[2:]
    national = ""
    if digits.startswith("9665") and len(digits) == 12:
        national = digits[3:]
    elif digits.startswith("5") and len(digits) == 9:
        national = digits
    elif digits.startswith("05") and len(digits) == 10:
        national = digits[1:]
    if national:
        return ("+966" + national if fmt == "intl" else "0" + national), True
    cleaned = ("+" if raw.startswith(("+", "00")) else "") + digits
    return (cleaned if digits else value), False


_DATE_YMD = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::\d{2}(?:\.\d+)?)?)?$")
_DATE_DMY = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})(?:[ T](\d{1,2}):(\d{2})(?::\d{2})?)?$")


@lru_cache(maxsize=200_000)
def date_value(value: str, fmt: str) -> tuple[str, bool]:
    """Unify a date to YYYY-MM-DD (or DD/MM/YYYY). Day comes first in d/m/y, as is usual in Arabic sheets.
    Hijri dates (years 1300-1500) are re-formatted without calendar checks."""
    raw = value.translate(TO_LATIN).strip().rstrip("هـم ").strip()
    if not raw:
        return value, True
    y = mo = d = None
    hh = mm = None
    m = _DATE_YMD.match(raw)
    if m:
        y, mo, d, hh, mm = int(m[1]), int(m[2]), int(m[3]), m[4], m[5]
    else:
        m = _DATE_DMY.match(raw)
        if m:
            d, mo, y, hh, mm = int(m[1]), int(m[2]), int(m[3]), m[4], m[5]
            if mo > 12 and d <= 12:  # month/day/year
                d, mo = mo, d
        elif re.fullmatch(r"\d{5}(\.0+)?", raw) and 20000 <= float(raw) <= 80000:  # Excel serial number
            dt = date(1899, 12, 30) + timedelta(days=int(float(raw)))
            y, mo, d = dt.year, dt.month, dt.day
    if y is None or not (1 <= mo <= 12 and 1 <= d <= 31):
        return value, False
    if 1300 <= y <= 1500:
        if d > 30:
            return value, False
    else:
        try:
            date(y, mo, d)
        except ValueError:
            return value, False
    text = f"{y:04d}-{mo:02d}-{d:02d}" if fmt == "iso" else f"{d:02d}/{mo:02d}/{y:04d}"
    if hh is not None and (int(hh), int(mm)) != (0, 0):
        text += f" {int(hh):02d}:{mm}"
    return text, True


def _map_unique(s: pd.Series, fn, *args) -> tuple[pd.Series, int, int]:
    """Apply fn to each distinct value. Returns (series, changed cells, unrecognised non-empty cells)."""
    results = {v: fn(v, *args) for v in s.unique()}
    new = s.map({k: r[0] for k, r in results.items()})
    bad = s.map({k: (not r[1]) for k, r in results.items()}).astype(bool)
    return new, int((new != s).sum()), int(bad.sum())


def _numeric_key(s: pd.Series) -> pd.Series | None:
    text = s.str.translate(TO_LATIN).str.replace(",", "", regex=False).str.strip()
    nums = pd.to_numeric(text, errors="coerce")
    filled = text.ne("").sum()
    return nums if filled and nums.notna().sum() >= 0.8 * filled else None


def column_kinds(df: pd.DataFrame) -> dict[str, str]:
    """A light guess per column (phone / date / number / text) used to suggest options in the page."""
    kinds = {}
    for col in df.columns:
        s = df[col]
        sample = s[s.str.strip().ne("")].head(200)
        if sample.empty:
            kinds[col] = "empty"
            continue
        if PHONE_NAME_RE.search(col) or sum(phone_value(v, "local")[1] and len(re.sub(r"\D", "", v.translate(TO_LATIN))) >= 9
                                            for v in sample) >= 0.8 * len(sample):
            kinds[col] = "phone"
        elif DATE_NAME_RE.search(col) or sum(date_value(v, "iso")[1] for v in sample) >= 0.8 * len(sample):
            kinds[col] = "date"
        elif _numeric_key(sample) is not None:
            kinds[col] = "number"
        else:
            kinds[col] = "text"
    return kinds


def _as_list(value) -> list[str]:
    return [str(v) for v in value] if isinstance(value, list) else []


def normalize_options(raw: dict | None) -> dict:
    o = dict(DEFAULT_OPTIONS)
    raw = raw if isinstance(raw, dict) else {}
    for k in ("drop_empty_rows", "drop_empty_cols", "trim", "collapse"):
        o[k] = bool(raw.get(k))
    try:
        o["header_row"] = max(0, min(50, int(raw.get("header_row") or 0)))
    except (TypeError, ValueError):
        o["header_row"] = 0
    choose = lambda key, allowed: raw.get(key) if raw.get(key) in allowed else DEFAULT_OPTIONS[key]
    o["dedupe"] = choose("dedupe", ("none", "row", "column"))
    o["keep"] = choose("keep", ("first", "last"))
    o["digits"] = choose("digits", ("keep", "latin", "arabic"))
    o["phone_format"] = choose("phone_format", ("local", "intl"))
    o["date_format"] = choose("date_format", ("iso", "dmy"))
    o["sort_dir"] = choose("sort_dir", ("asc", "desc"))
    o["dedupe_col"] = str(raw.get("dedupe_col") or "")
    o["sort_col"] = str(raw.get("sort_col") or "")
    o["phone_cols"] = _as_list(raw.get("phone_cols"))[:MAX_COLS]
    o["date_cols"] = _as_list(raw.get("date_cols"))[:MAX_COLS]
    cols = []
    for c in (raw.get("columns") if isinstance(raw.get("columns"), list) else [])[:MAX_COLS]:
        if isinstance(c, dict) and isinstance(c.get("name"), str):
            cols.append({"name": c["name"], "keep": c.get("keep", True) is not False,
                         "rename": str(c.get("rename") or "")[:80]})
    o["columns"] = cols
    return o


def clean(df: pd.DataFrame, o: dict) -> tuple[pd.DataFrame, dict]:
    """Apply the chosen options in a fixed order. Returns the new table and what changed."""
    rep = {"trimmed": 0, "digits": 0, "phones": 0, "phones_bad": 0, "dates": 0, "dates_bad": 0,
           "empty_rows": 0, "empty_cols": 0, "duplicates": 0, "excluded": 0, "renamed": 0, "sorted": False}
    df = df.copy()
    cols = list(df.columns)

    # 1) text and digits
    if o["trim"] or o["collapse"] or o["digits"] != "keep":
        for col in cols:
            s = old = df[col]
            if o["trim"]:
                s = s.str.replace(INVISIBLE_RE, "", regex=True).str.strip()
            if o["collapse"]:
                s = s.str.replace(SPACES_RE, " ", regex=True)
            changed_text = s != old
            rep["trimmed"] += int(changed_text.sum())
            if o["digits"] == "latin":
                d = s.str.translate(TO_LATIN)
            elif o["digits"] == "arabic":  # leave e-mails, links and Latin codes alone
                d = s.where(s.str.contains(LATIN_TEXT_RE), s.str.translate(TO_ARABIC))
            else:
                d = s
            rep["digits"] += int((d != s).sum())
            df[col] = d

    # 2) phones and dates in the columns the user picked
    for col in (c for c in o["phone_cols"] if c in df.columns):
        df[col], changed, bad = _map_unique(df[col], phone_value, o["phone_format"])
        rep["phones"] += changed
        rep["phones_bad"] += bad
    for col in (c for c in o["date_cols"] if c in df.columns):
        df[col], changed, bad = _map_unique(df[col], date_value, o["date_format"])
        if o["digits"] == "arabic":
            df[col] = df[col].str.translate(TO_ARABIC)
        rep["dates"] += changed
        rep["dates_bad"] += bad

    # 3) empty rows / columns
    if o["drop_empty_rows"] or o["drop_empty_cols"]:
        blank = _blank(df)
        if o["drop_empty_rows"]:
            keep = ~blank.all(axis=1)
            rep["empty_rows"] = int((~keep).sum())
            df, blank = df[keep], blank[keep]
        if o["drop_empty_cols"] and len(df.columns):
            empty = [c for c in df.columns if blank[c].all()]
            rep["empty_cols"] = len(empty)
            df = df.drop(columns=empty)

    # 4) duplicates
    if o["dedupe"] == "row" and len(df):
        key = df.apply(lambda s: s.str.strip().str.casefold())
        filled = ~_blank(df).all(axis=1)
        dup = pd.Series(False, index=df.index)
        dup[filled] = key[filled].duplicated(keep=o["keep"])
        rep["duplicates"] = int(dup.sum())
        df = df[~dup]
    elif o["dedupe"] == "column" and o["dedupe_col"] not in df.columns:
        rep["dedupe_missing"] = True  # nothing is removed until a column is chosen
    elif o["dedupe"] == "column":
        key = df[o["dedupe_col"]].str.replace(INVISIBLE_RE, "", regex=True).str.strip().str.translate(TO_LATIN).str.casefold()
        filled = key.ne("")
        dup = pd.Series(False, index=df.index)
        dup[filled] = key[filled].duplicated(keep=o["keep"])
        rep["duplicates"] = int(dup.sum())
        df = df[~dup]

    return _finish(df, o, rep)


def _finish(df: pd.DataFrame, o: dict, rep: dict) -> tuple[pd.DataFrame, dict]:
    # 5) sort (numbers numerically, text alphabetically, empty cells last)
    if o["sort_col"] in df.columns and len(df) > 1:
        s = df[o["sort_col"]]
        nums = _numeric_key(s)
        key = nums if nums is not None else s.str.strip().str.casefold().where(s.str.strip().ne(""), None)
        order = key.sort_values(ascending=o["sort_dir"] == "asc", na_position="last", kind="stable").index
        df = df.loc[order]
        rep["sorted"] = True

    # 6) choose, order and rename columns
    if o["columns"]:
        listed = [c for c in o["columns"] if c["name"] in df.columns]
        names = {c["name"] for c in listed}
        plan = listed + [{"name": c, "keep": True, "rename": ""} for c in df.columns if c not in names]
        kept = [c for c in plan if c["keep"]]
        if not kept:
            raise ValueError("يجب إبقاء عمود واحد على الأقل.")
        rep["excluded"] = len(plan) - len(kept)
        df = df[[c["name"] for c in kept]]
        new = unique_names([c["rename"].strip() or c["name"] for c in kept])
        rep["renamed"] = sum(1 for c, n in zip(kept, new) if n != c["name"])
        df.columns = new

    return df.reset_index(drop=True), rep


# ---------------------------------------------------------------- stats & preview

def source_stats(df: pd.DataFrame) -> dict:
    blank = _blank(df)
    empty_rows = blank.all(axis=1)
    filled = df[~empty_rows]
    dups = int(filled.apply(lambda s: s.str.strip().str.casefold()).duplicated().sum()) if len(filled) else 0
    return {"rows": int(len(df)), "cols": int(len(df.columns)), "empty_rows": int(empty_rows.sum()),
            "empty_cols": int(blank.all(axis=0).sum()) if len(df) else int(len(df.columns)), "duplicates": dups}


def preview(df: pd.DataFrame) -> dict:
    head = df.head(PREVIEW_ROWS)
    rows = [[v if len(v) <= PREVIEW_CHARS else v[:PREVIEW_CHARS] + "…" for v in r] for r in head.itertuples(index=False, name=None)]
    return {"columns": list(df.columns), "rows": rows}


def _columns_info(df: pd.DataFrame) -> list[dict]:
    kinds = column_kinds(df)
    info = []
    for col in df.columns:
        s = df[col]
        sample = next((v for v in s.head(50) if v.strip()), "")
        info.append({"name": col, "kind": kinds[col], "filled": int(s.str.strip().ne("").sum()),
                     "sample": sample[:60]})
    return info


def _source_view(token: str, meta: dict, sheet: int, df: pd.DataFrame, header_at: int) -> dict:
    return {"token": token, "name": meta["name"], "kind": meta["kind"],
            "encoding": ENCODING_LABEL.get(meta["encoding"], meta["encoding"]),
            "delimiter": DELIMITER_LABEL.get(meta["delimiter"], meta["delimiter"]),
            "sheets": meta["sheets"], "sheet": sheet, "header_row": header_at,
            "columns": _columns_info(df), "stats": source_stats(df), "before": preview(df)}


def build(files: list[tuple[str, bytes]], options: dict) -> dict:
    """Process step: parse the upload, keep it in the cache and describe the chosen sheet."""
    name, data = files[0]
    src = read_source(name, data)
    sheet = 0
    if src["kind"] != "csv":
        try:
            sheet = max(0, min(len(src["sheets"]) - 1, int(options.get("sheet") or 0)))
        except ValueError:
            sheet = 0
        src["grids"] = {}
        # start on the chosen sheet, or the first one that has data
        for i in [sheet] + [j for j in range(len(src["sheets"])) if j != sheet]:
            try:
                src["grids"] = {i: _sheet_grid(src, data, i)}
                sheet = i
                break
            except AnalysisError as exc:
                if "لم نجد" not in str(exc):
                    raise
        if not src["grids"]:
            raise AnalysisError("لم نجد أي بيانات في أوراق العمل.")
        src["book"] = data
    token = _store(name, data, src)
    meta = _meta(token)
    df, header_at = table(src["grids"][sheet], 0)
    view = _source_view(token, meta, sheet, df, header_at)
    view["after"], view["report"] = view["before"], {}
    view["after_stats"] = {"rows": view["stats"]["rows"], "cols": view["stats"]["cols"]}
    return view


def run(payload: dict) -> tuple[dict, int, pd.DataFrame, pd.DataFrame, dict, int]:
    token = payload.get("token")
    meta = _meta(token)
    try:
        sheet = int(payload.get("sheet") or 0)
    except (TypeError, ValueError):
        sheet = 0
    o = normalize_options(payload.get("options"))
    try:
        grid = _grid(token, meta, sheet)
    except AnalysisError as exc:
        raise ValueError(str(exc))
    df, header_at = table(grid, o["header_row"])
    out, rep = clean(df, o)
    return meta, sheet, df, out, rep, header_at


def preview_action(payload: dict) -> dict:
    meta, sheet, df, out, rep, header_at = run(payload)
    view = _source_view(payload["token"], meta, sheet, df, header_at)
    view.update({"after": preview(out), "report": rep, "after_stats": {"rows": int(len(out)), "cols": int(len(out.columns))}})
    return view


# ---------------------------------------------------------------- export

ACCENT, ACCENT_DARK, STRIPE, GRID, INK, MUTED = "164E3B", "0E3829", "F3F7F4", "D9E2DC", "1F1D1A", "6E675D"
_NUMBER_RE = re.compile(r"^-?(?:0|[1-9]\d{0,8})(?:\.\d{1,8})?$")  # longer integers (IDs, phones) stay text
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FORMULA_START = ("=", "@", "\t", "\r")


def _safe_text(v: str) -> str:
    """Spreadsheet apps run cells that start with = + - @ as formulas; keep such text as text."""
    if v.startswith(_FORMULA_START) or (v[:1] in "+-" and len(v) > 1 and not re.match(r"[+-][\d.\s(]", v)):
        return "'" + v
    return v


def _width(s: pd.Series, title: str) -> float:
    longest = max([len(title)] + [len(line) for v in s.head(5000) for line in v.split("\n")]) if len(s) else len(title)
    return round(min(60, max(9, longest * 1.18 + 3)), 1)


def _col_letter(n: int) -> str:
    from openpyxl.utils import get_column_letter
    return get_column_letter(n)


def to_excel(df: pd.DataFrame, header: dict, logo: bytes | None, date_cols: set[str]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.views import Pane, Selection

    import branding
    from branding import logo_image as _logo_image

    wb = Workbook(write_only=True)
    ident = branding.Identity(header.get("title") or "بيانات منظمة", header.get("organization") or "", header.get("author") or "")
    branding.xl_properties(wb, ident, "بيانات منظمة")
    ws = wb.create_sheet(re.sub(r"[\[\]:*?/\\']", " ", header.get("sheet") or "البيانات").strip()[:31] or "البيانات")
    ws.sheet_view.rightToLeft = True
    ws.sheet_view.zoomScale = 110
    ncol = max(1, len(df.columns))
    last = _col_letter(ncol)
    for i, col in enumerate(df.columns, 1):
        ws.column_dimensions[_col_letter(i)].width = _width(df[col], col)
    ps = ws.page_setup
    ps.orientation = "landscape" if ncol > 5 else "portrait"
    ps.paperSize = "9"  # A4
    ps.fitToWidth, ps.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.oddFooter.center.text = "صفحة &P من &N"
    if header.get("show"):
        ws.oddFooter.right.text = branding.clip(ident.title, 60).replace("&", "&&")
        if ident.organization:
            ws.oddFooter.left.text = branding.clip(ident.organization, 60).replace("&", "&&")

    right = Alignment(horizontal="right", vertical="center", readingOrder=2)
    row = 0
    # write-only sheets ignore ws.freeze_panes, so the frozen header pane is set on the view itself
    head_at = (4 + (1 if logo else 0)) if header.get("show") else 1
    view = ws.sheet_view
    view.pane = Pane(xSplit=0, ySplit=head_at, topLeftCell=f"A{head_at + 1}", activePane="bottomLeft", state="frozen")
    view.selection = [Selection(pane="bottomLeft", activeCell=f"A{head_at + 1}", sqref=f"A{head_at + 1}")]

    def put(values, *, font=None, height=None, fill=None, align=right):
        nonlocal row
        cells = []
        for v in values:
            c = WriteOnlyCell(ws, value=v)
            if font: c.font = font
            if fill: c.fill = fill
            if align: c.alignment = align
            cells.append(c)
        if height:
            ws.row_dimensions[row + 1].height = height
        ws.append(cells)
        row += 1

    if header.get("show"):
        if logo:
            buf, _, h = _logo_image(logo, 60, 200)
            img = XLImage(buf)
            img.anchor = "A1"
            ws.add_image(img)
            put([""], height=h * 0.78 + 8)
        put([header.get("title") or "بيانات منظمة"], font=Font(name="Arial", size=16, bold=True, color=ACCENT), height=28)
        info = [f"{k}: {v}" for k, v in (("الجهة", header.get("organization")), ("إعداد", header.get("author")),
                                          ("التاريخ", date.today().strftime("%Y-%m-%d")),
                                          ("عدد السجلات", f"{len(df):,}".replace(",", "٬"))) if v]
        put(["    |    ".join(info)], font=Font(name="Arial", size=10, color=MUTED), height=18)
        put([""], height=8)

    thin = Side(style="thin", color=ACCENT_DARK)
    head_style = dict(font=Font(name="Arial", size=11, bold=True, color="FFFFFF"),
                      fill=PatternFill("solid", fgColor=ACCENT),
                      border=Border(left=thin, right=thin, top=thin, bottom=thin),
                      alignment=Alignment(horizontal="center", vertical="center", wrap_text=True, readingOrder=2))
    cells = []
    for col in (df.columns if len(df.columns) else ["البيانات"]):
        c = WriteOnlyCell(ws, value=str(col))
        c.data_type = "s"
        for k, v in head_style.items():
            setattr(c, k, v)
        cells.append(c)
    ws.row_dimensions[head_at].height = 24
    ws.append(cells)
    row += 1

    date_idx = {i for i, c in enumerate(df.columns) if c in date_cols}
    for values in df.itertuples(index=False, name=None):
        out = []
        for i, v in enumerate(values):
            if not v:
                out.append(None)
            elif i in date_idx and _ISO_DATE_RE.match(v):
                try:
                    c = WriteOnlyCell(ws, value=datetime.strptime(v, "%Y-%m-%d"))
                    c.number_format = "yyyy-mm-dd"
                    out.append(c)
                except ValueError:
                    out.append(v)
            elif _NUMBER_RE.match(v):
                out.append(float(v) if "." in v else int(v))
            elif v.startswith(_FORMULA_START) or v[:1] in "+-":
                c = WriteOnlyCell(ws, value=v)
                c.data_type = "s"  # stored as plain text, never run as a formula
                out.append(c)
            else:
                out.append(v)
        ws.append(out)
    end = head_at + max(len(df), 1)
    ws.auto_filter.ref = f"A{head_at}:{last}{end}"
    ws.print_title_rows = f"{head_at}:{head_at}"
    if len(df):
        line = Side(style="thin", color=GRID)
        rng = f"A{head_at + 1}:{last}{end}"
        ws.conditional_formatting.add(rng, FormulaRule(formula=[f"MOD(ROW()-{head_at},2)=0"],
                                                       fill=PatternFill("solid", bgColor=STRIPE, fgColor=STRIPE),
                                                       border=Border(bottom=line, left=line, right=line)))
        ws.conditional_formatting.add(rng, FormulaRule(formula=[f"MOD(ROW()-{head_at},2)=1"],
                                                       border=Border(bottom=line, left=line, right=line)))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_csv(df: pd.DataFrame) -> bytes:
    out = io.StringIO(newline="")
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow([_safe_text(str(c)) for c in df.columns])
    for values in df.itertuples(index=False, name=None):
        w.writerow([_safe_text(v) if v else "" for v in values])
    return out.getvalue().encode("utf-8-sig")


def export(payload: dict, fmt: str, logo: bytes | None) -> tuple[bytes, str]:
    content, ext, _ = export_with_summary(payload, fmt, logo)
    return content, ext


def summary(df: pd.DataFrame, out: pd.DataFrame, rep: dict) -> dict:
    """What the exported table holds and what was changed or could not be read."""
    import branding
    facts = [("الصفوف", f"{len(out):,} من {len(df):,}".replace(",", "٬")), ("الأعمدة", str(len(out.columns)))]
    removed = rep["empty_rows"] + rep["duplicates"]
    if removed:
        facts.append(("المحذوف", branding.rows_text(removed)))
    warnings = []
    if rep["phones_bad"]:
        warnings.append(f"{rep['phones_bad']} من أرقام الجوال لم يُتعرَّف عليها فبقيت كما هي.")
    if rep["dates_bad"]:
        warnings.append(f"{rep['dates_bad']} من التواريخ لم يُتعرَّف عليها فبقيت كما هي.")
    if not len(out):
        warnings.append("لا توجد صفوف بيانات بعد التنظيف؛ يحتوي الملف على العناوين فقط.")
    return {"facts": facts, "warnings": warnings}


def export_with_summary(payload: dict, fmt: str, logo: bytes | None) -> tuple[bytes, str, dict]:
    meta, sheet, src, out, rep, _ = run(payload)
    info = summary(src, out, rep)
    if not len(out.columns):
        raise ValueError("لا توجد أعمدة للتصدير.")
    o = normalize_options(payload.get("options"))
    if fmt == "csv":
        return to_csv(out), "csv", info
    h = payload.get("header") if isinstance(payload.get("header"), dict) else {}
    header = {k: str(h.get(k) or "").strip()[:150] for k in ("title", "organization", "author")}
    prof = payload.get("profile") if isinstance(payload.get("profile"), dict) else {}
    for key, source in (("organization", "organization"), ("author", "full_name")):
        if key not in h:  # left out by the request (not cleared by the user): the signed-in user's profile
            header[key] = str(prof.get(source) or "").strip()[:150]
    header["show"] = bool(h.get("show"))
    header["sheet"] = meta["sheets"][sheet] if meta["kind"] != "csv" else "البيانات"
    renamed = {c["name"]: (c["rename"].strip() or c["name"]) for c in o["columns"]}
    dates = {renamed.get(c, c) for c in o["date_cols"]} if o["date_format"] == "iso" and o["digits"] != "arabic" else set()
    return to_excel(out, header, logo, dates), "xlsx", info
