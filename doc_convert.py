"""Word <-> PDF.

Word to PDF: LibreOffice (headless) lays the document out exactly as a word processor does, Arabic included. It
runs one conversion at a time (it needs ~230 MB) with a hard time limit, from a copy of the document stripped of
links to outside files, so opening a file never makes the server fetch anything.

PDF to Word: an editable document rebuilt from the PDF's own text (Arabic in reading order, repaired the same way
as the searchable-PDF tool), its tables and its pictures; scanned pages are read by OCR within a time budget. It
gives text to edit, not a copy of the page layout, and says so.

Uploads and results stay in the temporary cache under a random token, like the PDF splitter.
"""
import io
import json
import logging
import os
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import safety
import storage
import tempfiles
from analyzer import AnalysisError

log = logging.getLogger("platform.doc_convert")

MAX_MB = 50                 # one uploaded file
MAX_FILES = 10
MAX_PDF_PAGES = 300         # pages of one PDF turned into Word
MAX_TOTAL_PAGES = 600       # over all the PDFs of one request
MAX_IMAGES = 300            # pictures copied into one Word file
OCR_PAGES = 25              # scanned pages read by OCR in one request; later ones go in as pictures
OCR_BUDGET = 120            # seconds of OCR in one request
SOFFICE_TIMEOUT = 150       # seconds for one LibreOffice run (all the Word files of a request)
DOCX_MAX_UNZIPPED = 400 * 1024 * 1024
CACHE_TTL = 2 * 3600
CACHE_MAX_BYTES = 800 * 1024 * 1024
CACHE_DIR = storage.DATA_DIR / "cache" / "doc_convert"
PROFILE_DIR = storage.DATA_DIR / "lo-profile"
WORD_EXT = (".docx", ".doc")
DOCX_MEDIA = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
EXPIRED_MSG = "انتهت صلاحية الملفات على الخادم؛ ارفعها مرة أخرى."
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")
_ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
_BULLET = re.compile(r"^\s*(?:[•●▪■◦○◆♦\-–—*]|\(?[0-9٠-٩]{1,3}[)\-.\u066B/]|[أ-ي][)\-.])\s*")
_soffice_lock = threading.Lock()


# ---------------------------------------------------------------- cache

def _cache() -> tempfiles.Cache:
    return tempfiles.register("doc_convert", CACHE_DIR, CACHE_TTL, CACHE_MAX_BYTES, ("json",))


_cache()


def _path(token, suffix: str) -> Path:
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


def stem(name: str) -> str:
    name = re.sub(r"[\x00-\x1f\x7f/\\:*?\"<>|]+", " ", Path(str(name or "")).name)
    name = re.sub(r"\.(pdf|docx?|)$", "", name.strip(), flags=re.I)
    return re.sub(r"\s+", " ", name).strip(" .")[:80] or "document"


def _kind(name: str) -> str:
    low = name.lower()
    if low.endswith(".pdf"):
        return "pdf"
    if low.endswith(WORD_EXT):
        return "word"
    raise AnalysisError(f"صيغة الملف «{Path(name).name}» غير مدعومة؛ ارفع ملفات Word أو PDF.")


# ---------------------------------------------------------------- LibreOffice

def soffice_cmd() -> str | None:
    for name in (os.getenv("SOFFICE", ""), "soffice", "libreoffice"):
        if name and (shutil.which(name) or os.path.isfile(name)):
            return shutil.which(name) or name
    return None


def word_available() -> bool:
    return soffice_cmd() is not None


def _kill_group(proc) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        proc.kill()
    try:
        proc.communicate(timeout=5)
    except Exception:
        pass


def soffice_convert(sources: list[Path], outdir: Path, target: str = "pdf", timeout: float = SOFFICE_TIMEOUT) -> None:
    """Every file in `sources` converted into `outdir` (same stem, new extension) by one LibreOffice run.
    One run at a time on the whole server; a run past its time limit is killed with everything it started."""
    cmd = soffice_cmd()
    if not cmd:
        raise AnalysisError("التحويل من Word غير متاح على الخادم حاليًا.")
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(PROFILE_DIR), "LANG": "C.UTF-8",
           "LC_ALL": "C.UTF-8", "SAL_USE_VCLPLUGIN": "svp",
           # no proxy that works: a document can never make LibreOffice fetch a file from the network
           "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9", "no_proxy": ""}
    args = [cmd, "--headless", "--norestore", "--nologo", "--nodefault", "--nolockcheck", "--nofirststartwizard",
            f"-env:UserInstallation={PROFILE_DIR.resolve().as_uri()}", "--convert-to", target,
            "--outdir", str(outdir), *map(str, sources)]
    with _soffice_lock:
        t0 = time.monotonic()
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                env=env, start_new_session=True, cwd=str(outdir))
        try:
            _, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            raise AnalysisError("استغرق التحويل وقتًا أطول من المسموح؛ جرّب ملفات أقل أو أصغر.")
        except BaseException:
            _kill_group(proc)
            raise
        log.info("soffice files=%d target=%s rc=%s sec=%.1f", len(sources), target, proc.returncode,
                 time.monotonic() - t0)
        if proc.returncode != 0:
            log.warning("soffice failed: %s", err.decode("utf-8", "replace")[-300:])


_EXTERNAL = re.compile(rb'<Relationship\b[^>]*\bTargetMode="External"[^>]*/>')


OOXML_MAIN = {".docx": ("word/document.xml", "مستند Word صالحًا (docx)", "Word"),
              ".pptx": ("ppt/presentation.xml", "عرض PowerPoint صالحًا (pptx)", "PowerPoint"),
              ".xlsx": ("xl/workbook.xml", "مصنف Excel صالحًا (xlsx)", "Excel")}


