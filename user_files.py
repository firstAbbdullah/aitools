"""Saved copies of the files signed-in users generate ("ملفاتي وتنزيلاتي"): storage, ZIP and merge."""
import io
import logging
import os
import re
import secrets
import shutil
import zipfile
from copy import copy
from pathlib import Path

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
MAX_BYTES_PER_USER = 50 * 1024 * 1024  # the free quota; a subscription will raise it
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
    ("doc_convert", "pdf"): "ملف محوّل إلى PDF", ("doc_convert", "zip"): "ملفات محوّلة",
    ("images_pdf", "pdf"): "صور في ملف PDF",
    ("pdf_merge", "pdf"): "ملف PDF مدموج", ("pdf_compress", "pdf"): "ملف PDF مضغوط",
    ("pdf_stamp", "pdf"): "ملف PDF مرقّم", ("office_pdf", "pdf"): "عرض أو جدول بصيغة PDF",
    ("office_pdf", "zip"): "ملفات محوّلة إلى PDF", ("pdf_tables", "xlsx"): "جداول من PDF", ("pdf_sign", "pdf"): "ملف PDF موقّع",
    ("exam_builder", "docx"): "ورقة اختبار", ("exam_builder", "pdf"): "ورقة اختبار",
    ("slides_template", "pptx"): "عرض بقالب المدرسة", ("slides_template", "pdf"): "عرض بقالب المدرسة",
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


def save(user: dict, tool_id: str, tool_name: str, export_fmt: str, filename: str, content, payload: dict,
         recipe: dict | None = None, settings: dict | None = None) -> dict | None:
    """Store a copy of an export for a signed-in user. Returns the record, or None when not saved. `content`:
    bytes, or a Path to a large file on disk, copied from there without being read into memory."""
    ext = filename.rsplit(".", 1)[-1].lower()
    if ext not in SAVED_FORMATS:
        return None
    size = content.stat().st_size if isinstance(content, Path) else len(content)
    count, used = db.count_files(user["id"])
    if count >= MAX_FILES_PER_USER or used + size > MAX_BYTES_PER_USER:
        raise FileError("امتلأت مساحة «ملفاتي»؛ احذف بعض الملفات القديمة ليُحفظ الجديد.")
    stored = f"u{int(user['id'])}/{secrets.token_hex(10)}.{ext}"
    path = FILES_DIR / stored
    if not safety.contained(FILES_DIR, path):
        raise FileError("تعذر حفظ نسخة من الملف.")
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, Path):
        tmp = path.with_name(f".{path.name}.part")
        shutil.copyfile(content, tmp)
        os.replace(tmp, path)
    else:
        tempfiles.write_atomic(path, content)
    try:
        return db.add_file(user["id"], display_name(tool_id, tool_name, export_fmt, payload), tool_id, tool_name, ext,
                           stored, size, recipe, settings)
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


# ---------- folders and tags: names are labels shown to the user, never paths ----------

_BIDI = re.compile(r"[‎‏‪-‮⁦-⁩]")


