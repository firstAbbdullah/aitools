"""PDF splitter: pick pages from an uploaded PDF, then merge them into one file or split them into several.

Everything stays on the server's temporary cache under a random token: the upload, its page count, and the
files prepared for preview. Downloads hand out exactly the prepared files, so what the user previewed is what
they get. Every PyMuPDF document is closed as soon as the step that opened it ends.
"""
import base64
import json
import logging
import os
import re
import secrets
import zipfile
from pathlib import Path

import branding
import safety
import storage
import tempfiles
from analyzer import AnalysisError

log = logging.getLogger("platform.pdf_splitter")

MAX_PAGES = 1000                     # pages in an uploaded file
MAX_MB = 200                         # size of an uploaded file: read from disk, never held whole in memory
MAX_OUTPUT_PAGES = 2000              # pages over all prepared files (a page may be picked in several files)
MAX_OUTPUTS = 200                    # separate files in one split
THUMB_BATCH = 24                     # thumbnails per request
THUMB_WIDTH = 150                    # px: light and quick, still readable as a page
THUMB_MAX_PIXELS = 150 * 260         # a very tall page is scaled down to this area
CACHE_TTL = 2 * 3600
CACHE_MAX_BYTES = 1200 * 1024 * 1024  # room for a few large uploads and the files made from them
CACHE_DIR = storage.DATA_DIR / "cache" / "pdf_splitter"
EXPIRED_MSG = "انتهت صلاحية الملف المرفوع على الخادم؛ ارفعه مرة أخرى."
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")
_RANGE_RE = re.compile(r"^(\d+)\s*(?:[-–—]\s*(\d+))?$")


# ---------------------------------------------------------------- cache

def _cache() -> tempfiles.Cache:
    """This tool's cache, registered with the shared sweeper (re-read so the limits can be changed at runtime)."""
    return tempfiles.register("pdf_splitter", CACHE_DIR, CACHE_TTL, CACHE_MAX_BYTES, ('pdf', 'json'))


def _clean_cache() -> None:
    tempfiles.sweep(_cache())


_cache()  # known to the background sweeper from the start


def _path(token, suffix: str) -> Path:
    """The only way a cache path is built: a token of our own alphabet and a suffix we choose, so a request can
    never name a file outside the cache folder."""
    if not isinstance(token, str) or not _TOKEN_RE.match(token):
        raise ValueError(EXPIRED_MSG)
    path = safety.contained(CACHE_DIR, CACHE_DIR / f"{token}.{suffix}")
    if path is None:
        raise ValueError(EXPIRED_MSG)
    return path


def _meta(token) -> dict:
    path = _path(token, "json")
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(EXPIRED_MSG)
    path.touch()
    return meta


def _save_meta(token: str, meta: dict) -> None:
    tempfiles.write_atomic(_path(token, "json"), json.dumps(meta, ensure_ascii=False))


def _source(token) -> Path:
    """The uploaded file on disk (opened from there: a large file is never read whole into memory)."""
    path = _path(token, "pdf")
    try:
        os.utime(path)
    except OSError:
        raise ValueError(EXPIRED_MSG)
    return path


def _out_path(token, index) -> Path:
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < MAX_OUTPUTS:
        raise ValueError("الملف المطلوب غير موجود؛ جهّز المعاينة مرة أخرى.")
    return _path(token, f"out{index}.pdf")


# ---------------------------------------------------------------- PDF helpers

def _open(src):
    """A PDF from bytes or from a file on disk (a Path)."""
    import pymupdf
    try:
        head = src[:1024] if isinstance(src, (bytes, bytearray)) else src.open("rb").read(1024)
    except OSError:
        raise ValueError(EXPIRED_MSG)
    if b"%PDF" not in head:
        raise AnalysisError("الملف المرفوع ليس ملف PDF صالحًا.")
    try:
        doc = (pymupdf.open(stream=src, filetype="pdf") if isinstance(src, (bytes, bytearray))
               else pymupdf.open(str(src), filetype="pdf"))
    except Exception as exc:
        log.warning("cannot open PDF: %s", exc)
        raise AnalysisError("تعذّر فتح ملف PDF؛ قد يكون تالفًا. جرّب حفظه من جديد ثم ارفعه.")
    if doc.needs_pass and not doc.authenticate(""):
        doc.close()
        raise AnalysisError("ملف PDF محمي بكلمة مرور؛ أزل الحماية ثم ارفعه مرة أخرى.")
    if doc.page_count < 1:
        doc.close()
        raise AnalysisError("ملف PDF لا يحتوي أي صفحة.")
    return doc