def _safe_docx(src: Path, dest: Path) -> None:
    """A copy of an Office file (.docx, .pptx, .xlsx) without relationships to outside files (linked pictures,
    remote templates, linked workbooks, embedded frames): hyperlinks stay clickable. Refuses archives that would
    unpack to an unreasonable size."""
    main, valid, kind = OOXML_MAIN.get(dest.suffix.lower(), OOXML_MAIN[".docx"])
    try:
        with zipfile.ZipFile(src) as z:
            infos = z.infolist()
            if len(infos) > 20000 or sum(i.file_size for i in infos) > DOCX_MAX_UNZIPPED:
                raise AnalysisError(f"ملف {kind} «{src.name}» كبير جدًا بعد فك ضغطه.")
            if main not in z.namelist():
                raise AnalysisError(f"الملف ليس {valid}.")
            with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as out:
                for info in infos:
                    data = z.read(info)
                    if info.filename.endswith(".rels"):
                        data = _EXTERNAL.sub(lambda m: m.group(0) if b"/hyperlink" in m.group(0) else b"", data)
                    out.writestr(info, data)
    except zipfile.BadZipFile:
        raise AnalysisError(f"تعذّر فتح ملف {kind}؛ قد يكون تالفًا. احفظه من جديد ثم ارفعه.")


def _page_count(path: Path) -> int:
    import pymupdf
    with pymupdf.open(str(path)) as d:
        return d.page_count


def word_to_pdf(sources: list[tuple[str, Path]], outputs: list[Path]) -> list[dict]:
    """(display name, file) pairs -> PDFs written to `outputs`; returns facts per file (pages or an error)."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".lo-", dir=CACHE_DIR))
    try:
        inputs, failed = [], {}
        for i, (name, src) in enumerate(sources):
            dest = work / f"f{i}{Path(name).suffix.lower()}"
            try:
                if dest.suffix in OOXML_MAIN:
                    _safe_docx(src, dest)
                else:
                    shutil.copyfile(src, dest)
                inputs.append(dest)
            except AnalysisError as exc:
                failed[i] = str(exc)
        if inputs:
            soffice_convert(inputs, work)
        facts = []
        for i, (name, _) in enumerate(sources):
            made = work / f"f{i}.pdf"
            if i in failed or not made.is_file() or made.stat().st_size == 0:
                facts.append({"error": failed.get(i) or f"تعذّر تحويل «{name}»؛ قد يكون محميًا بكلمة مرور أو تالفًا."})
                continue
            os.replace(made, outputs[i])
            facts.append({"pages": _page_count(outputs[i])})
        return facts
    finally:
        shutil.rmtree(work, ignore_errors=True)


def docx_preview(src: Path, dest: Path) -> None:
    """How Word will show a document we made: the same file laid out by LibreOffice, as a PDF."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".lo-", dir=CACHE_DIR))
    try:
        shutil.copyfile(src, work / "preview.docx")
        soffice_convert([work / "preview.docx"], work, timeout=90)
        made = work / "preview.pdf"
        if not made.is_file():
            raise ValueError("تعذّر عرض المعاينة؛ نزّل الملف وافتحه في Word.")
        os.replace(made, dest)
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------- PDF -> Word: reading a page

def _rows(page) -> list[dict] | None:
    """The page's text lines in reading order: [{"cells": [text], "rtl", "y0", "y1", "x0", "x1", "h"}], or None
    when its text layer cannot be trusted (scanned, broken fonts)."""
    import pdf_embedded
    import pdf_ocr
    turned = page.rotation % 360 != 0
    lines = pdf_embedded.lines_mupdf(page, displayed=not turned)
    if not lines:
        return None
    words, _ = pdf_embedded.words_from_lines(lines)
    rules, hrules = pdf_embedded.rules(page) if not turned else ([], [])
    rows, text = pdf_ocr._layout(words, page.cropbox.width if turned else page.rect.width, True, True, rules, hrules)
    if not rows or not pdf_embedded.quality(text)["ok"]:
        return None
    out = []
    for r in rows:
        ws = [w for c in r["cells"] for w in c]
        if not ws:
            continue
        kept = [(c, _cell_text(c, pdf_ocr._fix_parens)) for c in r["cells"]]
        kept = [(c, t) for c, t in kept if t]
        if not kept:
            continue
        sizes = [w["st"][4] for w in ws if w.get("st") and w["st"][4] > 0]
        out.append({"cells": [t for _, t in kept], "rtl": r["rtl"],
                    "runs": [_cell_runs(c, pdf_ocr._fix_parens) for c, _ in kept],
                    "boxes": [(min(w["x0"] for w in c), min(w["y0"] for w in c), max(w["x1"] for w in c),
                               max(w["y1"] for w in c)) for c, _ in kept],
                    "y0": min(w["y0"] for w in ws), "y1": max(w["y1"] for w in ws),
                    "x0": min(w["x0"] for w in ws), "x1": max(w["x1"] for w in ws),
                    "h": pdf_ocr._median([w["y1"] - w["y0"] for w in ws], 10),
                    "pt": pdf_ocr._median(sizes, 0) if sizes else 0})
    return out or None


def _page_marks(page) -> dict:
    """The page's filled boxes (cell shading) and drawn lines (borders), in displayed coordinates."""
    fills, lines = [], []
    if page.rotation % 360:
        return {"fills": fills, "lines": lines}
    area = abs(page.rect)
    try:
        drawings = page.get_drawings()
    except Exception:
        drawings = []
    for d in drawings[:4000]:
        r = d.get("rect")
        if r is None:
            continue
        fill = d.get("fill")
        if fill and d.get("fill_opacity", 1) > 0.3:
            rgb = "".join(f"{max(0, min(255, round(v * 255))):02X}" for v in fill[:3])
            boxes = [it[1] for it in d.get("items", [])[:200] if it[0] == "re"] or [r]
            for q in boxes:  # one path can hold many boxes (every shaded row of a table)
                if rgb != "FFFFFF" and abs(q) < 0.6 * area and q.width > 4 and q.height > 4:
                    fills.append((q.x0, q.y0, q.x1, q.y1, rgb))
        if d.get("color") is not None or (fill and (r.width <= 3 or r.height <= 3)):
            for it in d.get("items", [])[:200]:
                if it[0] == "l":
                    a, b = it[1], it[2]
                    lines.append((min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y)))
                elif it[0] == "re":
                    q = it[1]
                    if q.width <= 3 or q.height <= 3:  # a thin filled box drawn as a line
                        lines.append((q.x0, q.y0, q.x1, q.y1))
                    else:
                        lines += [(q.x0, q.y0, q.x1, q.y0), (q.x0, q.y1, q.x1, q.y1),
                                  (q.x0, q.y0, q.x0, q.y1), (q.x1, q.y0, q.x1, q.y1)]
    return {"fills": fills, "lines": lines}