def clean_label(value, limit: int) -> str:
    """A folder or tag name: no path separators, control or direction-override characters, no leading or
    trailing dots, so it can never act as a path (also when it becomes a folder name inside an archive)."""
    text = _BIDI.sub("", str(value or "")[:400])
    text = re.sub(r"[\x00-\x1f\x7f/\\:*?\"<>|,#]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text[:limit].strip(" .")


FOLDER_LIMIT = 40
TAG_LIMIT = 24


def clean_tags(values) -> list[str]:
    if not isinstance(values, list):
        raise FileError("الوسوم غير صالحة.")
    out: list[str] = []
    for v in values[:50]:
        tag = clean_label(v, TAG_LIMIT)
        if tag and tag.casefold() not in {t.casefold() for t in out}:
            out.append(tag)
    if len(out) > db.MAX_TAGS:
        raise FileError(f"يمكن إضافة {db.MAX_TAGS} وسوم كحد أقصى للملف الواحد.")
    return out


# ---------- storage use and auto-cleanup ----------

def storage_summary(user: dict) -> dict:
    uid = user["id"]
    count, used = db.count_files(uid)
    parts = db.storage_breakdown(uid)
    days = int(user.get("cleanup_days") or 0)
    pending = None
    if days:
        files, drafts = db.cleanup_candidates(uid, days)
        pending = {"files": len(files), "bytes": sum(f["size"] for f in files), "drafts": len(drafts)}
    return {"used": used, "limit": MAX_BYTES_PER_USER, "count": count, "max_files": MAX_FILES_PER_USER,
            "percent": round(100 * used / MAX_BYTES_PER_USER, 1), "kinds": parts["kinds"], "drafts": parts["drafts"],
            "cleanup": {"days": days, "choices": list(db.CLEANUP_CHOICES), "last": user.get("cleanup_at"), "pending": pending}}


def cleanup_preview(uid: int, days: int) -> dict:
    files, drafts = db.cleanup_candidates(uid, days)
    return {"files": len(files), "bytes": sum(f["size"] for f in files), "drafts": len(drafts),
            "names": [f"{f['name']}.{f['fmt']}" for f in files[:8]]}


def cleanup_user(uid: int, days: int) -> dict:
    """Remove what the user's cleanup rule covers (see db.cleanup_candidates). Nothing in a folder or tagged."""
    if days not in db.CLEANUP_CHOICES or days <= 0:
        return {"files": 0, "bytes": 0, "drafts": 0}
    files, _ = db.cleanup_candidates(uid, days)
    stored = db.delete_files_by_ids(uid, [f["id"] for f in files])
    for name in stored:
        remove(name, uid)
    drafts = db.delete_old_drafts(uid, days)
    db.mark_cleanup(uid)
    if stored or drafts:
        log.info("auto-cleanup user=%s: %d files, %d drafts", uid, len(stored), drafts)
    return {"files": len(stored), "bytes": sum(f["size"] for f in files), "drafts": drafts}


CLEANUP_EVERY = 60 * 60
_cleanup_started = False


def cleanup_all() -> int:
    done = 0
    for uid, days in db.users_with_cleanup():
        try:
            removed = cleanup_user(uid, days)
            if removed["files"] or removed["drafts"]:
                import activity
                activity.record(None, uid, "files_cleanup", activity.cleanup_text(removed, auto=True))
            done += 1
        except Exception as exc:  # one account's problem must not stop the others
            log.warning("auto-cleanup failed for user=%s: %s", uid, exc)
    return done


def start_cleanup_background(interval: int = CLEANUP_EVERY, delay: int = 60) -> None:
    global _cleanup_started
    if _cleanup_started:
        return
    _cleanup_started = True
    import threading
    import time

    def loop():
        time.sleep(delay)
        while True:
            try:
                cleanup_all()
            except Exception as exc:
                log.warning("auto-cleanup sweep failed: %s", exc)
            time.sleep(interval)

    threading.Thread(target=loop, name="files-cleanup", daemon=True).start()


# ---------- account archive: one organised ZIP of everything the user may take with them ----------

ARCHIVE_README = """أرشيف حسابك في منصة أدوات الإنتاجية اليومية
=============================================

أُنشئ في: {when}
اسم المستخدم: {username}

المحتويات
---------
ملفاتي/            ملفاتك المحفوظة، كل مجلد من مجلداتك في مجلد بالاسم نفسه، والملفات خارج المجلدات في «{loose}».
                   تبدأ أسماء الملفات برقم يحفظ ترتيبها كما في «ملفاتي».
الهوية/            شعار الجهة المحفوظ في ملفك الشخصي (إن وُجد).
بيانات/الحساب.json         بيانات الملف الشخصي وتفضيلات المظهر وإعداد التنظيف التلقائي.
بيانات/الملفات.json        قائمة الملفات: الاسم، الأداة، الصيغة، الحجم، التاريخ، المجلد، الوسوم، ومكانه في الأرشيف.
بيانات/المجلدات.json       مجلداتك وعدد ملفات كل منها.
بيانات/المسودات.json       العمل غير المكتمل المحفوظ داخل الأدوات.
بيانات/بيانات الأدوات.json  ما حفظته الأدوات لحسابك (مثل الحسابات المحفوظة).
بيانات/مسارات العمل.json   مسارات العمل التي أنشأتها وخطواتها.

لا يحتوي الأرشيف على كلمة المرور أو أي بيانات دخول أو معرّفات داخلية للخادم.
{missing}"""


def _unique(name: str, used: set) -> str:
    base, k, out = name, 2, name
    while out.casefold() in used:
        out, k = f"{base} ({k})", k + 1
    used.add(out.casefold())
    return out


def _entry(*parts: str) -> str:
    """A path inside the archive built only from cleaned names: never absolute, never with "..", no backslashes."""
    clean = [clean_label(p, 150) for p in parts]
    if any(not p or p in (".", "..") for p in clean):
        raise FileError("اسم غير صالح داخل الأرشيف.")
    return "/".join(clean)


def write_account_archive(user: dict, dest, logo: tuple[bytes, str] | None = None) -> dict:
    """Write the signed-in user's archive to `dest` (a path in a swept cache). Files are copied in chunks from
    disk, so even a full account never sits in memory. Returns counts for the response headers."""
    import json
    from datetime import datetime, timezone
    uid = user["id"]
    account = db.get_user(uid) or {}
    files = db.list_files(uid)
    folders = db.list_folders(uid)
    loose = "بلا مجلد"
    used_dirs: set = {loose.casefold()}
    dirs = {f["id"]: _unique(clean_label(f["name"], FOLDER_LIMIT) or "مجلد", used_dirs) for f in folders}
    names = {f["id"]: f["name"] for f in folders}
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    listing, missing = [], []
    width = max(2, len(str(len(files))))
    used_entries: set = set()
    dumps = lambda data: json.dumps(data, ensure_ascii=False, indent=2)  # noqa: E731
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, rec in enumerate(files, 1):
            folder = dirs.get(rec.get("folder_id"), loose)
            row = {"name": rec["name"], "tool": rec["tool_name"], "format": FORMAT_LABEL.get(rec["fmt"], rec["fmt"]),
                   "size": rec["size"], "created_at": rec["created_at"], "folder": names.get(rec.get("folder_id")),
                   "tags": rec.get("tags") or [], "path": None}
            full = db.get_file(uid, rec["id"], with_path=True)
            path = file_path(full["stored_name"], uid) if full else None
            if not path:
                missing.append(rec["name"])
                listing.append(row)
                continue
            entry = _entry("ملفاتي", folder, f"{i:0{width}d} - {clean_name(rec['name']) or 'ملف'}") + f".{rec['fmt']}"
            entry = _unique(entry[:-len(rec["fmt"]) - 1], used_entries) + f".{rec['fmt']}"
            zf.write(path, entry, compress_type=zipfile.ZIP_DEFLATED if rec["fmt"] == "csv" else zipfile.ZIP_STORED)
            row["path"] = entry
            listing.append(row)
        if logo:
            zf.writestr(_entry("الهوية", "الشعار") + "." + logo[1], logo[0], compress_type=zipfile.ZIP_STORED)
        zf.writestr("بيانات/الحساب.json", dumps({
            "username": account.get("username"), "full_name": account.get("full_name"),
            "organization": account.get("organization"), "created_at": account.get("created_at"),
            "last_login": account.get("last_login"), "appearance": db.get_prefs(account),
            "auto_cleanup_days": int(account.get("cleanup_days") or 0), "has_logo": bool(logo), "exported_at": stamp}))
        zf.writestr("بيانات/الملفات.json", dumps(listing))
        zf.writestr("بيانات/المجلدات.json", dumps([{"name": f["name"], "files": f["count"], "created_at": f["created_at"]} for f in folders]))
        zf.writestr("بيانات/المسودات.json", dumps([{"tool": d["tool_id"], "title": d["title"], "updated_at": d["updated_at"],
                                                   "data": d["data"]} for d in db.export_drafts(uid)]))
        zf.writestr("بيانات/بيانات الأدوات.json", dumps(db.list_tool_data(uid)))
        zf.writestr("بيانات/مسارات العمل.json", dumps([{"name": p["name"], "definition": p["definition"], "created_at": p["created_at"],
                                                     "last_run": p["last_run"]} for p in db.list_pipelines(uid)]))
        note = ("\nتنبيه: تعذر العثور على هذه الملفات في التخزين فلم تُضمَّن:\n" + "\n".join(f"- {n}" for n in missing) + "\n") if missing else ""
        zf.writestr("اقرأني.txt", ARCHIVE_README.format(when=stamp, username=account.get("username", ""), loose=loose, missing=note))
    return {"files": len(files) - len(missing), "missing": len(missing), "folders": len(folders)}
