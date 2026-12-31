"""Signature and stamp on a PDF: upload the file, see its pages, place a drawn or uploaded signature and a stamp
where they belong, then download the signed copy.

Step 1 (start) keeps the upload under a random token, every page turned upright. Step 2 (page) draws one page
as a picture for placing the marks. Step 3 (apply) puts the pictures on the pages at the places chosen (fractions
of the page, so the size of the picture on screen does not matter) and keeps the signed file for preview and
download. Pictures are decoded and re-encoded with Pillow, never trusted as sent.
"""
import base64
import binascii
import io
import json
import logging
import os
import re
import secrets
from pathlib import Path

import branding
import safety
import storage
import tempfiles
from analyzer import AnalysisError

log = logging.getLogger("platform.pdf_sign")

MAX_MB = 100
MAX_PAGES = 300
MAX_MARKS = 30                 # signatures and stamps in one file
MAX_IMAGES = 6                 # different pictures among them (one signature on many pages is one picture)
IMAGE_MAX_BYTES = 4 * 1024 * 1024
IMAGE_MAX_SIDE = 1600          # px: a larger picture is scaled down, sharp enough to print
PAGE_WIDTH = 900               # px of the page picture used for placing
PAGE_MAX_PIXELS = 900 * 1400
CACHE_TTL = 2 * 3600
CACHE_MAX_BYTES = 600 * 1024 * 1024
CACHE_DIR = storage.DATA_DIR / "cache" / "pdf_sign"
EXPIRED_MSG = "انتهت صلاحية الملف على الخادم؛ ارفعه مرة أخرى."
KINDS = {"sign": "توقيع", "stamp": "ختم"}
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")
_DATA_URL = re.compile(r"^data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=\s]+)$")


def _cache() -> tempfiles.Cache:
    return tempfiles.register("pdf_sign", CACHE_DIR, CACHE_TTL, CACHE_MAX_BYTES, ("pdf", "json"))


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
    src = _path(token, "pdf")
    if not src.is_file():
        raise ValueError(EXPIRED_MSG)
    src.touch()
    return meta


def stem(name: str) -> str:
    s = Path(str(name)).stem.strip() or "ملف"
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s)[:80]


def _open(path: Path):
    import pymupdf
    try:
        doc = pymupdf.open(str(path), filetype="pdf")
    except Exception:
        raise AnalysisError("تعذّر فتح الملف؛ قد يكون تالفًا أو ليس ملف PDF.")
    if doc.needs_pass:
        doc.close()
        raise AnalysisError("الملف محمي بكلمة مرور؛ أزل الحماية ثم ارفعه.")
    if doc.page_count == 0:
        doc.close()
        raise AnalysisError("الملف لا يحتوي على صفحات.")
    return doc


def _save(doc, path: Path) -> None:
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.part")
    doc.save(str(tmp), garbage=3, deflate=True)
    os.replace(tmp, path)


# ---------------------------------------------------------------- step 1: upload

def start(files: list, options: dict) -> dict:
    if len(files) != 1 or not str(files[0][0]).lower().endswith(".pdf"):
        raise AnalysisError("ارفع ملف PDF واحدًا.")
    name, src = files[0]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tempfiles.sweep(_cache())
    token = secrets.token_urlsafe(24)
    work = CACHE_DIR / f".in-{secrets.token_hex(8)}.part"  # a leftover is swept as a half-written file
    try:
        if isinstance(src, Path):
            os.replace(src, work)
        else:
            tempfiles.write_atomic(work, bytes(src))
        doc = _open(work)
        try:
            if doc.page_count > MAX_PAGES:
                raise AnalysisError(f"الملف فيه {doc.page_count} صفحة، والحد {MAX_PAGES} صفحة.")
            for page in doc:
                if page.rotation:
                    page.remove_rotation()  # upright, so a mark lands where the reader sees the place
            sizes = [[round(p.rect.width, 1), round(p.rect.height, 1)] for p in doc]
            _save(doc, _path(token, "pdf"))
        finally:
            doc.close()
    finally:
        work.unlink(missing_ok=True)
        tempfiles.release_mupdf()
    meta = {"name": Path(str(name)).name[:200], "stem": stem(name), "pages": len(sizes), "sizes": sizes, "out": None}
    tempfiles.write_atomic(_path(token, "json"), json.dumps(meta, ensure_ascii=False))
    log.info("upload pages=%d", len(sizes))
    return {"token": token, "name": meta["name"], "pages": len(sizes), "sizes": sizes,
            "limits": {"marks": MAX_MARKS, "images": MAX_IMAGES}}