def _shade(box, fills) -> str | None:
    """The colour of the smallest filled box behind a cell's text."""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    best = None
    for x0, y0, x1, y1, rgb in fills:
        if x0 <= cx <= x1 and y0 <= cy <= y1 and (best is None or (x1 - x0) * (y1 - y0) < best[0]):
            best = ((x1 - x0) * (y1 - y0), rgb)
    return best[1] if best else None


def _ruled_box(x0, y0, x1, y1, lines) -> bool:
    """Lines drawn around or through a table's area: the table keeps its borders."""
    pad = 6
    return any(lx0 < x1 + pad and lx1 > x0 - pad and ly0 < y1 + pad and ly1 > y0 - pad for lx0, ly0, lx1, ly1 in lines)


_ENDS = (".", "؟", "?", ":", "!", "…", "؛", "»")


def _cell_text(words: list[dict], fix) -> str:
    """The words of one cell (or line) in reading order; lines a cell wraps over join with a space, but a short
    line or one that ends a sentence keeps its line break (a list of short lines in a box stays a list)."""
    lines: list[list[dict]] = []
    for w in words:
        if lines:
            last = lines[-1][-1]
            h = max(last["y1"] - last["y0"], 1)
            if abs((w["y0"] + w["y1"]) / 2 - (last["y0"] + last["y1"]) / 2) > 0.5 * h:
                lines.append([w])
                continue
            lines[-1].append(w)
        else:
            lines.append([w])
    if len(lines) == 1:
        return fix(" ".join(w["l"] for w in words)).strip()
    widths = [max(w["x1"] for w in ln) - min(w["x0"] for w in ln) for ln in lines]
    widest = max(widths) or 1
    out = ""
    for i, ln in enumerate(lines):
        text = fix(" ".join(w["l"] for w in ln)).strip()
        if i:
            prev = out.rstrip()
            soft = widths[i - 1] >= 0.75 * widest and not prev.endswith(_ENDS) and not _BULLET.match(text)
            out += " " if soft else "\n"
        out += text
    return out.strip()


def _cell_runs(words: list[dict], fix) -> list[list]:
    """The words of one cell as runs of one style each: [[text, style]], style from the PDF's fonts (None when
    the words bring none). Lines join as in _cell_text."""
    lines: list[list[dict]] = []
    for w in words:
        if lines:
            last = lines[-1][-1]
            h = max(last["y1"] - last["y0"], 1)
            if abs((w["y0"] + w["y1"]) / 2 - (last["y0"] + last["y1"]) / 2) > 0.5 * h:
                lines.append([w])
                continue
            lines[-1].append(w)
        else:
            lines.append([w])
    widths = [max(w["x1"] for w in ln) - min(w["x0"] for w in ln) for ln in lines]
    widest = max(widths) or 1
    runs: list[list] = []

    def put(text, st):
        if not text:
            return
        if runs and runs[-1][1] == st:
            runs[-1][0] += text
        else:
            runs.append([text, st])
    for i, ln in enumerate(lines):
        groups: list[list[dict]] = []
        for w in ln:
            if groups and groups[-1][-1].get("st") == w.get("st"):
                groups[-1].append(w)
            else:
                groups.append([w])
        first = fix(" ".join(w["l"] for w in groups[0])).strip()
        if i:
            prev = "".join(r[0] for r in runs).rstrip()
            soft = widths[i - 1] >= 0.75 * widest and not prev.endswith(_ENDS) and not _BULLET.match(first)
            put(" " if soft else "\n", runs[-1][1] if runs else None)
        for k, g in enumerate(groups):
            text = first if k == 0 else fix(" ".join(w["l"] for w in g)).strip()
            put((" " if k else "") + text, g[0].get("st"))
    if runs:
        runs[0][0] = runs[0][0].lstrip()
        runs[-1][0] = runs[-1][0].rstrip()
    return [r for r in runs if r[0]]


def _plain_rows(text: str) -> list[dict]:
    """Text without positions (OCR or MuPDF's plain reading): a blank line ends a paragraph."""
    out, y = [], 0.0
    for line in text.split("\n"):
        y += 10
        if not line.strip():
            y += 10
            continue
        cells = [c.strip() for c in line.split("\t") if c.strip()]
        out.append({"cells": cells, "rtl": bool(_ARABIC.search(line)), "y0": y, "y1": y + 9, "x0": 0, "x1": 0,
                    "h": 10, "plain": True})
    return out


def _images(doc, page, budget: list) -> list[dict]:
    """Pictures drawn on the page (not tiny icons), as PNG/JPEG bytes with their place."""
    import pymupdf
    out = []
    area = abs(page.rect)
    for item in page.get_images(full=True):
        xref = item[0]
        try:
            rects = page.get_image_rects(xref)
        except Exception:
            continue
        for rect in rects:
            rect = rect & page.rect
            if rect.is_empty or abs(rect) < 0.01 * area or rect.width < 30 or rect.height < 20:
                continue
            if budget[0] <= 0:
                return out
            try:
                data = _image_bytes(doc, xref)
            except Exception as exc:
                log.info("image %d skipped: %s", xref, exc)
                break
            if data:
                budget[0] -= 1
                out.append({"kind": "image", "y0": rect.y0, "data": data, "w": rect.width, "h": rect.height})
            break  # the same picture drawn again on this page is not copied twice
    return out


