"""User-uploaded files (organisation logos) stored under DATA_DIR/uploads."""
import io
import logging
import re
import os
import secrets
from pathlib import Path

import safety
import storage
import tempfiles

# Root for user uploads and saved outputs; point STORAGE_DIR at a persistent disk in production.
STORAGE_DIR = Path(os.getenv("STORAGE_DIR") or storage.DATA_DIR / "uploads")
LOGO_DIR = STORAGE_DIR / "logos"
MAX_LOGO_BYTES = 2 * 1024 * 1024
MAX_LOGO_SIDE = 600
_NAME_RE = re.compile(r"^u\d+-[0-9a-f]{16}\.png$")
log = logging.getLogger("platform.uploads")


class UploadError(ValueError):
    pass


def save_logo(uid: int, data: bytes) -> str:
    """Validate a PNG/JPG logo, re-encode it as a bounded PNG and return its file name."""
    if not data:
        raise UploadError("الملف فارغ.")
    if len(data) > MAX_LOGO_BYTES:
        raise UploadError("حجم الشعار يتجاوز 2 ميجابايت.")
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            probe.verify()
        if fmt not in ("PNG", "JPEG"):
            raise UploadError("صيغة الشعار غير مدعومة، استخدم PNG أو JPG.")
        img = Image.open(io.BytesIO(data))
        img.load()
    except UploadError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, *safety.IMAGE_ERRORS):
        raise UploadError("ملف الشعار غير صالح أو تالف.")
    try:
        out = img.convert("RGBA") if img.mode in ("P", "LA", "RGBA", "PA") or "transparency" in img.info else img.convert("RGB")
    finally:
        img.close()
    buf = io.BytesIO()
    try:
        out.thumbnail((MAX_LOGO_SIDE, MAX_LOGO_SIDE))
        out.save(buf, "PNG", optimize=True)
    finally:
        out.close()
    name = f"u{int(uid)}-{secrets.token_hex(8)}.png"
    tempfiles.write_atomic(LOGO_DIR / name, buf.getvalue())
    return name


def logo_path(name: str | None):
    if not name or not _NAME_RE.match(name):
        return None
    path = safety.contained(LOGO_DIR, LOGO_DIR / name)
    return path if path and path.is_file() else None


def delete_logo(name: str | None) -> None:
    path = logo_path(name)
    if path:
        try:
            path.unlink()
        except OSError as exc:
            log.warning("could not delete logo %s: %s", name, exc)
