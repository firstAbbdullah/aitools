"""Saved copies of the files signed-in users generate ("ملفاتي وتنزيلاتي"): storage, ZIP and merge."""
import io
import logging
import re
import secrets
import shutil
import zipfile
from copy import copy

import db
import safety
import tempfiles
from uploads import STORAGE_DIR

FILES_DIR = STORAGE_DIR / "files"
SAVED_FORMATS = {"pdf", "xlsx", "pptx", "csv"}
MEDIA = {
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "csv": "text/csv; charset=utf-8",
}
FORMAT_LABEL = {"pdf": "PDF", "xlsx": "Excel", "pptx": "PowerPoint", "csv": "CSV"}
MAX_FILES_PER_USER = 300
MAX_BYTES_PER_USER = 300 * 1024 * 1024
MAX_BULK = 50
_STORED_RE = re.compile(r"^u(\d+)/[0-9a-f]{20}\.(pdf|xlsx|pptx|csv)$")
log = logging.getLogger("platform.user_files")

# What each export is, in words the user recognises (tool id, export format) -> label
LABELS = {
    ("trainer_schedule", "xlsx"): "جداول المدربين", ("trainer_schedule", "pdf"): "جداول المدربين",
    ("lesson_builder", "pptx"): "عرض الدرس", ("lesson_builder", "pdf"): "بنك الأسئلة",
    ("lesson_builder", "kahoot"): "مسابقة Kahoot", ("lesson_builder", "quizizz"): "مسابقة Quizizz",
    ("curriculum_planner", "xlsx"): "خطة توزيع المنهج", ("curriculum_planner", "pdf"): "خطة توزيع المنهج",
    ("class_activities", "xlsx"): "أنشطة الصف", ("class_activities", "pdf"): "أنشطة الصف",
    ("data_cleaner", "xlsx"): "بيانات منظمة", ("data_cleaner", "csv"): "بيانات منظمة",
    ("study_timer", "xlsx"): "سجل المذاكرة", ("study_timer", "pdf"): "سجل المذاكرة",
    ("study_planner", "xlsx"): "جدول الاختبارات والمهام", ("study_planner", "pdf"): "جدول الاختبارات والمهام",
    ("pdf_ocr", "pdf"): "PDF نصي قابل للبحث",
    ("pdf_splitter", "pdf"): "صفحات PDF", ("pdf_splitter", "zip"): "صفحات PDF",
}


def count_label(n: int) -> str:
    """Arabic count of files: ملفان / 3 ملفات / 11 ملفًا."""
    return "ملفان" if n == 2 else f"{n} ملفات" if 3 <= n <= 10 else f"{n} ملفًا"


class FileError(ValueError):
    pass


def clean_name(name: str, limit: int = 120) -> str:
    """A safe display/file name: no path separators or control characters, extension removed."""
    name = re.sub(r"[\x00-\x1f\x7f/\\:*?\"<>|]+", " ", str(name or ""))
    name = re.sub(r"\.(pdf|xlsx|pptx|csv)$", "", name.strip(), flags=re.I)
    return re.sub(r"\s+", " ", name).strip(" .")[:limit]


def _subject(payload: dict) -> str:
    pack = payload.get("pack") if isinstance(payload.get("pack"), dict) else {}
    header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
    pack_header = pack.get("header") if isinstance(pack.get("header"), dict) else {}
    lessons = pack.get("lessons") if isinstance(pack.get("lessons"), list) else []
    for value in (payload.get("title"), header.get("title"), header.get("subject"), pack_header.get("title"),
                  (lessons[0] or {}).get("title") if lessons and isinstance(lessons[0], dict) else ""):
        if isinstance(value, str) and value.strip():
            return value
    return ""


def display_name(tool_id: str, tool_name: str, fmt: str, payload: dict) -> str:
    label = LABELS.get((tool_id, fmt), tool_name)
    subject = clean_name(_subject(payload), 70)  # the date is shown next to the name, not inside it
    return clean_name(" - ".join(x for x in (label, subject) if x))


def _path(stored: str, uid: int | None = None):
    """Stored names are ours ("u<id>/<hex>.<ext>"): the pattern, the owner's folder and the resolved
    location inside FILES_DIR are all checked before the path is used."""
    if not stored or not isinstance(stored, str):
        return None
    m = _STORED_RE.match(stored)
    if not m or (uid is not None and int(m.group(1)) != int(uid)):
        return None
    return safety.contained(FILES_DIR, FILES_DIR / stored)