def _image_bytes(doc, xref: int) -> bytes | None:
    import pymupdf
    from PIL import Image
    info = doc.extract_image(xref)
    if not info:
        return None
    raw, ext = info.get("image") or b"", (info.get("ext") or "").lower()
    if ext in ("jpeg", "jpg", "png") and not info.get("smask"):
        try:
            with Image.open(io.BytesIO(raw)) as im:
                if im.width * im.height <= 12_000_000 and im.mode in ("RGB", "L", "RGBA", "P", "LA"):
                    return raw
        except Exception:
            pass
    pix = pymupdf.Pixmap(doc, xref)
    try:
        if info.get("smask"):
            pix = pymupdf.Pixmap(pix, pymupdf.Pixmap(doc, info["smask"]))
        if pix.colorspace and pix.colorspace.n not in (1, 3):
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        img = Image.open(io.BytesIO(pix.tobytes("png")))
    finally:
        pix = None
    if img.width > 2400:
        img = img.resize((2400, max(1, round(img.height * 2400 / img.width))))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False, compress_level=6)
    return buf.getvalue()


def _scanned(page, rows) -> bool:
    """A page that is one big picture with (almost) no readable text of its own."""
    if rows and sum(len(" ".join(r["cells"])) for r in rows) > 40:
        return False
    area = abs(page.rect)
    try:
        cover = max((abs(r & page.rect) for item in page.get_images(full=True) for r in page.get_image_rects(item[0])),
                    default=0)
    except Exception:
        cover = 0
    return cover >= 0.5 * area


# ---------------------------------------------------------------- PDF -> Word: writing the document

class _Writer:
    def __init__(self, first_page):
        from docx import Document
        from docx.shared import Pt
        self.doc = Document()
        sec = self.doc.sections[0]
        w, h = first_page.rect.width, first_page.rect.height
        sec.page_width, sec.page_height = Pt(w), Pt(h)
        margin = Pt(min(54, max(28, w * 0.07)))
        sec.left_margin = sec.right_margin = sec.top_margin = sec.bottom_margin = margin
        self.text_width = w - 2 * margin.pt
        style = self.doc.styles["Normal"]
        rpr = style.element.get_or_add_rPr()
        for child in list(rpr):
            rpr.remove(child)
        rpr.append(self._el("w:rFonts", ascii="Arial", hAnsi="Arial", cs="Arial", eastAsia="Arial"))
        rpr.append(self._el("w:sz", val="24"))
        rpr.append(self._el("w:szCs", val="24"))
        rpr.append(self._el("w:lang", val="en-US", bidi="ar-SA"))
        pf = style.paragraph_format
        pf.space_after, pf.space_before = Pt(4), Pt(0)
        self.started = False
        self.tables = self.images = 0

    @staticmethod
    def _q(tag: str):
        from docx.oxml.ns import qn
        return qn(tag)

    def _el(self, tag: str, **attrs):
        from docx.oxml import OxmlElement
        el = OxmlElement(tag)
        for k, v in attrs.items():
            el.set(self._q(f"w:{k}"), str(v))
        return el

    def _para(self, container, rtl: bool, align: str):
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        p = container.add_paragraph()
        if rtl:
            p._p.get_or_add_pPr().append(self._el("w:bidi"))
        if align == "center":
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER  # otherwise the paragraph starts on its own side (right in Arabic)
        return p

    def _run(self, p, text: str, rtl: bool, size: float | None = None, bold: bool = False, style: tuple | None = None,
             keep_white: bool = False):
        """One run; its properties written in the order the Word schema requires (Word refuses others).
        style: (family, bold, italic, RRGGBB, size) from the PDF, which wins over size and bold."""
        from docx.enum.text import WD_BREAK
        r = p.add_run()
        rpr = r._r.get_or_add_rPr()
        for child in list(rpr):
            rpr.remove(child)
        italic, color, font = False, None, None
        if style:
            font, sbold, italic, color, ssize = style
            bold = bold or sbold
            size = ssize if 4 <= ssize <= 96 else size
            if color in ("000000", "") or (not keep_white and _light(color)):
                color = None  # black is the default; white text belongs on a shading Word does not have here
        if font:
            rpr.append(self._el("w:rFonts", ascii=font, hAnsi=font, cs=font, eastAsia=font))
        if bold:
            rpr.append(self._el("w:b"))
            rpr.append(self._el("w:bCs"))
        if italic:
            rpr.append(self._el("w:i"))
            rpr.append(self._el("w:iCs"))
        if color:
            rpr.append(self._el("w:color", val=color))
        if size:
            half = int(round(size * 2))
            rpr.append(self._el("w:sz", val=half))
            rpr.append(self._el("w:szCs", val=half))
        if rtl:
            rpr.append(self._el("w:rtl"))
        for k, part in enumerate(text.split("\n")):
            if k:
                r.add_break(WD_BREAK.LINE)
            r.add_text(part)
        return r

    def _runs(self, p, runs: list, rtl: bool, size: float, bold: bool = False, keep_white: bool = False):
        for text, st in runs:
            self._run(p, text, rtl or bool(_ARABIC.search(text)), size, bold, st, keep_white)

    def page_break(self):
        from docx.enum.text import WD_BREAK
        if self.started:
            p = self.doc.add_paragraph()
            p.add_run().add_break(WD_BREAK.PAGE)

    def paragraph(self, text: str, rtl: bool, size: float, bold: bool = False, align: str = "start",
                  runs: list | None = None, before: float = 0, shade: str | None = None):
        from docx.shared import Pt
        p = self._para(self.doc, rtl, align)
        if before > 0:
            p.paragraph_format.space_before = Pt(round(min(before, 36)))
        if shade:  # the coloured band behind a title; shd comes after bidi and before jc in the schema
            ppr = p._p.get_or_add_pPr()
            el = self._el("w:shd", val="clear", color="auto", fill=shade)
            jc = ppr.find(self._q("w:jc"))
            (jc.addprevious if jc is not None else ppr.append)(el)
        self._runs(p, runs or [[text, None]], rtl, size, bold, keep_white=bool(shade) and not _light(shade))
        self.started = True

    def table(self, rows: list[list[str]], rtl: bool, size: float, runs: list | None = None,
              widths: list[float] | None = None, shades: list | None = None, borders: bool = True):
        from docx.shared import Pt
        cols = max(len(r) for r in rows)
        t = self.doc.add_table(rows=len(rows), cols=cols)
        t.style = self.doc.styles["Table Grid" if borders else "Normal Table"]
        tblpr = t._tbl.tblPr
        if rtl:  # the first column on the right; bidiVisual comes right after the table style in the schema
            style = tblpr.find(self._q("w:tblStyle"))
            (style.addnext if style is not None else lambda el: tblpr.insert(0, el))(self._el("w:bidiVisual"))
        if widths and len(widths) == cols:
            total = sum(widths) or 1
            twips = [max(360, int(self.text_width * 20 * w / total)) for w in widths]
            t.autofit = False
            grid = t._tbl.tblGrid
            for gc, tw in zip(grid.findall(self._q("w:gridCol")), twips):
                gc.set(self._q("w:w"), str(tw))
            for row in t.rows:
                for cell, tw in zip(row.cells, twips):
                    cell.width = Pt(tw / 20)
        for i, row in enumerate(rows):
            cells = row + [""] * (cols - len(row))
            for j, text in enumerate(cells):
                cell = t.cell(i, j)
                p = cell.paragraphs[0]
                if rtl or _ARABIC.search(text):
                    p._p.get_or_add_pPr().append(self._el("w:bidi"))
                shade = shades[i][j] if shades and i < len(shades) and j < len(shades[i]) else None
                if shade:
                    tcpr = cell._tc.get_or_add_tcPr()
                    tcpr.append(self._el("w:shd", val="clear", color="auto", fill=shade))
                cell_runs = runs[i][j] if runs and i < len(runs) and j < len(runs[i]) else None
                self._runs(p, cell_runs or [[text, None]], bool(_ARABIC.search(text)) or rtl, size,
                           keep_white=bool(shade) and not _light(shade))
        self.doc.add_paragraph()
        self.tables += 1
        self.started = True

    def image(self, data: bytes, width_pt: float, center: bool = True):
        from docx.shared import Pt
        p = self._para(self.doc, False, "center" if center else "start")
        try:
            p.add_run().add_picture(io.BytesIO(data), width=Pt(min(self.text_width, max(36, width_pt))))
            self.images += 1
        except Exception as exc:  # a picture format Word cannot hold: the text around it still goes in
            log.info("picture skipped: %s", exc)
        self.started = True