def stem(name: str) -> str:
    name = re.sub(r"[\x00-\x1f\x7f/\\:*?\"<>|]+", " ", Path(str(name or "")).name)
    name = re.sub(r"\.pdf$", "", name.strip(), flags=re.I)
    return re.sub(r"\s+", " ", name).strip(" .")[:80] or "document"


def parse_ranges(text: str, total: int) -> list[int]:
    """'1-3, 5, 8-10' -> [1, 2, 3, 5, 8, 9, 10] (order kept, repeats dropped). Arabic digits and the Arabic comma
    are accepted. Raises ValueError with an Arabic sentence that names the faulty part."""
    text = str(text or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹،", "01234567890123456789,"))
    pages, seen = [], set()
    for part in filter(None, (p.strip() for p in text.split(","))):
        m = _RANGE_RE.match(part)
        if not m:
            raise ValueError(f"صيغة غير مفهومة في «{part[:20]}»؛ اكتب الصفحات مثل: 1-3, 5, 8-10")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if a < 1 or b < 1:
            raise ValueError("أرقام الصفحات تبدأ من 1.")
        if a > total or b > total:
            raise ValueError(f"الملف يحتوي {total} صفحة فقط؛ راجع «{part}».")
        step = 1 if b >= a else -1
        for n in range(a, b + step, step):
            if n not in seen:
                seen.add(n)
                pages.append(n)
    if not pages:
        raise ValueError("اختر صفحة واحدة على الأقل.")
    return pages


def _pages(value, total: int) -> list[int]:
    if not isinstance(value, list) or not value:
        raise ValueError("اختر صفحة واحدة على الأقل.")
    out = []
    for v in value:
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= total:
            raise ValueError(f"رقم صفحة غير صالح؛ الصفحات من 1 إلى {total}.")
        out.append(v)
    return out


def label(pages: list[int]) -> str:
    """[1,2,3,5] -> '1-3، 5' : how a file's pages are named to the user."""
    parts, i = [], 0
    while i < len(pages):
        j = i
        while j + 1 < len(pages) and pages[j + 1] == pages[j] + 1:
            j += 1
        parts.append(str(pages[i]) if i == j else f"{pages[i]}-{pages[j]}")
        i = j + 1
    return "، ".join(parts)


def _file_label(pages: list[int]) -> str:
    text = label(pages).replace("، ", "_")
    return text if len(text) <= 40 else f"{pages[0]}-{pages[-1]}_{len(pages)}"


# ---------------------------------------------------------------- step 1: upload

def start(files: list[tuple[str, bytes]], options: dict) -> dict:
    if len(files) != 1 or not files[0][0].lower().endswith(".pdf"):
        raise AnalysisError("يرجى رفع ملف PDF واحد.")
    name, data = files[0]  # bytes, or a Path: the upload already written to disk (see main.process)
    doc = _open(data)
    try:
        total = doc.page_count
        if total > MAX_PAGES:
            raise AnalysisError(f"الملف يحتوي {total} صفحة؛ الحد الأقصى {MAX_PAGES} صفحة.")
        sizes = []
        for page in doc:
            r = page.rect
            sizes.append([round(r.width), round(r.height)])
    finally:
        doc.close()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _clean_cache()
    token = secrets.token_urlsafe(24)
    if isinstance(data, Path):
        os.replace(data, _path(token, "pdf"))  # same folder: a rename, no copy
        size = _path(token, "pdf").stat().st_size
    else:
        tempfiles.write_atomic(_path(token, "pdf"), data)
        size = len(data)
    meta = {"name": Path(name).name[:200], "stem": stem(name), "pages": total, "size": size, "outputs": []}
    _save_meta(token, meta)
    log.info("upload pages=%d bytes=%d", total, size)
    return {"token": token, "name": meta["name"], "pages": total, "size": size, "sizes": sizes,
            "batch": THUMB_BATCH, "max_outputs": MAX_OUTPUTS}


# ---------------------------------------------------------------- step 2: thumbnails

def thumbs(payload: dict) -> dict:
    import pymupdf
    token = payload.get("token")
    meta = _meta(token)
    total = meta["pages"]
    try:
        first = int(payload.get("start", 1))
    except (TypeError, ValueError):
        raise ValueError("رقم صفحة غير صالح.")
    if not 1 <= first <= total:
        raise ValueError(f"رقم صفحة غير صالح؛ الصفحات من 1 إلى {total}.")
    last = min(total, first + THUMB_BATCH - 1)
    out = []
    doc = _open(_source(token))
    try:
        for n in range(first, last + 1):
            page = doc[n - 1]
            r = page.rect
            scale = THUMB_WIDTH / max(r.width, 1)
            if r.width * r.height * scale * scale > THUMB_MAX_PIXELS:
                scale = (THUMB_MAX_PIXELS / max(r.width * r.height, 1)) ** 0.5
            try:
                pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                src = "data:image/jpeg;base64," + base64.b64encode(pix.tobytes("jpeg", jpg_quality=70)).decode()
                out.append({"n": n, "src": src, "w": pix.width, "h": pix.height})
                pix = None  # release the bitmap now, not at the end of the batch
            except Exception as exc:  # one damaged page must not hide the others
                log.warning("thumbnail page %d failed: %s", n, exc)
                out.append({"n": n, "src": "", "w": 0, "h": 0, "error": "تعذّر عرض هذه الصفحة"})
    finally:
        doc.close()
        tempfiles.release_mupdf()
    return {"thumbs": out, "next": last + 1 if last < total else None}


# ---------------------------------------------------------------- step 3: prepare the files

def _groups(payload: dict, total: int) -> tuple[str, list[list[int]]]:
    mode = payload.get("mode")
    if mode == "merge":
        pages = _pages(payload.get("pages"), total)
        groups = [pages]
    elif mode == "split":
        raw = payload.get("groups")
        if not isinstance(raw, list) or not raw:
            raise ValueError("اختر صفحة واحدة على الأقل.")
        if len(raw) > MAX_OUTPUTS:
            raise ValueError(f"الحد الأقصى {MAX_OUTPUTS} ملفًا في التقسيم الواحد؛ اختر صفحات أقل أو ادمج بعضها في نطاقات.")
        groups = [_pages(g, total) for g in raw]
    else:
        raise ValueError("اختر طريقة الإخراج: دمج في ملف واحد أو تقسيم إلى ملفات مستقلة.")
    if sum(len(g) for g in groups) > MAX_OUTPUT_PAGES:
        raise ValueError(f"مجموع صفحات الملفات الناتجة يتجاوز {MAX_OUTPUT_PAGES} صفحة.")
    return mode, groups


def _build(src, pages: list[int], title: str, path: Path) -> int:
    """The picked pages saved straight to `path` (no copy of a large file in memory); returns its size."""
    import pymupdf
    out = pymupdf.open()
    try:
        i = 0
        while i < len(pages):  # consecutive pages are copied in one call: faster and keeps shared resources once
            j = i
            while j + 1 < len(pages) and pages[j + 1] == pages[j] + 1:
                j += 1
            out.insert_pdf(src, from_page=pages[i] - 1, to_page=pages[j] - 1)
            i = j + 1
        branding.mupdf_metadata(out, title, creator="مُقسِّم ملفات PDF")
        tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.part")  # swept if left behind
        out.save(str(tmp), garbage=3, deflate=True)
        os.replace(tmp, path)
        return path.stat().st_size
    finally:
        out.close()


def prepare(payload: dict) -> dict:
    token = payload.get("token")
    meta = _meta(token)
    mode, groups = _groups(payload, meta["pages"])
    for i in range(len(meta.get("outputs") or [])):  # files of an earlier preview
        _path(token, f"out{i}.pdf").unlink(missing_ok=True)
    outputs = []
    meta["outputs"] = []  # the old files are gone: until this run finishes, nothing is downloadable
    _save_meta(token, meta)
    src = _open(_source(token))
    done = False
    try:
        for i, pages in enumerate(groups):
            name = (f"{meta['stem']} - مختارة" if mode == "merge" and len(groups) == 1
                    else f"{meta['stem']} - صفحات {_file_label(pages)}") + ".pdf"
            size = _build(src, pages, name[:-4], _out_path(token, i))
            outputs.append({"index": i, "name": name, "pages": pages, "count": len(pages), "size": size,
                            "label": label(pages)})
        done = True
    except AnalysisError:
        raise
    except Exception as exc:
        storage.log_error("pdf_splitter.prepare", exc, {"mode": mode, "files": len(groups), "pages": meta["pages"]})
        raise ValueError("تعذّر تجهيز الملفات من هذا الملف؛ قد تكون بعض صفحاته تالفة.")
    finally:
        src.close()
        tempfiles.release_mupdf()
        if not done:  # a failed run leaves no half set of files behind
            for i in range(len(groups)):
                _out_path(token, i).unlink(missing_ok=True)
    meta["outputs"] = outputs
    meta["mode"] = mode
    _save_meta(token, meta)
    log.info("prepare mode=%s files=%d pages=%d", mode, len(outputs), sum(o["count"] for o in outputs))
    return {"mode": mode, "outputs": outputs, "total_size": sum(o["size"] for o in outputs)}


# ---------------------------------------------------------------- step 4: preview and download

def _prepared(payload: dict) -> tuple[dict, list[dict]]:
    token = payload.get("token")
    meta = _meta(token)
    outputs = meta.get("outputs") or []
    if not outputs:
        raise ValueError("جهّز المعاينة أولًا ثم نزّل الملف.")
    return meta, outputs


def output(payload: dict) -> tuple[Path, str]:
    """The prepared file on disk (sent and saved from there: a large file is never read whole into memory)."""
    meta, outputs = _prepared(payload)
    index = payload.get("index", 0)
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(outputs):
        raise ValueError("الملف المطلوب غير موجود؛ جهّز المعاينة مرة أخرى.")
    path = _out_path(payload["token"], index)
    if not path.is_file():
        raise ValueError(EXPIRED_MSG)
    return path, outputs[index]["name"]


def parts(payload: dict) -> list[tuple[str, Path]]:
    _, outputs = _prepared(payload)
    out = []
    for o in outputs:
        path = _out_path(payload["token"], o["index"])
        if not path.is_file():
            raise ValueError(EXPIRED_MSG)
        out.append((o["name"], path))
    return out


def summary(payload: dict, every: bool = False) -> dict:
    meta, outputs = _prepared(payload)
    if not every:
        index = payload.get("index", 0)
        outputs = [o for o in outputs if o["index"] == index][:1]
    pages = sum(o["count"] for o in outputs)
    facts = [("الصفحات", branding.pages_text(pages)), ("من أصل", branding.pages_text(meta["pages"]))]
    if every:
        facts.insert(0, ("الملفات", str(len(outputs))))
    return {"facts": facts, "warnings": []}


def zip_all(payload: dict) -> tuple[Path, str, list[tuple[str, Path]]]:
    """Every prepared file in one ZIP written to disk (PDFs are already compressed: stored as they are)."""
    meta, _ = _prepared(payload)
    files = parts(payload)
    path = _path(payload["token"], "zip")
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.part")
    used = set()
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
            for name, src in files:
                unique, k = name, 2
                while unique in used:
                    unique, k = f"{name[:-4]} ({k}).pdf", k + 1
                used.add(unique)
                z.write(src, unique)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path, f"{meta['stem']} - ملفات مقسمة.zip", files