def save(user: dict, tool_id: str, tool_name: str, export_fmt: str, filename: str, content: bytes, payload: dict,
         recipe: dict | None = None, settings: dict | None = None) -> dict | None:
    """Store a copy of an export for a signed-in user. Returns the record, or None when not saved."""
    ext = filename.rsplit(".", 1)[-1].lower()
    if ext not in SAVED_FORMATS:
        return None
    count, used = db.count_files(user["id"])
    if count >= MAX_FILES_PER_USER or used + len(content) > MAX_BYTES_PER_USER:
        raise FileError("امتلأت مساحة «ملفاتي»؛ احذف بعض الملفات القديمة ليُحفظ الجديد.")
    stored = f"u{int(user['id'])}/{secrets.token_hex(10)}.{ext}"
    path = FILES_DIR / stored
    if not safety.contained(FILES_DIR, path):
        raise FileError("تعذر حفظ نسخة من الملف.")
    path.parent.mkdir(parents=True, exist_ok=True)
    tempfiles.write_atomic(path, content)
    try:
        return db.add_file(user["id"], display_name(tool_id, tool_name, export_fmt, payload), tool_id, tool_name, ext,
                           stored, len(content), recipe, settings)
    except Exception:
        path.unlink(missing_ok=True)
        raise


def replace(user: dict, rec: dict, content: bytes) -> dict | None:
    """Put a newly made copy of the owner's file in its place (same id, name and position); the old copy is
    deleted only once the new one is written and recorded. None when the file is not the owner's."""
    count, used = db.count_files(user["id"])
    if used - int(rec.get("size") or 0) + len(content) > MAX_BYTES_PER_USER:
        raise FileError("امتلأت مساحة «ملفاتي»؛ احذف بعض الملفات القديمة ثم أعد المحاولة.")
    ext = rec["fmt"]
    if ext not in SAVED_FORMATS:
        raise FileError("صيغة غير مدعومة")
    stored = f"u{int(user['id'])}/{secrets.token_hex(10)}.{ext}"
    path = FILES_DIR / stored
    if not safety.contained(FILES_DIR, path):
        raise FileError("تعذر حفظ نسخة من الملف.")
    path.parent.mkdir(parents=True, exist_ok=True)
    tempfiles.write_atomic(path, content)
    try:
        old = db.replace_file(user["id"], rec["id"], stored, len(content))
    except Exception:
        path.unlink(missing_ok=True)
        raise
    if old is None:
        path.unlink(missing_ok=True)
        return None
    remove(old, user["id"])
    return db.get_file(user["id"], rec["id"])


def file_path(stored: str, uid: int | None = None):
    path = _path(stored, uid)
    return path if path and path.is_file() else None


def remove(stored: str | None, uid: int | None = None) -> None:
    path = _path(stored, uid)
    if path:
        path.unlink(missing_ok=True)


def remove_user_dir(uid: int) -> None:
    path = safety.contained(FILES_DIR, FILES_DIR / f"u{int(uid)}")
    if path and not (FILES_DIR / f"u{int(uid)}").is_symlink():
        shutil.rmtree(path, ignore_errors=True)


def download_name(rec: dict) -> str:
    return f"{rec['name']}.{rec['fmt']}"


def _read_all(files: list[dict]) -> list[tuple[dict, bytes]]:
    if not files:
        raise FileError("حدّد ملفًا واحدًا على الأقل.")
    if len(files) > MAX_BULK:
        raise FileError(f"يمكن تحديد {MAX_BULK} ملفًا كحد أقصى في العملية الواحدة.")
    out = []
    for f in files:
        path = file_path(f["stored_name"], f.get("user_id"))
        if not path:
            raise FileError(f"تعذر العثور على الملف «{f['name']}» في التخزين.")
        out.append((f, path.read_bytes()))
    return out


# ---------- ZIP ----------

def _zip_entries(files: list[dict]) -> list[tuple[dict, object]]:
    if not files:
        raise FileError("حدّد ملفًا واحدًا على الأقل.")
    if len(files) > MAX_BULK:
        raise FileError(f"يمكن تحديد {MAX_BULK} ملفًا كحد أقصى في العملية الواحدة.")
    out = []
    for f in files:
        path = file_path(f["stored_name"], f.get("user_id"))
        if not path:
            raise FileError(f"تعذر العثور على الملف «{f['name']}» في التخزين.")
        out.append((f, path))
    return out


def write_zip(files: list[dict], dest) -> None:
    """Like make_zip, written straight to `dest` on disk: each file is copied in chunks, so a ZIP of many large
    files never sits whole in memory. PDF, Excel and PowerPoint are already compressed and are stored as is."""
    entries = _zip_entries(files)
    width = max(2, len(str(len(entries))))
    used = set()
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, (rec, path) in enumerate(entries, 1):
            base = f"{i:0{width}d} - {rec['name']}"
            name, k = f"{base}.{rec['fmt']}", 2
            while name in used:
                name, k = f"{base} ({k}).{rec['fmt']}", k + 1
            used.add(name)
            zf.write(path, name, compress_type=zipfile.ZIP_DEFLATED if rec["fmt"] == "csv" else zipfile.ZIP_STORED)


def make_zip(files: list[dict]) -> bytes:
    """ZIP of the selected files in the user's order, numbered so they sort the same way when extracted."""
    data = _read_all(files)
    width = max(2, len(str(len(data))))
    buf, used = io.BytesIO(), set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, (rec, content) in enumerate(data, 1):
            base = f"{i:0{width}d} - {rec['name']}"
            name, k = f"{base}.{rec['fmt']}", 2
            while name in used:
                name, k = f"{base} ({k}).{rec['fmt']}", k + 1
            used.add(name)
            zf.writestr(name, content)  # non-ASCII names get the UTF-8 flag automatically
    return buf.getvalue()