def _light(rgb: str | None) -> bool:
    if not rgb or len(rgb) != 6:
        return False
    r, g, b = (int(rgb[k:k + 2], 16) for k in (0, 2, 4))
    return 0.299 * r + 0.587 * g + 0.114 * b > 225


def _full_spans(table: dict) -> list[tuple[float, float]] | None:
    cols = max(len(r) for r in table["rows"])
    full = [b for b in table["boxes"] if len(b) == cols and all(b)]
    if not full:
        return None
    return [(min(r[j][0] for r in full), max(r[j][2] for r in full)) for j in range(cols)]


def _column(table: dict, box) -> int | None:
    """The column (reading order) whose text sits where this box sits."""
    spans = _full_spans(table)
    if not spans:
        return None
    cx = (box[0] + box[2]) / 2
    best = min(range(len(spans)), key=lambda j: 0 if spans[j][0] - 4 <= cx <= spans[j][1] + 4
               else min(abs(cx - spans[j][0]), abs(cx - spans[j][1])))
    return best


def _inside_grid(table: dict, row: dict, lines: list) -> bool:
    """A vertical line of the table runs past this row: the grid goes on."""
    spans = _full_spans(table)
    if not spans or not lines:
        return False
    x0, x1 = min(a for a, _ in spans) - 20, max(b for _, b in spans) + 20
    if not (x0 <= row["x0"] and row["x1"] <= x1):
        return False
    return any(lx1 - lx0 <= 3 and x0 <= lx0 <= x1 and ly0 <= row["y0"] + 1 and ly1 >= row["y1"] - 1
               for lx0, ly0, lx1, ly1 in lines)


def _widths(boxes_rows: list[list[tuple]], cols: int, lines: list | None = None) -> list[float] | None:
    """Column widths in reading order. From the table's own vertical lines when they divide it into exactly
    its columns; otherwise from where each column's text sits (a column reaches halfway to the next one).
    Rows with fewer cells do not count."""
    full = [b for b in boxes_rows if len(b) == cols and all(b)]
    if not full or cols < 2:
        return None
    spans = [(min(r[j][0] for r in full), max(r[j][2] for r in full)) for j in range(cols)]
    order = sorted(range(cols), key=lambda j: spans[j][0])  # left to right on the page
    y0, y1 = min(b[1] for r in full for b in r), max(b[3] for r in full for b in r)
    xs: list[float] = []
    for lx0, ly0, lx1, ly1 in lines or []:
        if lx1 - lx0 <= 3 and ly1 - ly0 > 4 and ly0 < y1 and ly1 > y0:
            x = (lx0 + lx1) / 2
            if all(abs(x - v) > 3 for v in xs):
                xs.append(x)
    xs.sort()
    inside = [x for x in xs if spans[order[0]][0] - 40 < x < spans[order[-1]][1] + 40]
    if len(inside) == cols + 1 and all(inside[k] <= spans[order[k]][0] + 2 and spans[order[k]][1] <= inside[k + 1] + 2
                                       for k in range(cols)):
        edges = inside
    else:
        edges = [spans[order[0]][0] - 4]
        for a, b in zip(order, order[1:]):
            edges.append((spans[a][1] + spans[b][0]) / 2)
        edges.append(spans[order[-1]][1] + 4)
    width = {j: max(edges[k + 1] - edges[k], 10) for k, j in enumerate(order)}
    return [width[j] for j in range(cols)]


def _size(h: float) -> float:
    """Font size (points) from the height of a line's glyph boxes."""
    return max(8.0, min(30.0, round(h / 1.25 * 2) / 2))


