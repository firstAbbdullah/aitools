"""The PDF toolbox: one engine behind several tools, each with its own card and page.

    merge     several PDFs -> one, in the order the user set (a bookmark per file)
    compress  one PDF -> a smaller one (pictures resampled; nothing is kept if it does not get smaller)
    stamp     one PDF -> page numbers and/or a text watermark on every page
    images    one PDF -> every page as a PNG or JPG picture (a ZIP when there are several)
    office    PowerPoint or Excel files -> PDF, through LibreOffice (as Word to PDF does)
    tables    one PDF -> its tables in an Excel workbook, one sheet per table

Uploads and results wait in the temporary cache under a random token, for the preview and the download; every
PyMuPDF document is closed as soon as the step that opened it ends. Arabic text drawn on pages (numbers, the
watermark) is shaped by ReportLab with the Amiri font and laid over the page, so it reads correctly.
"""
import io
import json
import logging
import math
import os
import re
import secrets
import shutil
import tempfile
import zipfile
from pathlib import Path

import branding
import doc_convert
import safety
import storage
import tempfiles
from analyzer import AnalysisError

log = logging.getLogger("platform.pdf_tools")

MAX_MB = 200                    # one uploaded PDF (spooled to disk, never held whole in memory)
MAX_PAGES = 500                 # pages of one PDF
MERGE_MAX_FILES = 20
MERGE_MAX_PAGES = 1500          # pages of the merged file
OFFICE_MAX_FILES = 10
OFFICE_MAX_MB = 100
IMAGES_MAX_PAGES = 200          # pages turned into pictures in one request
IMAGE_MAX_SIDE = 6000           # pixels: a very large page is drawn smaller, never bigger than this
TABLES_MAX_PAGES = 100          # pages searched for tables in one request
TABLES_MAX = 200                # tables in one workbook
CACHE_TTL = 2 * 3600
CACHE_MAX_BYTES = 1200 * 1024 * 1024
CACHE_DIR = storage.DATA_DIR / "cache" / "pdf_tools"
EXPIRED_MSG = "انتهت صلاحية الملفات على الخادم؛ ارفعها مرة أخرى."
OFFICE_EXT = (".pptx", ".ppt", ".xlsx", ".xls")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")
MEDIA = {"pdf": "application/pdf", "zip": "application/zip", "png": "image/png", "jpg": "image/jpeg",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def _cache() -> tempfiles.Cache:
    return tempfiles.register("pdf_tools", CACHE_DIR, CACHE_TTL, CACHE_MAX_BYTES, ("json",))


_cache()


def _path(token, suffix: str) -> Path:
    if not isinstance(token, str) or not _TOKEN_RE.match(token):
        raise ValueError(EXPIRED_MSG)
    path = safety.contained(CACHE_DIR, CACHE_DIR / f"{token}.{suffix}")
    if path is None:
        raise ValueError(EXPIRED_MSG)
    return path


def _meta(token) -> dict:
    try:
        return json.loads(_path(token, "json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(EXPIRED_MSG)


def stem(name: str) -> str:
    s = re.sub(r"[\x00-\x1f\x7f/\\:*?\"<>|]+", " ", Path(str(name or "")).stem).strip(" .")[:80]
    return s or "ملف"


def _pick(raw: dict, key: str, choices, default):
    v = raw.get(key)
    return v if v in choices else default


def _flag(raw: dict, key: str, default: bool) -> bool:
    v = raw.get(key)
    return default if v in (None, "") else str(v).lower() in ("1", "true", "on", "yes")


def _int(raw: dict, key: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(str(raw.get(key)).strip())))
    except (TypeError, ValueError):
        return default


def _src_path(src, work: Path, i: int) -> Path:
    """An upload as a file on disk (spooled uploads already are; small ones are written out)."""
    if isinstance(src, Path):
        return src
    p = work / f"in{i}.pdf"
    p.write_bytes(bytes(src))
    return p


def _open(name: str, path: Path):
    import pymupdf
    try:
        doc = pymupdf.open(str(path), filetype="pdf")
    except Exception:
        raise AnalysisError(f"تعذّر فتح «{name}»؛ قد يكون تالفًا أو ليس ملف PDF.")
    if doc.needs_pass:
        doc.close()
        raise AnalysisError(f"الملف «{name}» محمي بكلمة مرور؛ أزل الحماية ثم ارفعه.")
    if doc.page_count == 0:
        doc.close()
        raise AnalysisError(f"الملف «{name}» لا يحتوي على صفحات.")
    if doc.page_count > MAX_PAGES:
        n = doc.page_count
        doc.close()
        raise AnalysisError(f"الملف «{name}» فيه {n} صفحة، والحد {MAX_PAGES} صفحة.")
    return doc


def _save(doc, path: Path, **kw) -> None:
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.part")
    doc.save(str(tmp), **({"garbage": 3, "deflate": True} | kw))
    os.replace(tmp, path)


def _size_text(n: int) -> str:
    return f"{n / 1048576:.1f} ميجابايت" if n >= 1048576 else f"{max(1, round(n / 1024))} كيلوبايت"


def _range(raw: dict, total: int, limit: int) -> tuple[int, int, list[str]]:
    """The pages chosen ("from"/"to", 1-based), clipped to the file and to `limit` pages."""
    s = _int(raw, "from", 1, 1, total)
    e = _int(raw, "to", total, 1, total)
    if e < s:
        s, e = e, s
    notes = []
    if e - s + 1 > limit:
        e = s + limit - 1
        notes.append(f"عولجت {limit} صفحة فقط (من {s} إلى {e})؛ اختر بقية الصفحات في مرة أخرى.")
    return s, e, notes


# ---------------------------------------------------------------- merge

def _merge(files, raw, token, work) -> dict:
    import pymupdf
    if len(files) < 2:
        raise AnalysisError("اختر ملفَّي PDF أو أكثر لدمجها.")
    if len(files) > MERGE_MAX_FILES:
        raise AnalysisError(f"يمكن دمج {MERGE_MAX_FILES} ملفًا كحد أقصى في المرة الواحدة.")
    bookmarks = _flag(raw, "bookmarks", True)
    out = pymupdf.open()
    toc = []
    try:
        for i, (name, src) in enumerate(files):
            doc = _open(name, _src_path(src, work, i))
            try:
                if out.page_count + doc.page_count > MERGE_MAX_PAGES:
                    raise AnalysisError(f"مجموع الصفحات يتجاوز {MERGE_MAX_PAGES} صفحة؛ ادمج الملفات على دفعتين.")
                toc.append([1, stem(name), out.page_count + 1])
                out.insert_pdf(doc)
            finally:
                doc.close()
        if bookmarks:
            out.set_toc(toc)
        title = stem(raw.get("title") or "ملف مدموج")
        branding.mupdf_metadata(out, title, creator="دمج ملفات PDF")
        pages = out.page_count
        _save(out, _path(token, "out0.pdf"))
    finally:
        out.close()
    size = _path(token, "out0.pdf").stat().st_size
    return {"outputs": [{"index": 0, "name": f"{title}.pdf", "fmt": "pdf", "pages": pages, "size": size}],
            "facts": [["الملفات", str(len(files))], ["الصفحات", branding.pages_text(pages)]],
            "warnings": []}


# ---------------------------------------------------------------- compress

LEVELS = {"light": None, "balanced": (200, 150, 75), "strong": (130, 100, 55)}  # (resample above, to dpi, quality)


def _compress(files, raw, token, work) -> dict:
    if len(files) != 1:
        raise AnalysisError("ارفع ملف PDF واحدًا لضغطه.")
    name, src = files[0]
    level = _pick(raw, "level", LEVELS, "balanced")
    path = _src_path(src, work, 0)
    before = path.stat().st_size
    doc = _open(name, path)
    pages = doc.page_count
    out_path = _path(token, "out0.pdf")
    try:
        if LEVELS[level]:
            threshold, target, quality = LEVELS[level]
            try:
                doc.rewrite_images(dpi_threshold=threshold, dpi_target=target, quality=quality)
            except Exception as exc:  # an odd picture: keep going with the other savings
                log.warning("rewrite_images failed: %s", exc)
            try:
                doc.subset_fonts()
            except Exception as exc:
                log.warning("subset_fonts failed: %s", exc)
        _save(doc, out_path, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True,
              use_objstms=1)
    finally:
        doc.close()
    after = out_path.stat().st_size
    warnings = []
    if after >= before * 0.97:  # no real gain: hand back the original as it was
        shutil.copyfile(path, out_path)
        after = before
        warnings.append("الملف مضغوط أصلًا ولم يصغر حجمه؛ النسخة الناتجة مطابقة للأصل. جرّب مستوى «ضغط قوي» إن كان فيه صور.")
    saved = round(100 * (before - after) / before) if before else 0
    return {"outputs": [{"index": 0, "name": f"{stem(name)} - مضغوط.pdf", "fmt": "pdf", "pages": pages, "size": after}],
            "facts": [["الحجم قبل", _size_text(before)], ["الحجم بعد", _size_text(after)], ["التوفير", f"{saved}%"]],
            "warnings": warnings, "before": before, "after": after}


# ---------------------------------------------------------------- page numbers and watermark

NUM_POS = ("bottom-center", "bottom-right", "bottom-left", "top-center", "top-right", "top-left")
NUM_STYLE = ("n", "n_of", "page_of")
SIZES = {"s": 9, "m": 11, "l": 14}
WM_ALPHA = {"light": 0.12, "medium": 0.22, "strong": 0.35}
WM_COLORS = {"gray": "#6B7280", "red": "#B42318", "blue": "#1D4E89"}
_EASTERN = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def stamp_options(raw: dict) -> dict:
    wm = re.sub(r"[\x00-\x1f\x7f]+", " ", str(raw.get("wm_text") or "")).strip()[:60]
    o = {"numbers": _flag(raw, "numbers", True), "pos": _pick(raw, "pos", NUM_POS, "bottom-center"),
         "style": _pick(raw, "style", NUM_STYLE, "n"), "start": _int(raw, "start", 1, 0, 9999),
         "digits": _pick(raw, "digits", ("latin", "arabic"), "latin"), "size": _pick(raw, "size", SIZES, "m"),
         "skip_first": _flag(raw, "skip_first", False),
         "wm_text": wm, "wm_style": _pick(raw, "wm_style", ("diagonal", "horizontal"), "diagonal"),
         "wm_alpha": _pick(raw, "wm_alpha", WM_ALPHA, "medium"), "wm_color": _pick(raw, "wm_color", WM_COLORS, "gray")}
    if not o["numbers"] and not o["wm_text"]:
        raise AnalysisError("اختر ترقيم الصفحات، أو اكتب نص العلامة المائية، أو الاثنين.")
    return o


def _number_text(o: dict, n: int, total: int) -> str:
    text = {"n": f"{n}", "n_of": f"{n} / {total}", "page_of": f"صفحة {n} من {total}"}[o["style"]]
    return text.translate(_EASTERN) if o["digits"] == "arabic" else text


def _overlay(o: dict, sizes: list[tuple[float, float]]) -> bytes:
    """One overlay page per PDF page (same size), carrying its number and the watermark."""
    from reportlab.lib import colors
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen.canvas import Canvas
    branding.register_fonts()
    buf = io.BytesIO()
    c = Canvas(buf)
    total = len(sizes) + o["start"] - 1
    fsize = SIZES[o["size"]]
    wm = branding.ar(o["wm_text"]) if o["wm_text"] else ""
    for i, (w, h) in enumerate(sizes):
        c.setPageSize((w, h))
        if wm:
            c.saveState()
            c.setFillColor(colors.HexColor(WM_COLORS[o["wm_color"]]))
            c.setFillAlpha(WM_ALPHA[o["wm_alpha"]])
            angle = math.degrees(math.atan2(h, w)) if o["wm_style"] == "diagonal" else 0
            span = (math.hypot(w, h) if angle else w) * 0.72
            size = max(14.0, min(110.0, span / max(stringWidth(wm, "Amiri-Bold", 1), 1)))
            c.translate(w / 2, h / 2)
            c.rotate(angle)
            c.setFont("Amiri-Bold", size)
            c.drawCentredString(0, -size * 0.3, wm)
            c.restoreState()
        if o["numbers"] and not (o["skip_first"] and i == 0):
            text = branding.ar(_number_text(o, i + o["start"], total))
            vert, side = o["pos"].split("-")
            margin = max(18.0, min(w, h) * 0.05)
            y = margin * 0.75 if vert == "bottom" else h - margin * 0.75 - fsize
            c.setFont("Amiri", fsize)
            c.setFillColor(colors.HexColor("#374151"))
            if side == "center":
                c.drawCentredString(w / 2, y, text)
            elif side == "right":
                c.drawRightString(w - margin, y, text)
            else:
                c.drawString(margin, y, text)
        c.showPage()
    c.save()
    return buf.getvalue()


def _stamp(files, raw, token, work) -> dict:
    import pymupdf
    if len(files) != 1:
        raise AnalysisError("ارفع ملف PDF واحدًا.")
    name, src = files[0]
    o = stamp_options(raw)
    doc = _open(name, _src_path(src, work, 0))
    try:
        for page in doc:
            if page.rotation:
                page.remove_rotation()  # the page drawn upright, so the overlay lands where the reader looks
        sizes = [(p.rect.width, p.rect.height) for p in doc]
        ov = pymupdf.open("pdf", _overlay(o, sizes))
        try:
            for i, page in enumerate(doc):
                page.show_pdf_page(page.rect, ov, i, overlay=True)
        finally:
            ov.close()
        pages = doc.page_count
        _save(doc, _path(token, "out0.pdf"))
    finally:
        doc.close()
    size = _path(token, "out0.pdf").stat().st_size
    done = (["ترقيم الصفحات"] if o["numbers"] else []) + (["العلامة المائية"] if o["wm_text"] else [])
    return {"outputs": [{"index": 0, "name": f"{stem(name)} - مرقّم.pdf" if o["numbers"] else f"{stem(name)} - علامة مائية.pdf",
                         "fmt": "pdf", "pages": pages, "size": size}],
            "facts": [["الصفحات", branding.pages_text(pages)], ["أُضيف", " و".join(done)]], "warnings": []}


# ---------------------------------------------------------------- pages to pictures

DPIS = {"low": 100, "medium": 150, "high": 200}


def _images(files, raw, token, work) -> dict:
    import pymupdf
    if len(files) != 1:
        raise AnalysisError("ارفع ملف PDF واحدًا.")
    name, src = files[0]
    fmt = _pick(raw, "format", ("png", "jpg"), "png")
    dpi = DPIS[_pick(raw, "quality", DPIS, "medium")]
    doc = _open(name, _src_path(src, work, 0))
    base = stem(name)
    images = []
    try:
        s, e, notes = _range(raw, doc.page_count, IMAGES_MAX_PAGES)
        width = len(str(e))
        for n in range(s, e + 1):
            page = doc[n - 1]
            zoom = dpi / 72
            longest = max(page.rect.width, page.rect.height) * zoom
            if longest > IMAGE_MAX_SIDE:
                zoom *= IMAGE_MAX_SIDE / longest
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            path = _path(token, f"img{n}.{fmt}")
            if fmt == "png":
                pix.save(str(path), output="png")
            else:
                pix.save(str(path), output="jpg", jpg_quality=88)
            images.append((f"{base}-{str(n).zfill(width)}.{fmt}", path, n, pix.width, pix.height))
            pix = None
    finally:
        doc.close()
        tempfiles.release_mupdf()
    if len(images) == 1:
        nm, path, n, w, h = images[0]
        os.replace(path, _path(token, f"out0.{fmt}"))
        outputs = [{"index": 0, "name": nm, "fmt": fmt, "pages": 1, "size": _path(token, f"out0.{fmt}").stat().st_size,
                    "page": n}]
    else:
        zpath = _path(token, "out0.zip")
        tmp = zpath.with_name(f".{zpath.name}.{secrets.token_hex(4)}.part")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:  # pictures are compressed already
            for nm, path, *_ in images:
                z.write(path, nm)
        os.replace(tmp, zpath)
        outputs = [{"index": 0, "name": f"{base} - صور.zip", "fmt": "zip", "pages": len(images), "size": zpath.stat().st_size}]
    return {"outputs": outputs, "pictures": [{"page": n, "name": nm, "w": w, "h": h} for nm, _, n, w, h in images],
            "ext": fmt, "facts": [["الصور", str(len(images))], ["الدقة", f"{dpi} نقطة في البوصة"],
                                  ["الصيغة", fmt.upper()]], "warnings": notes}


# ---------------------------------------------------------------- PowerPoint and Excel to PDF

def _office(files, raw, token, work) -> dict:
    if len(files) > OFFICE_MAX_FILES:
        raise AnalysisError(f"يمكن تحويل {OFFICE_MAX_FILES} ملفات كحد أقصى في المرة الواحدة.")
    if not doc_convert.word_available():
        raise AnalysisError("التحويل إلى PDF غير متاح على الخادم حاليًا.")
    one_page = _flag(raw, "one_page", False)
    names = doc_convert._unique([f"{stem(n)}.pdf" for n, _ in files])
    lo = Path(tempfile.mkdtemp(prefix=".lo-", dir=CACHE_DIR))
    outputs, failed = [], []
    try:
        groups: dict[str, list] = {"impress": [], "calc": []}
        for i, (name, src) in enumerate(files):
            ext = Path(name).suffix.lower()
            if ext not in OFFICE_EXT:
                raise AnalysisError(f"صيغة «{Path(name).name}» غير مدعومة؛ الملفات بصيغة PowerPoint أو Excel.")
            dest = lo / f"f{i}{ext}"
            try:
                if ext in doc_convert.OOXML_MAIN:
                    doc_convert._safe_docx(Path(src) if isinstance(src, Path) else _src_path(src, work, i), dest)
                elif isinstance(src, Path):
                    shutil.copyfile(src, dest)
                else:
                    dest.write_bytes(bytes(src))
                groups["calc" if ext in (".xlsx", ".xls") else "impress"].append(dest)
            except AnalysisError as exc:
                failed.append(str(exc))
        if groups["impress"]:
            doc_convert.soffice_convert(groups["impress"], lo)
        if groups["calc"]:
            target = 'pdf:calc_pdf_Export:{"SinglePageSheets":{"type":"boolean","value":"true"}}' if one_page else "pdf"
            doc_convert.soffice_convert(groups["calc"], lo, target=target)
        for i, (name, _) in enumerate(files):
            made = lo / f"f{i}.pdf"
            if not made.is_file() or made.stat().st_size == 0:
                if not any(Path(name).name in f for f in failed):
                    failed.append(f"تعذّر تحويل «{Path(name).name}»؛ قد يكون محميًا بكلمة مرور أو تالفًا.")
                continue
            index = len(outputs)
            out = _path(token, f"out{index}.pdf")
            os.replace(made, out)
            outputs.append({"index": index, "name": names[i], "fmt": "pdf", "source": Path(name).name,
                            "pages": doc_convert._page_count(out), "size": out.stat().st_size})
    finally:
        shutil.rmtree(lo, ignore_errors=True)
    if not outputs:
        raise AnalysisError(failed[0] if failed else "تعذّر تحويل الملفات.")
    pages = sum(o["pages"] for o in outputs)
    warnings = list(failed)
    if any(Path(n).suffix.lower() in (".xlsx", ".xls") for n, _ in files) and not one_page:
        warnings.append("الجداول العريضة تُقسم على أكثر من صفحة حسب إعدادات الطباعة في الملف؛ اختر «كل ورقة في صفحة واحدة» لتظهر كاملة.")
    return {"outputs": outputs, "facts": [["الملفات", str(len(outputs))], ["الصفحات", branding.pages_text(pages)]],
            "warnings": warnings}


# ---------------------------------------------------------------- tables to Excel

_AR = re.compile(r"[\u0600-\u06FF]")


def _cell(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _page_words(page) -> list[dict]:
    """The page's words in reading order inside each word (Arabic right to left), with their boxes."""
    import pdf_embedded
    lines = pdf_embedded.lines_mupdf(page)
    words, _ = pdf_embedded.words_from_lines(lines) if lines else ([], None)
    return words


def _cell_words(words: list[dict], bbox) -> str:
    import pdf_embedded
    import pdf_ocr
    x0, y0, x1, y1 = bbox
    inside = [w for w in words if x0 - 1 <= (w["x0"] + w["x1"]) / 2 <= x1 + 1 and y0 - 1 <= (w["y0"] + w["y1"]) / 2 <= y1 + 1]
    if not inside:
        return ""
    rtl = bool(_AR.search(" ".join(w["t"] for w in inside)))
    lines: list[list[dict]] = []
    for w in sorted(inside, key=lambda w: (w["y0"] + w["y1"]) / 2):
        h = max(w["y1"] - w["y0"], 1)
        if lines and abs((w["y0"] + w["y1"]) / 2 - sum((v["y0"] + v["y1"]) / 2 for v in lines[-1]) / len(lines[-1])) < 0.5 * h:
            lines[-1].append(w)
        else:
            lines.append([w])
    out = []
    for ln in lines:
        ln.sort(key=lambda w: w["x0"], reverse=rtl)
        out.append(pdf_ocr._fix_parens(" ".join(pdf_embedded.rtl_token(w["t"]) if rtl else w["t"] for w in ln)))
    return _cell(" ".join(out))


def _merged_share(tables) -> float:
    """How much of the found grid is cells swallowed by a neighbour: high when the finder missed the
    lines between cells (cells drawn as separate boxes, for example)."""
    cells = [c for t in tables for r in t.rows for c in r.cells]
    return sum(c is None for c in cells) / len(cells) if cells else 0.0


def _find(page, **kw):
    try:
        return page.find_tables(**kw).tables
    except Exception:
        return []


def _page_tables(page) -> list[list[list[str]]]:
    """The tables found on a page, as rows of cell texts. Ruled tables first; when their grid comes out
    merged, the page's layout is read as well and the better grid kept; pages without lines are read by
    the alignment of their text. Cell texts come from the page's own words in reading order (MuPDF's raw
    text of an Arabic cell is in drawing order, letters reversed)."""
    tabs = _find(page, strategy="lines")
    if tabs and _merged_share(tabs) > 0.3:
        other = _find(page, strategy="lines", union=True)
        if other and _merged_share(other) < _merged_share(tabs):
            tabs = other
    if not tabs:
        tabs = _find(page, strategy="text")
    words = _page_words(page) if tabs else []
    found = []
    for t in tabs:
        rows = [[_cell_words(words, c) if c else "" for c in row.cells] for row in t.rows]
        rows = [r for r in rows if any(r)]
        if len(rows) >= 2 and max(len(r) for r in rows) >= 2:
            if _rtl_table(rows):
                rows = [list(reversed(r)) for r in rows]  # first column = the right-most one, as it is read
            found.append(rows)
    return found


def _rtl_table(rows: list[list[str]]) -> bool:
    text = " ".join(" ".join(r) for r in rows)
    return len(_AR.findall(text)) > len(text) * 0.15


def _tables(files, raw, token, work) -> dict:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    if len(files) != 1:
        raise AnalysisError("ارفع ملف PDF واحدًا.")
    name, src = files[0]
    doc = _open(name, _src_path(src, work, 0))
    tables = []
    try:
        s, e, notes = _range(raw, doc.page_count, TABLES_MAX_PAGES)
        for n in range(s, e + 1):
            for rows in _page_tables(doc[n - 1]):
                tables.append((n, rows))
                if len(tables) >= TABLES_MAX:
                    break
            if len(tables) >= TABLES_MAX:
                notes.append(f"نُقل أول {TABLES_MAX} جدول فقط.")
                break
    finally:
        doc.close()
        tempfiles.release_mupdf()
    if not tables:
        raise AnalysisError("لم أجد جداول في الصفحات المختارة. إن كان الملف مصوّرًا فحوّله أولًا بأداة التعرّف الضوئي.")
    one_sheet = _flag(raw, "one_sheet", False)
    wb = Workbook()
    wb.remove(wb.active)
    head_fill = PatternFill("solid", fgColor="E8EEF4")
    thin = Side(style="thin", color="C9D2DC")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    ws = None
    row_at = 1
    for k, (page_no, rows) in enumerate(tables, 1):
        if ws is None or not one_sheet:
            ws = wb.create_sheet(f"جدول {k} - ص{page_no}"[:31] if not one_sheet else "الجداول")
            row_at = 1
            ws.sheet_view.rightToLeft = _rtl_table(rows)
        elif one_sheet:
            ws.cell(row=row_at, column=1, value=f"جدول {k} (صفحة {page_no})").font = Font(bold=True)
            row_at += 1
        width = max(len(r) for r in rows)
        for r_i, row in enumerate(rows):
            for c_i in range(width):
                v = row[c_i] if c_i < len(row) else ""
                cell = ws.cell(row=row_at, column=c_i + 1, value=_number(v))
                cell.border = box
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if r_i == 0:
                    cell.font = Font(bold=True)
                    cell.fill = head_fill
            row_at += 1
        for c_i in range(width):
            longest = max((len(str(r[c_i])) if c_i < len(r) else 0) for r in rows)
            letter = get_column_letter(c_i + 1)
            ws.column_dimensions[letter].width = max(ws.column_dimensions[letter].width or 0, min(60, max(10, longest * 1.1)))
        row_at += 1
    out = _path(token, "out0.xlsx")
    tmp = out.with_name(f".{out.name}.{secrets.token_hex(4)}.part")
    wb.save(str(tmp))
    os.replace(tmp, out)
    preview = [{"page": p, "rows": rows[:12], "more": max(0, len(rows) - 12)} for p, rows in tables[:3]]
    return {"outputs": [{"index": 0, "name": f"{stem(name)} - جداول.xlsx", "fmt": "xlsx", "pages": e - s + 1,
                         "size": out.stat().st_size}],
            "tables": preview, "facts": [["الجداول", str(len(tables))], ["الصفحات المفحوصة", str(e - s + 1)]],
            "warnings": notes + ["راجع الجداول بعد التنزيل: الخلايا المدمجة والجداول بلا حدود قد تحتاج ترتيبًا يدويًا."]}


_NUM = re.compile(r"^-?\d{1,15}(?:[.,]\d+)?$")


def _number(v: str):
    """A cell that is just a number goes into Excel as a number (so it can be summed); anything else as text."""
    t = v.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789."))
    if _NUM.match(t) and not (len(t) > 1 and t.startswith("0") and not t.startswith("0.")):
        try:
            return float(t.replace(",", ".")) if ("." in t or "," in t) else int(t)
        except ValueError:
            return v
    return v


# ---------------------------------------------------------------- entry points

OPS = {"merge": _merge, "compress": _compress, "stamp": _stamp, "images": _images, "office": _office, "tables": _tables}


def start(op: str, files: list[tuple[str, bytes | Path]], raw: dict) -> dict:
    if op not in OPS:
        raise AnalysisError("العملية غير معروفة.")
    if not files:
        raise AnalysisError("ارفع ملفًا واحدًا على الأقل.")
    raw = raw if isinstance(raw, dict) else {}
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tempfiles.sweep(_cache())
    token = secrets.token_urlsafe(24)
    work = Path(tempfile.mkdtemp(prefix=".in-", dir=CACHE_DIR))
    try:
        result = OPS[op](files, raw, token, work)
    except AnalysisError:
        raise
    except Exception as exc:
        storage.log_error(f"pdf_tools.{op}", exc, {"files": len(files)})
        raise AnalysisError("تعذّرت معالجة الملف؛ تأكد أنه سليم ثم أعد المحاولة.")
    finally:
        shutil.rmtree(work, ignore_errors=True)
        for _, src in files:  # spooled uploads were ours to remove
            if isinstance(src, Path):
                src.unlink(missing_ok=True)
        tempfiles.release_mupdf()
    meta = {"op": op, **result}
    tempfiles.write_atomic(_path(token, "json"), json.dumps(meta, ensure_ascii=False))
    log.info("op=%s files=%d outputs=%d", op, len(files), len(result["outputs"]))
    return {"token": token, **meta}


def _output(payload: dict) -> tuple[dict, dict, Path]:
    payload = payload if isinstance(payload, dict) else {}
    token = payload.get("token")
    meta = _meta(token)
    index = payload.get("index", 0)
    outs = meta["outputs"]
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(outs):
        raise ValueError("الملف المطلوب غير موجود؛ ارفع الملفات مرة أخرى.")
    o = outs[index]
    path = _path(token, f"out{index}.{o['fmt']}")
    if not path.is_file():
        raise ValueError(EXPIRED_MSG)
    return meta, o, path


def output(payload: dict) -> tuple[Path, str, str, dict]:
    meta, o, path = _output(payload)
    return path, o["name"], MEDIA[o["fmt"]], meta


def preview(payload: dict) -> tuple[Path, str, str]:
    """What the page shows: a PDF result itself, or one page's picture (by page number) from "pages to pictures"."""
    payload = payload if isinstance(payload, dict) else {}
    meta = _meta(payload.get("token"))
    if meta["op"] == "images":
        try:
            page = int(payload.get("page"))
        except (TypeError, ValueError):
            page = meta["pictures"][0]["page"]
        pic = next((p for p in meta["pictures"] if p["page"] == page), None)
        if not pic:
            raise ValueError("الصفحة غير موجودة.")
        ext = meta["ext"]
        path = _path(payload["token"], f"img{page}.{ext}")
        if not path.is_file():
            path = _path(payload["token"], f"out0.{ext}")
        if not path.is_file():
            raise ValueError(EXPIRED_MSG)
        return path, pic["name"], MEDIA[ext]
    _, o, path = _output(payload)
    if o["fmt"] != "pdf":
        raise ValueError("المعاينة غير متاحة لهذا الملف؛ نزّله وافتحه.")
    return path, o["name"], MEDIA["pdf"]


def summary(meta: dict) -> dict:
    return {"facts": [tuple(f) for f in meta.get("facts", [])], "warnings": meta.get("warnings", [])}


def zip_all(payload: dict) -> tuple[Path, str, list[tuple[str, Path]]]:
    token = (payload or {}).get("token")
    meta = _meta(token)
    files = []
    for o in meta["outputs"]:
        path = _path(token, f"out{o['index']}.{o['fmt']}")
        if not path.is_file():
            raise ValueError(EXPIRED_MSG)
        files.append((o["name"], path))
    path = _path(token, "all.zip")
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for name, src in files:
            z.write(src, name)
    os.replace(tmp, path)
    return path, "ملفات PDF.zip", files