# ---------------------------------------------------------------- step 2: one page as a picture

def page(payload: dict) -> dict:
    import pymupdf
    payload = payload if isinstance(payload, dict) else {}
    token = payload.get("token")
    meta = _meta(token)
    n = payload.get("page")
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= meta["pages"]:
        raise ValueError(f"رقم صفحة غير صالح؛ الصفحات من 1 إلى {meta['pages']}.")
    doc = _open(_path(token, "pdf"))
    try:
        p = doc[n - 1]
        r = p.rect
        scale = PAGE_WIDTH / max(r.width, 1)
        if r.width * r.height * scale * scale > PAGE_MAX_PIXELS:
            scale = (PAGE_MAX_PIXELS / max(r.width * r.height, 1)) ** 0.5
        pix = p.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        src = "data:image/jpeg;base64," + base64.b64encode(pix.tobytes("jpeg", jpg_quality=80)).decode()
        out = {"page": n, "src": src, "w": pix.width, "h": pix.height}
        pix = None
    finally:
        doc.close()
        tempfiles.release_mupdf()
    return out


# ---------------------------------------------------------------- step 3: put the marks on

def _picture(data_url) -> bytes:
    """A picture sent as a data URL, checked and re-encoded as PNG (transparency kept), at most IMAGE_MAX_SIDE."""
    from PIL import Image
    m = _DATA_URL.match(data_url) if isinstance(data_url, str) else None
    if not m:
        raise ValueError("صورة التوقيع أو الختم غير صالحة؛ استخدم صورة PNG أو JPG.")
    try:
        raw = base64.b64decode(re.sub(r"\s", "", m.group(2)), validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("صورة التوقيع أو الختم غير صالحة.")
    if len(raw) > IMAGE_MAX_BYTES:
        raise ValueError(f"صورة التوقيع أو الختم أكبر من {IMAGE_MAX_BYTES // 1048576} ميجابايت.")
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.width * im.height > 40_000_000:
                raise ValueError("أبعاد الصورة كبيرة جدًا.")
            im = im.convert("RGBA")
    except ValueError:
        raise
    except Exception:
        raise ValueError("تعذّرت قراءة صورة التوقيع أو الختم.")
    box = im.getchannel("A").getbbox()  # trim the empty margins, so the mark is where the user put the ink
    if not box:
        raise ValueError("صورة التوقيع فارغة؛ ارسم التوقيع أو اختر صورة.")
    im = im.crop(box)
    if max(im.size) > IMAGE_MAX_SIDE:
        im.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE))
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _fraction(v, lo: float, hi: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        raise ValueError("موضع التوقيع أو الختم غير صالح.")
    return min(hi, max(lo, float(v)))


def _marks(payload: dict, total: int) -> tuple[list[dict], list[bytes]]:
    images = payload.get("images")
    marks = payload.get("marks")
    if not isinstance(images, list) or not isinstance(marks, list) or not marks:
        raise ValueError("أضف توقيعًا أو ختمًا إلى الصفحة أولًا.")
    if len(images) > MAX_IMAGES:
        raise ValueError(f"الحد {MAX_IMAGES} صور مختلفة في المرة الواحدة.")
    if len(marks) > MAX_MARKS:
        raise ValueError(f"الحد {MAX_MARKS} توقيعًا وختمًا في الملف الواحد.")
    pictures = [_picture(d) for d in images]
    out = []
    for m in marks:
        if not isinstance(m, dict):
            raise ValueError("بيانات التوقيع غير صالحة.")
        img = m.get("image")
        if isinstance(img, bool) or not isinstance(img, int) or not 0 <= img < len(pictures):
            raise ValueError("بيانات التوقيع غير صالحة.")
        kind = m.get("kind") if m.get("kind") in KINDS else "sign"
        everywhere = m.get("all") is True
        n = m.get("page")
        if not everywhere and (isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= total):
            raise ValueError(f"رقم صفحة غير صالح؛ الصفحات من 1 إلى {total}.")
        w = _fraction(m.get("w"), 0.02, 1.0)
        h = _fraction(m.get("h"), 0.005, 1.0)
        x = _fraction(m.get("x"), 0.0, 1.0 - w)
        y = _fraction(m.get("y"), 0.0, 1.0 - h)
        out.append({"image": img, "kind": kind, "pages": list(range(1, total + 1)) if everywhere else [n],
                    "x": x, "y": y, "w": w, "h": h})
    return out, pictures


def apply(payload: dict) -> dict:
    import pymupdf
    payload = payload if isinstance(payload, dict) else {}
    token = payload.get("token")
    meta = _meta(token)
    marks, pictures = _marks(payload, meta["pages"])
    doc = _open(_path(token, "pdf"))
    xrefs: dict[int, int] = {}  # one picture is stored once, however many pages show it
    counts = {"sign": 0, "stamp": 0}
    signed_pages = set()
    try:
        for m in marks:
            for n in m["pages"]:
                p = doc[n - 1]
                r = p.rect
                rect = pymupdf.Rect(r.x0 + m["x"] * r.width, r.y0 + m["y"] * r.height,
                                    r.x0 + (m["x"] + m["w"]) * r.width, r.y0 + (m["y"] + m["h"]) * r.height)
                if m["image"] in xrefs:
                    p.insert_image(rect, xref=xrefs[m["image"]], keep_proportion=True, overlay=True)
                else:
                    xrefs[m["image"]] = p.insert_image(rect, stream=pictures[m["image"]], keep_proportion=True, overlay=True)
                counts[m["kind"]] += 1
                signed_pages.add(n)
        out = _path(token, "out.pdf")
        _save(doc, out)
    finally:
        doc.close()
        tempfiles.release_mupdf()
    size = out.stat().st_size
    name = f"{meta['stem']} - موقّع.pdf" if counts["sign"] else f"{meta['stem']} - مختوم.pdf"
    facts = [["الصفحات", branding.pages_text(meta["pages"])]]
    if counts["sign"]:
        facts.append(["التوقيعات", str(counts["sign"])])
    if counts["stamp"]:
        facts.append(["الأختام", str(counts["stamp"])])
    facts.append(["على الصفحات", _pages_label(sorted(signed_pages))])
    meta["out"] = {"name": name, "size": size, "facts": facts}
    tempfiles.write_atomic(_path(token, "json"), json.dumps(meta, ensure_ascii=False))
    log.info("signed pages=%d marks=%d", len(signed_pages), sum(counts.values()))
    return {"token": token, "name": name, "pages": meta["pages"], "size": size, "facts": facts}


def _pages_label(pages: list[int]) -> str:
    parts, i = [], 0
    while i < len(pages):
        j = i
        while j + 1 < len(pages) and pages[j + 1] == pages[j] + 1:
            j += 1
        parts.append(str(pages[i]) if i == j else f"{pages[i]}-{pages[j]}")
        i = j + 1
    text = "، ".join(parts)
    return text if len(text) <= 60 else f"{len(pages)} صفحة"


def output(payload: dict) -> tuple[Path, str, dict]:
    payload = payload if isinstance(payload, dict) else {}
    meta = _meta(payload.get("token"))
    out = meta.get("out")
    path = _path(payload.get("token"), "out.pdf")
    if not out or not path.is_file():
        raise ValueError("ضع التوقيع أو الختم ثم اضغط «توقيع الملف» أولًا.")
    return path, out["name"], {"facts": [tuple(f) for f in out["facts"]], "warnings": []}