def _write_page(w: _Writer, items: list[dict], page_width: float, marks: dict | None = None) -> None:
    marks = marks or {"fills": [], "lines": []}
    rows = [i for i in items if i["kind"] == "row"]
    body_h = sorted(r["h"] for r in rows)[len(rows) // 2] if rows else 10
    left = min((r["x0"] for r in rows if not r.get("plain")), default=0)
    right = max((r["x1"] for r in rows if not r.get("plain")), default=page_width)
    span = max(right - left, 1)
    styled = any(st for r in rows for cell in r.get("runs") or [] for _, st in cell)
    blocks: list[dict] = []
    prev_y1 = None
    for it in items:
        last = blocks[-1] if blocks else None
        gap = it["y0"] - prev_y1 if prev_y1 is not None and not it.get("plain") else 0
        prev_y1 = it.get("y1", prev_y1)
        if it["kind"] == "image":
            blocks.append(it)
            continue
        runs = it.get("runs") or [[[c, None]] for c in it["cells"]]
        near = last and last["kind"] == "table" and it["y0"] - last["y1"] < 2.5 * it["h"]
        if near and len(it["cells"]) == 1 and not (it.get("boxes") and _inside_grid(last, it, marks["lines"])):
            near = False
        if near and len(it["cells"]) > 1:
            widths_now = {len(r) for r in last["rows"]}
            if len(last["rows"]) >= 2 and len(widths_now) == 1 and len(it["cells"]) not in widths_now \
                    and abs(len(it["cells"]) - next(iter(widths_now))) >= 2 and len(it["cells"]) > next(iter(widths_now)):
                near = False  # another, wider table starts right under this one
        if near:
            width = max(len(r) for r in last["rows"])
            cells, cell_runs, boxes = it["cells"], runs, it.get("boxes") or []
            if len(cells) < width and len(boxes) == len(cells):
                # a row with empty cells: each text goes to the column it sits in, not just the next free one
                cols = [_column(last, b) for b in boxes]
                if None not in cols and len(set(cols)) == len(cols):
                    placed, placed_runs, placed_boxes = [""] * width, [[] for _ in range(width)], [None] * width
                    for k, c in enumerate(cols):
                        placed[c], placed_runs[c], placed_boxes[c] = cells[k], runs[k], boxes[k]
                    cells, cell_runs, boxes = placed, placed_runs, placed_boxes
            if len(cells) > 1 or len(it["cells"]) == 1:
                last["rows"].append(cells)
                last["runs"].append(cell_runs)
                last["boxes"].append(boxes)
                last["ys"].append((it["y0"], it["y1"]))
                last["y1"] = it["y1"]
                continue
        if len(it["cells"]) > 1:
            blocks.append({"kind": "table", "rows": [it["cells"]], "runs": [runs], "boxes": [it.get("boxes") or []],
                           "ys": [(it["y0"], it["y1"])], "rtl": it["rtl"], "h": it["h"], "y0": it["y0"],
                           "y1": it["y1"], "x0": it["x0"], "x1": it["x1"], "gap": gap})
            continue
        text = it["cells"][0]
        if last and last["kind"] == "para" and not last["heading"]:
            full = last["width"] >= 0.8 * span or last.get("plain")
            same = abs(it["h"] - last["h"]) <= 0.18 * max(it["h"], last["h"]) and it["rtl"] == last["rtl"] \
                and not (it.get("pt") and last.get("pt") and abs(it["pt"] - last["pt"]) > 1)
            if full and same and it["y0"] - last["y1"] < (0.2 if it.get("plain") else 0.9) * it["h"] + (10 if it.get("plain") else 0) \
                    and not _BULLET.match(text) and not last["text"].rstrip().endswith((":", "：")):
                last["text"] += " " + text
                tail = runs[0]
                last["runs"].append([" ", tail[0][1] if tail else None])
                last["runs"].extend([list(r) for r in tail])
                last["y1"], last["width"] = it["y1"], it["x1"] - it["x0"]
                last["lines"] += 1
                continue
        width = it["x1"] - it["x0"]
        center = not it.get("plain") and abs((it["x0"] + it["x1"]) / 2 - (left + right) / 2) < 0.05 * span \
            and width < 0.7 * span
        heading = it["h"] >= 1.25 * body_h and len(text) <= 140
        blocks.append({"kind": "para", "text": text, "runs": [list(r) for r in runs[0]], "rtl": it["rtl"], "h": it["h"],
                       "shade": _shade((it["x0"], it["y0"], it["x1"], it["y1"]), marks["fills"]) if not it.get("plain") else None,
                       "y1": it["y1"], "width": width, "center": center, "heading": heading, "lines": 1,
                       "plain": it.get("plain"), "gap": gap, "pt": it.get("pt", 0)})
    for b in blocks:
        if b["kind"] == "table" and len(b["rows"]) == 1:  # one line in columns (a header, "name: ...") is not a table
            joined = []
            for k, cell in enumerate(b["runs"][0]):
                if k:
                    joined.append(["\t", None])
                joined.extend(cell)
            b = {"kind": "para", "text": "\t".join(b["rows"][0]), "runs": joined, "rtl": b["rtl"], "h": b["h"],
                 "center": False, "heading": False, "lines": 1, "gap": b.get("gap", 0)}
        before = max(0.0, b.get("gap", 0) - 0.9 * b.get("h", 10)) if styled else 0
        if b["kind"] == "image":
            w.image(b["data"], b["w"])
        elif b["kind"] == "table":
            cols = max(len(r) for r in b["rows"])
            shades = None
            if marks["fills"]:
                spans = _full_spans(b)
                shades = []
                for row, (ry0, ry1) in zip(b["boxes"], b["ys"]):
                    line = []
                    for j in range(cols):
                        box = row[j] if j < len(row) else None
                        if box is None and spans and j < len(spans):  # an empty cell: where its column crosses the row
                            box = (spans[j][0], ry0, spans[j][1], ry1)
                        line.append(_shade(box, marks["fills"]) if box else None)
                    shades.append(line)
            borders = _ruled_box(b["x0"], b["y0"], b["x1"], b["y1"], marks["lines"]) if styled else True
            w.table(b["rows"], b["rtl"], _size(b["h"]), runs=b["runs"], widths=_widths(b["boxes"], cols, marks["lines"]),
                    shades=shades, borders=borders)
        else:
            # a heading is a short line in a larger size; a paragraph that wrapped is never one. When the PDF
            # gives its own fonts, its bold is used as it is
            heading = b["heading"] and b["lines"] == 1 and not styled
            w.paragraph(b["text"], b["rtl"], _size(b["h"]), bold=heading,
                        align="center" if b["center"] else "start", runs=b["runs"], before=before, shade=b.get("shade"))


def _running_key(row: dict) -> str:
    return re.sub(r"[0-9٠-٩]+", "#", " ".join(row["cells"])).strip()


def _edge(row: dict, page) -> bool:
    h = page.rect.height
    return not row.get("plain") and (row["y1"] < 0.09 * h or row["y0"] > 0.91 * h)


def _running_lines(doc, read: list) -> set[str]:
    """Header and footer lines printed on most pages (title, "page 3 of 29"): Word gets the text once, not a
    copy of them on every page."""
    if len(read) < 3:
        return set()
    seen: dict[str, int] = {}
    for page, rows in zip(doc, read):
        for key in {_running_key(r) for r in rows or [] if _edge(r, page)}:
            seen[key] = seen.get(key, 0) + 1
    return {k for k, n in seen.items() if k and n >= max(3, 0.6 * len(read))}


def _is_running(row: dict, page, repeated: set) -> bool:
    return bool(repeated) and _edge(row, page) and _running_key(row) in repeated


def pdf_to_docx(src: Path, dest: Path, title: str, ocr_left: list, time_left: list) -> dict:
    """One PDF -> one editable Word file. ocr_left / time_left: the request's OCR budget, shared by its files."""
    import pymupdf
    import pdf_text
    from pdf_splitter import _open
    doc = _open(src)
    stats = {"pages": doc.page_count, "ocr": 0, "pictures": 0, "empty": 0}
    try:
        if doc.page_count > MAX_PDF_PAGES:
            raise AnalysisError(f"الملف «{title}» يحتوي {doc.page_count} صفحة؛ الحد الأقصى {MAX_PDF_PAGES} صفحة للتحويل إلى Word.")
        w = _Writer(doc[0])
        budget = [MAX_IMAGES]
        ocr_ok = pdf_text.ocr_available()
        read = [_rows(page) for page in doc]
        repeated = _running_lines(doc, read)
        for i, page in enumerate(doc):
            w.page_break()
            rows = read[i]
            if _scanned(page, rows):
                text = ""
                if ocr_ok and ocr_left[0] > 0 and time_left[0] > 0:
                    t0 = time.monotonic()
                    try:
                        text, _ = pdf_text._ocr(doc, i, timeout=min(pdf_text.OCR_TIMEOUT, max(5, time_left[0])))
                    except Exception as exc:
                        log.info("page %d: OCR failed: %s", i + 1, exc)
                    ocr_left[0] -= 1
                    time_left[0] -= time.monotonic() - t0
                if pdf_text.letters(text) >= 20:
                    stats["ocr"] += 1
                    _write_page(w, [{"kind": "row", **r} for r in _plain_rows(text)], page.rect.width)
                else:  # nothing readable (or no time left): the page goes in as a picture, nothing is lost
                    pix = page.get_pixmap(dpi=110, alpha=False)
                    w.image(pix.tobytes("jpeg", jpg_quality=80), w.text_width)
                    pix = None
                    stats["pictures"] += 1
                continue
            if rows is None:
                import pdf_ocr
                text = pdf_ocr._embedded_text(page)
                rows = _plain_rows(text) if pdf_text.letters(text) else []
            rows = [r for r in rows if not _is_running(r, page, repeated)]
            items = [{"kind": "row", **r} for r in rows] + _images(doc, page, budget)
            if not items:
                stats["empty"] += 1
                continue
            items.sort(key=lambda it: it["y0"])
            _write_page(w, items, page.rect.width, _page_marks(page))
        props = w.doc.core_properties
        props.title, props.author, props.comments = title[:200], "", "منصة أدوات الإنتاجية اليومية"
        stats["tables"], stats["images"] = w.tables, w.images
        tmp = dest.with_name(f".{dest.name}.{secrets.token_hex(4)}.part")
        w.doc.save(str(tmp))
        os.replace(tmp, dest)
        return stats
    finally:
        doc.close()
        tempfiles.release_mupdf()


# ---------------------------------------------------------------- the tool's steps

def _unique(names: list[str]) -> list[str]:
    seen, out = set(), []
    for n in names:
        base, ext = n.rsplit(".", 1)
        unique, k = n, 2
        while unique.lower() in seen:
            unique, k = f"{base} ({k}).{ext}", k + 1
        seen.add(unique.lower())
        out.append(unique)
    return out


def _warnings(direction: str, facts: list[dict]) -> list[str]:
    out = []
    if direction == "to_word":
        ocr = sum(f.get("ocr", 0) for f in facts)
        pics = sum(f.get("pictures", 0) for f in facts)
        if ocr:
            out.append(f"{ocr} صفحة ممسوحة ضوئيًا قُرئ نصها بالتعرّف الضوئي؛ راجع الكلمات قبل الاستخدام.")
        if pics:
            out.append(f"{pics} صفحة لم يُقرأ نصها، فأُدرجت صورةً كما هي.")
    return out


def start(files: list[tuple[str, bytes | Path]], options: dict) -> dict:
    if not files:
        raise AnalysisError("ارفع ملفًا واحدًا على الأقل.")
    if len(files) > MAX_FILES:
        raise AnalysisError(f"يمكن رفع {MAX_FILES} ملفات كحد أقصى في المرة الواحدة.")
    kinds = {_kind(name) for name, _ in files}
    if len(kinds) > 1:
        raise AnalysisError("ارفع ملفات من نوع واحد: ملفات Word لتحويلها إلى PDF، أو ملفات PDF لتحويلها إلى Word.")
    direction = "to_pdf" if kinds == {"word"} else "to_word"
    if direction == "to_pdf" and not word_available():
        raise AnalysisError("التحويل من Word غير متاح على الخادم حاليًا.")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tempfiles.sweep(_cache())
    token = secrets.token_urlsafe(24)
    sources = []
    try:
        for i, (name, data) in enumerate(files):
            ext = Path(name).suffix.lower().lstrip(".")
            path = _path(token, f"src{i}.{ext}")
            if isinstance(data, Path):
                os.replace(data, path)
            else:
                tempfiles.write_atomic(path, data)
            sources.append((Path(name).name[:200], path))
        out_ext = "pdf" if direction == "to_pdf" else "docx"
        names = _unique([f"{stem(n)}.{out_ext}" for n, _ in sources])
        outs = [_path(token, f"out{i}.{out_ext}") for i in range(len(sources))]
        if direction == "to_pdf":
            facts = word_to_pdf(sources, outs)
        else:
            facts, total = [], 0
            ocr_left, time_left = [OCR_PAGES], [float(OCR_BUDGET)]
            for (name, src), out in zip(sources, outs):
                try:
                    f = pdf_to_docx(src, out, stem(name), ocr_left, time_left)
                    total += f["pages"]
                    if total > MAX_TOTAL_PAGES:
                        raise AnalysisError(f"مجموع صفحات الملفات يتجاوز {MAX_TOTAL_PAGES} صفحة؛ ارفعها على دفعات.")
                    facts.append(f)
                except AnalysisError as exc:
                    if len(sources) == 1 or "مجموع" in str(exc):
                        raise
                    facts.append({"error": str(exc)})
                except Exception as exc:
                    storage.log_error("doc_convert.to_word", exc, {"files": len(sources)})
                    if len(sources) == 1:
                        raise AnalysisError("تعذّر تحويل هذا الملف إلى Word؛ قد تكون بعض صفحاته تالفة.")
                    facts.append({"error": f"تعذّر تحويل «{name}»؛ قد تكون بعض صفحاته تالفة."})
        outputs = []
        for i, ((name, src), f) in enumerate(zip(sources, facts)):
            src.unlink(missing_ok=True)  # the source is no longer needed: only results stay in the cache
            if "error" in f:
                outputs.append({"index": i, "source": name, "error": f["error"]})
                continue
            outputs.append({"index": i, "source": name, "name": names[i], "fmt": out_ext, "pages": f["pages"],
                            "size": outs[i].stat().st_size, "ocr": f.get("ocr", 0), "pictures": f.get("pictures", 0),
                            "tables": f.get("tables", 0), "images": f.get("images", 0)})
        if not any("error" not in o for o in outputs):
            if len(outputs) == 1:
                raise AnalysisError(outputs[0]["error"])
            raise AnalysisError("تعذّر تحويل كل الملفات المرفوعة؛ تأكد أنها غير محمية بكلمة مرور وغير تالفة.")
    except BaseException:
        tempfiles.remove_job(_cache(), token)
        raise
    meta = {"direction": direction, "outputs": outputs, "warnings": _warnings(direction, facts)}
    _save_meta(token, meta)
    log.info("convert direction=%s files=%d ok=%d", direction, len(outputs),
             sum(1 for o in outputs if "error" not in o))
    return {"token": token, **meta}


def _output(payload: dict) -> tuple[dict, dict, Path]:
    token = payload.get("token")
    meta = _meta(token)
    index = payload.get("index", 0)
    outputs = meta["outputs"]
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(outputs) or "error" in outputs[index]:
        raise ValueError("الملف المطلوب غير موجود؛ ارفع الملفات مرة أخرى.")
    o = outputs[index]
    path = _path(token, f"out{index}.{o['fmt']}")
    if not path.is_file():
        raise ValueError(EXPIRED_MSG)
    return meta, o, path


def output(payload: dict) -> tuple[Path, str, str]:
    _, o, path = _output(payload)
    return path, o["name"], "application/pdf" if o["fmt"] == "pdf" else DOCX_MEDIA


def preview(payload: dict) -> tuple[Path, str]:
    """A PDF to show in the page: the result itself, or a Word result laid out as Word shows it."""
    _, o, path = _output(payload)
    if o["fmt"] == "pdf":
        return path, o["name"]
    shown = _path(payload["token"], f"view{payload.get('index', 0)}.pdf")
    if not shown.is_file():
        if not word_available():
            raise ValueError("المعاينة غير متاحة؛ نزّل الملف وافتحه في Word.")
        docx_preview(path, shown)
    return shown, o["name"][:-5] + ".pdf"


def summary(payload: dict, every: bool = False) -> dict:
    meta = _meta(payload.get("token"))
    outs = [o for o in meta["outputs"] if "error" not in o]
    if not every:
        outs = [o for o in outs if o["index"] == payload.get("index", 0)][:1]
    import branding
    facts = [("الصفحات", branding.pages_text(sum(o["pages"] for o in outs)))]
    if every:
        facts.insert(0, ("الملفات", str(len(outs))))
    if meta["direction"] == "to_word":
        tables = sum(o.get("tables", 0) for o in outs)
        if tables:
            facts.append(("الجداول", str(tables)))
    return {"facts": facts, "warnings": meta.get("warnings", [])}


def zip_all(payload: dict) -> tuple[Path, str, list[tuple[str, Path]]]:
    token = payload.get("token")
    meta = _meta(token)
    files = []
    for o in meta["outputs"]:
        if "error" in o:
            continue
        path = _path(token, f"out{o['index']}.{o['fmt']}")
        if not path.is_file():
            raise ValueError(EXPIRED_MSG)
        files.append((o["name"], path))
    if not files:
        raise ValueError(EXPIRED_MSG)
    path = _path(token, "zip")
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.part")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for name, src in files:
                z.write(src, name)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    label = "ملفات PDF" if meta["direction"] == "to_pdf" else "ملفات Word"
    return path, f"{label} محوّلة.zip", files