# ---------- merge ----------

def merge_kind(files: list[dict]) -> str:
    kinds = {f["fmt"] for f in files}
    if len(kinds) > 1:
        found = "، ".join(FORMAT_LABEL.get(k, k) for k in sorted(kinds))
        raise FileError(f"لا يمكن دمج صيغ مختلفة ({found}) في ملف واحد. حمّلها مجلدًا مضغوطًا (ZIP) بدلًا من الدمج، "
                        "أو حدّد ملفات PDF فقط أو Excel فقط.")
    kind = kinds.pop() if kinds else ""
    if kind in ("pptx", "csv"):
        raise FileError(f"الدمج متاح لملفات PDF و Excel فقط؛ حمّل ملفات {FORMAT_LABEL[kind]} مجلدًا مضغوطًا (ZIP).")
    if len(files) < 2:
        raise FileError("حدّد ملفين أو أكثر للدمج.")
    return kind


def merge(files: list[dict]) -> tuple[str, bytes]:
    kind = merge_kind(files)
    data = _read_all(files)
    return kind, (merge_pdfs if kind == "pdf" else merge_excel)(data)


def merge_pdfs(data: list[tuple[dict, bytes]]) -> bytes:
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter()
    for rec, content in data:
        try:
            reader = PdfReader(io.BytesIO(content))
            start = len(writer.pages)
            for page in reader.pages:
                writer.add_page(page)
        except Exception as exc:
            log.warning("merge pdf: cannot read file id=%s: %s", rec["id"], exc)
            raise FileError(f"تعذر قراءة الملف «{rec['name']}» للدمج.")
        writer.add_outline_item(rec["name"], start)  # bookmark per merged file
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _sheet_title(name: str, used: set) -> str:
    base = re.sub(r"[\[\]:*?/\\']", " ", name).strip()[:31] or "ورقة"
    title, k = base, 2
    while title.lower() in used:
        suffix = f" ({k})"
        title, k = base[:31 - len(suffix)] + suffix, k + 1
    used.add(title.lower())
    return title


def _copy_sheet(src, dst) -> None:
    for row in src.iter_rows():
        for c in row:
            if c.__class__.__name__ == "MergedCell":
                continue
            n = dst.cell(row=c.row, column=c.column, value=c.value)
            if c.has_style:
                n.font, n.fill, n.border = copy(c.font), copy(c.fill), copy(c.border)
                n.alignment, n.number_format, n.protection = copy(c.alignment), c.number_format, copy(c.protection)
    for rng in src.merged_cells.ranges:
        dst.merge_cells(str(rng))
    for key, dim in src.column_dimensions.items():
        dst.column_dimensions[key].width = dim.width
        dst.column_dimensions[key].hidden = dim.hidden
    for key, dim in src.row_dimensions.items():
        if dim.height is not None:
            dst.row_dimensions[key].height = dim.height
    dst.sheet_view.rightToLeft = src.sheet_view.rightToLeft
    dst.freeze_panes = src.freeze_panes
    dst.page_setup.orientation = src.page_setup.orientation
    dst.page_setup.fitToWidth, dst.page_setup.fitToHeight = src.page_setup.fitToWidth, src.page_setup.fitToHeight
    dst.sheet_properties.pageSetUpPr.fitToPage = src.sheet_properties.pageSetUpPr.fitToPage
    dst.print_options.horizontalCentered = src.print_options.horizontalCentered
    dst.row_breaks, dst.col_breaks = copy(src.row_breaks), copy(src.col_breaks)
    if src.print_title_rows:
        dst.print_title_rows = src.print_title_rows
    from openpyxl.drawing.image import Image as XLImage
    for img in getattr(src, "_images", []):
        try:
            new = XLImage(io.BytesIO(img._data()))
            new.width, new.height, new.anchor = img.width, img.height, img.anchor
            dst.add_image(new)
        except Exception as exc:  # a logo that cannot be copied must not block the merge
            log.warning("merge excel: image skipped: %s", exc)


def merge_excel(data: list[tuple[dict, bytes]]) -> bytes:
    """One workbook with every sheet of every selected file, in order; sheet names carry the file number."""
    from openpyxl import Workbook, load_workbook
    out = Workbook()
    out.remove(out.active)
    used: set = set()
    for i, (rec, content) in enumerate(data, 1):
        try:
            safety.check_xlsx(content)
            wb = load_workbook(io.BytesIO(content))
        except Exception as exc:
            log.warning("merge excel: cannot read file id=%s: %s", rec["id"], exc)
            raise FileError(f"تعذر قراءة الملف «{rec['name']}» للدمج.")
        for ws in wb.worksheets:
            name = ws.title if len(wb.worksheets) > 1 else re.sub(r"\s*-\s*\d{4}-\d{2}-\d{2} \d{2}\.\d{2}$", "", rec["name"])
            title = _sheet_title(f"{i}- {name}", used)
            _copy_sheet(ws, out.create_sheet(title))
    buf = io.BytesIO()
    out.save(buf)
    return buf.getvalue()
