"""Images to PDF: photos and scans, in the order the user set, one per page, turned the way the user turned them.

Every picture is checked by Pillow first (a renamed file or a decompression bomb never reaches the PDF writer).
A JPEG that needs no change goes into the PDF as it is (no quality lost, no time spent decoding); otherwise the
picture is re-encoded once. The result waits in the temporary cache under a random token, for the preview and
the download.
"""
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

log = logging.getLogger("platform.images_pdf")

MAX_IMAGES = 50
MAX_PIXELS = 60_000_000          # one picture (60 MP): bigger ones are refused before they are decoded
SMALL_SIDE = 2000                # "smaller file": the long side of each picture, in pixels
PAGE_SIZES = {"a4": (595.28, 841.89), "letter": (612.0, 792.0)}
FIT_LONG = 842.0                 # "page fits the picture": the long side of the page, in points
MARGINS = {"none": 0.0, "small": 18.0, "normal": 36.0}
EXTS = (".png", ".jpg", ".jpeg", ".webp")
CACHE_TTL = 2 * 3600
CACHE_MAX_BYTES = 600 * 1024 * 1024
CACHE_DIR = storage.DATA_DIR / "cache" / "images_pdf"
EXPIRED_MSG = "انتهت صلاحية الملف على الخادم؛ أنشئه مرة أخرى."
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")


def _cache() -> tempfiles.Cache:
    return tempfiles.register("images_pdf", CACHE_DIR, CACHE_TTL, CACHE_MAX_BYTES, ("json",))


_cache()


def _path(token, suffix: str) -> Path:
    if not isinstance(token, str) or not _TOKEN_RE.match(token):
        raise ValueError(EXPIRED_MSG)
    path = safety.contained(CACHE_DIR, CACHE_DIR / f"{token}.{suffix}")
    if path is None:
        raise ValueError(EXPIRED_MSG)
    return path


def options(raw: dict) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    pick = lambda key, choices, default: raw.get(key) if raw.get(key) in choices else default
    title = re.sub(r"[\x00-\x1f\x7f/\\:*?\"<>|]+", " ", str(raw.get("title") or "")).strip(" .")[:80]
    return {"size": pick("size", ("a4", "letter", "fit"), "a4"),
            "orient": pick("orient", ("auto", "portrait", "landscape"), "auto"),
            "margin": pick("margin", tuple(MARGINS), "small"),
            "quality": pick("quality", ("original", "small"), "original"),
            "rot": [int(c) % 4 for c in str(raw.get("rot") or "") if c in "0123"],
            "title": title or "صور"}


def _read(src) -> bytes:
    return src.read_bytes() if isinstance(src, Path) else bytes(src)


def _picture(name: str, data: bytes, turns: int, small: bool) -> tuple[bytes, int, int]:
    """(bytes the PDF can hold, width, height) of one picture, upright and turned `turns` x 90 degrees clockwise."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        im = Image.open(io.BytesIO(data))
        w, h = im.size
        if w * h > MAX_PIXELS:
            raise AnalysisError(f"الصورة «{name}» كبيرة جدًا ({w}×{h})؛ صغّرها ثم ارفعها.")
        fmt = im.format
        orient = (im.getexif() or {}).get(0x0112, 1)
        if fmt == "JPEG" and orient in (1, None) and not turns and not small and im.mode in ("RGB", "L", "CMYK"):
            return data, w, h  # as it is: no quality lost
        im.load()
    except AnalysisError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise AnalysisError(f"تعذّر قراءة الصورة «{name}»؛ قد تكون تالفة أو بصيغة غير مدعومة.")
    im = ImageOps.exif_transpose(im)
    if turns:
        im = im.rotate(-90 * turns, expand=True)
    if small and max(im.size) > SMALL_SIDE:
        im.thumbnail((SMALL_SIDE, SMALL_SIDE), Image.LANCZOS)
    buf = io.BytesIO()
    if im.mode in ("RGBA", "LA", "P") and not small:
        im = im.convert("RGBA") if im.mode != "LA" else im
        im.save(buf, "PNG", optimize=False, compress_level=6)  # transparency kept
    else:
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            back = Image.new("RGB", im.size, "white")
            back.paste(im, mask=im.split()[-1])
            im = back
        elif im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im.save(buf, "JPEG", quality=82 if small else 92, optimize=True)
    w, h = im.size
    return buf.getvalue(), w, h


def _page_size(opts: dict, w: int, h: int) -> tuple[float, float]:
    margin = MARGINS[opts["margin"]]
    if opts["size"] == "fit":
        scale = (FIT_LONG - 2 * margin) / max(w, h)
        return w * scale + 2 * margin, h * scale + 2 * margin
    pw, ph = PAGE_SIZES[opts["size"]]
    wide = w > h if opts["orient"] == "auto" else opts["orient"] == "landscape"
    return (ph, pw) if wide else (pw, ph)


def start(files: list[tuple[str, bytes | Path]], raw: dict) -> dict:
    import pymupdf
    if not files:
        raise AnalysisError("اختر صورة واحدة على الأقل.")
    if len(files) > MAX_IMAGES:
        raise AnalysisError(f"الحد الأقصى {MAX_IMAGES} صورة في الملف الواحد.")
    for name, _ in files:
        if not name.lower().endswith(EXTS):
            raise AnalysisError(f"صيغة «{Path(name).name}» غير مدعومة؛ الصور بصيغة JPG أو PNG أو WEBP.")
    opts = options(raw)
    margin = MARGINS[opts["margin"]]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tempfiles.sweep(_cache())
    token = secrets.token_urlsafe(24)
    out = pymupdf.open()
    try:
        for i, (name, src) in enumerate(files):
            turns = opts["rot"][i] if i < len(opts["rot"]) else 0
            data, w, h = _picture(Path(name).name, _read(src), turns, opts["quality"] == "small")
            pw, ph = _page_size(opts, w, h)
            page = out.new_page(width=pw, height=ph)
            box = pymupdf.Rect(margin, margin, pw - margin, ph - margin)
            scale = min(box.width / w, box.height / h)
            iw, ih = w * scale, h * scale
            x0, y0 = box.x0 + (box.width - iw) / 2, box.y0 + (box.height - ih) / 2
            page.insert_image(pymupdf.Rect(x0, y0, x0 + iw, y0 + ih), stream=data, keep_proportion=True)
            data = None
        branding.mupdf_metadata(out, opts["title"], creator="تحويل الصور إلى PDF")
        path = _path(token, "pdf")
        tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.part")
        out.save(str(tmp), garbage=3, deflate=True)
        os.replace(tmp, path)
    except AnalysisError:
        raise
    except Exception as exc:
        storage.log_error("images_pdf.start", exc, {"images": len(files)})
        raise AnalysisError("تعذّر إنشاء ملف PDF من هذه الصور؛ تأكد أنها صور سليمة ثم أعد المحاولة.")
    finally:
        out.close()
        tempfiles.release_mupdf()
    size = _path(token, "pdf").stat().st_size
    meta = {"name": f"{opts['title']}.pdf", "pages": len(files), "size": size}
    tempfiles.write_atomic(_path(token, "json"), json.dumps(meta, ensure_ascii=False))
    log.info("images=%d size=%d opts=%s/%s/%s/%s", len(files), size, opts["size"], opts["orient"], opts["margin"],
             opts["quality"])
    return {"token": token, **meta}


def output(payload: dict) -> tuple[Path, str, dict]:
    token = payload.get("token")
    try:
        meta = json.loads(_path(token, "json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(EXPIRED_MSG)
    path = _path(token, "pdf")
    if not path.is_file():
        raise ValueError(EXPIRED_MSG)
    return path, meta["name"], meta


def summary(meta: dict) -> dict:
    return {"facts": [("الصفحات", branding.pages_text(meta["pages"]))], "warnings": []}
