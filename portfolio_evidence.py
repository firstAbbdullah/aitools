"""Files used by the portfolio wizard ("ملف الإنجاز"): the teacher's own documents (qualification, CV, courses and
certificates) and the source files of the tool steps (schedule, curriculum, lesson). Every file is checked (extension, declared type, magic bytes, a real decode), kept
under a random name, and reachable only by its owner:

* signed-in users: STORAGE_DIR/portfolio/u<id>/<uuid>.<ext>, listed in db.portfolio_files (user_id scoped);
* visitors: DATA_DIR/cache/portfolio/<guest>_<uuid>.<ext> with a JSON sidecar, swept after GUEST_TTL. <guest> is
  a hash of an unguessable cookie token, so the token itself never appears on disk.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import db
import safety
import storage
import tempfiles
import uploads

PORTFOLIO_DIR = uploads.STORAGE_DIR / "portfolio"
GUEST_DIR = storage.DATA_DIR / "cache" / "portfolio"
GUEST_TTL = 6 * 3600
GUEST_CACHE = tempfiles.register("portfolio", GUEST_DIR, GUEST_TTL, 1024 * 1024 * 1024, required=("json",))

ID_RE = re.compile(r"^[0-9a-f]{32}$")
GUEST_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
IMAGE_EXT = ("png", "jpg", "jpeg")
ROLES = {  # what each kind of file may be
    "personal": ("pdf", "png", "jpg", "jpeg"),                              # step 1: qualification, CV, certificates
    "source": ("pdf", "xlsx", "xls", "csv", "png", "jpg", "jpeg", "webp"),   # steps 2-5: schedule, curriculum, lesson
    "deck": ("pdf",),                                                       # step 6: a lesson's slides (PDF)
    "exam": ("pdf",),                                                       # step 6: an exam paper (whole PDF)
    "evidence": ("pdf", "png", "jpg", "jpeg"),                              # step 7: evidence of the remedial work
    "logo": ("png", "jpg", "jpeg", "webp"),                                  # step 8: the logo of this portfolio
}
MAX_BYTES = {"image": 15 * 1024 * 1024, "pdf": 50 * 1024 * 1024, "sheet": 20 * 1024 * 1024,
             "deck": 100 * 1024 * 1024}  # a whole presentation saved as PDF; only its first page is kept
MAX_DECK_PAGES = 1000
MAX_OWNER_BYTES = 100 * 1024 * 1024       # all portfolio files of one account (the free quota)
MAX_GUEST_BYTES = 50 * 1024 * 1024        # all portfolio files of one visitor
MAX_GUEST_FILES = 160
MAX_PDF_PAGES = 80
MAX_IMAGE_SIDE = 2400                     # images are re-encoded no larger than this (EXIF dropped)
TYPES = {  # declared content types accepted for each extension (browsers sometimes send a generic one)
    "pdf": {"application/pdf"},
    "png": {"image/png"}, "jpg": {"image/jpeg", "image/pjpeg"}, "jpeg": {"image/jpeg", "image/pjpeg"},
    "webp": {"image/webp"},
    "xlsx": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
    "xls": {"application/vnd.ms-excel"},
    "csv": {"text/csv", "application/csv", "text/plain", "application/vnd.ms-excel"},
}
GENERIC_TYPES = {"", "application/octet-stream", "binary/octet-stream"}
MEDIA = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp",
         "xlsx": TYPES["xlsx"].copy().pop(), "xls": "application/vnd.ms-excel", "csv": "text/csv; charset=utf-8"}


class EvidenceError(ValueError):
    pass


@dataclass(frozen=True)
class Owner:
    """Whose files these are: ("u", "<user id>") or ("g", "<hash of the visitor token>")."""
    kind: str
    key: str

    @classmethod
    def user(cls, uid: int) -> "Owner":
        return cls("u", str(int(uid)))

    @classmethod
    def guest(cls, token: str) -> "Owner":
        if not GUEST_RE.match(token or ""):
            raise EvidenceError("جلسة غير صالحة؛ أعد تحميل الصفحة.")
        return cls("g", hashlib.sha256(token.encode()).hexdigest()[:32])

    @property
    def uid(self) -> int | None:
        return int(self.key) if self.kind == "u" else None


def kind_of(ext: str) -> str:
    return "pdf" if ext == "pdf" else "sheet" if ext in ("xlsx", "xls", "csv") else "image"


# ---------------------------------------------------------------- where a file lives (always resolved and contained)

def _user_dir(owner: Owner) -> Path:
    return PORTFOLIO_DIR / f"u{owner.key}"


def path_for(owner: Owner, fid: str, ext: str | None = None) -> Path | None:
    """The file's resolved path if it exists inside its owner's place, else None. The id is ours (uuid hex),
    the extension one we allow; links and anything resolving outside the folder are refused (Path.resolve)."""
    if not isinstance(fid, str) or not ID_RE.match(fid):
        return None
    meta = info(owner, fid) if ext is None else {"ext": ext}
    if not meta or meta["ext"] not in MEDIA:
        return None
    if owner.kind == "u":
        base, raw = PORTFOLIO_DIR, _user_dir(owner) / f"{fid}.{meta['ext']}"
    else:
        base, raw = GUEST_DIR, GUEST_DIR / f"{owner.key}_{fid}.{meta['ext']}"
    if raw.is_symlink():
        return None
    path = safety.contained(base, raw)
    if not path or not path.is_file():
        return None
    if owner.kind == "u" and not path.is_relative_to(_user_dir(owner).resolve()):
        return None
    return path


def info(owner: Owner, fid: str) -> dict | None:
    if not isinstance(fid, str) or not ID_RE.match(fid):
        return None
    if owner.kind == "u":
        rec = db.get_portfolio_file(owner.uid, fid)  # IDOR: another account's id reads as missing
        return {k: rec[k] for k in ("id", "role", "name", "ext", "size", "created_at")} if rec else None
    side = GUEST_DIR / f"{owner.key}_{fid}.json"
    if side.is_symlink() or not safety.contained(GUEST_DIR, side):
        return None
    try:
        return json.loads(side.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def public(meta: dict) -> dict:
    return {"id": meta["id"], "name": meta["name"], "role": meta["role"], "ext": meta["ext"], "size": meta["size"],
            "kind": kind_of(meta["ext"])}


def read(owner: Owner, fid: str) -> tuple[dict, bytes] | None:
    meta = info(owner, fid)
    path = path_for(owner, fid, meta["ext"]) if meta else None
    if not path:
        return None
    if owner.kind == "g":  # in use: keep the visitor's files alive
        now = time.time()
        for p in (path, GUEST_DIR / f"{owner.key}_{fid}.json"):
            try:
                os.utime(p, (now, now))
            except OSError:
                pass
    return meta, path.read_bytes()


def usage(owner: Owner) -> tuple[int, int]:
    if owner.kind == "u":
        return db.portfolio_usage(owner.uid)
    files = [p for p in GUEST_DIR.glob(f"{owner.key}_*.json")] if GUEST_DIR.is_dir() else []
    total = 0
    for side in files:
        try:
            total += json.loads(side.read_text(encoding="utf-8")).get("size", 0)
        except (OSError, ValueError):
            pass
    return len(files), total


# ---------------------------------------------------------------- checks

def _ext(filename: str) -> str:
    name = Path(str(filename or "")).name
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def clean_name(filename: str) -> str:
    """The original name, for display only (never used on disk)."""
    name = Path(str(filename or "").replace("\\", "/")).name
    name = re.sub(r"[\x00-\x1f\x7f<>:\"/\\|?*\u202a-\u202e\u2066-\u2069]", "", name).strip(" .")
    return name[:120] or "ملف"


def _image(data: bytes, ext: str) -> tuple[bytes, str]:
    """Decode for real (verify, then load under the pixel limit), then re-encode bounded and without metadata."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    expect = {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "webp": "WEBP"}[ext]
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            probe.verify()
        if fmt != expect:
            raise EvidenceError("نوع الصورة لا يطابق امتدادها.")
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            img = ImageOps.exif_transpose(img)
            alpha = img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)
            out = img.convert("RGBA" if alpha else "RGB")
    except EvidenceError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, *safety.IMAGE_ERRORS):
        raise EvidenceError("الصورة غير صالحة أو تالفة أو أبعادها كبيرة جدًا.")
    try:
        out.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        buf = io.BytesIO()
        if alpha:
            out.save(buf, "PNG", optimize=True)
            return buf.getvalue(), "png"
        out.save(buf, "JPEG", quality=88, optimize=True)
        return buf.getvalue(), "jpg"
    finally:
        out.close()


def _pdf(data: bytes) -> None:
    import pymupdf
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise EvidenceError("ملف PDF محمي بكلمة مرور؛ ارفع نسخة غير محمية.")
            if doc.page_count < 1:
                raise EvidenceError("ملف PDF لا يحتوي على صفحات.")
            if doc.page_count > MAX_PDF_PAGES:
                raise EvidenceError(f"ملف PDF أطول من {MAX_PDF_PAGES} صفحة.")
    except EvidenceError:
        raise
    except Exception:
        raise EvidenceError("ملف PDF تالف أو غير مقروء.")
    finally:
        tempfiles.release_mupdf()


def _first_page(data: bytes) -> bytes:
    """A lesson's presentation: only its first page is kept (a one-page PDF), whatever the length of the deck."""
    import pymupdf
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise EvidenceError("ملف PDF محمي بكلمة مرور؛ ارفع نسخة غير محمية.")
            if doc.page_count < 1:
                raise EvidenceError("ملف PDF لا يحتوي على صفحات.")
            if doc.page_count > MAX_DECK_PAGES:
                raise EvidenceError(f"ملف PDF أطول من {MAX_DECK_PAGES} صفحة.")
            with pymupdf.open() as out:
                out.insert_pdf(doc, from_page=0, to_page=0)
                return out.tobytes(garbage=3, deflate=True)
    except EvidenceError:
        raise
    except Exception:
        raise EvidenceError("ملف PDF تالف أو غير مقروء.")
    finally:
        tempfiles.release_mupdf()


def validate(role: str, filename: str, content_type: str, data: bytes) -> tuple[bytes, str]:
    """Returns the bytes to keep and their extension (images are re-encoded). Raises EvidenceError."""
    if role not in ROLES:
        raise EvidenceError("نوع الملف المطلوب غير معروف.")
    ext = _ext(filename)
    if ext not in ROLES[role]:
        allowed = "، ".join(sorted({e.upper().replace("JPEG", "JPG") for e in ROLES[role]}))
        raise EvidenceError(f"صيغة الملف غير مسموحة هنا. الصيغ المقبولة: {allowed}.")
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype not in GENERIC_TYPES and ctype not in TYPES[ext]:
        raise EvidenceError("نوع المحتوى المُرسَل لا يطابق امتداد الملف.")
    if not data:
        raise EvidenceError("الملف فارغ.")
    limit = MAX_BYTES["deck" if role == "deck" else kind_of(ext)]
    if len(data) > limit:
        raise EvidenceError(f"حجم الملف أكبر من {limit // (1024 * 1024)} ميجابايت.")
    if not safety.signature_ok(f"x.{ext}", data):
        raise EvidenceError(safety.signature_message(clean_name(filename)))
    if ext in IMAGE_EXT or ext == "webp":
        return _image(data, ext)
    if role == "deck":
        return _first_page(data), "pdf"
    if ext == "pdf":
        _pdf(data)
    elif ext == "xlsx":
        import zipfile
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:  # a real workbook: a readable archive with its parts
                if "xl/workbook.xml" not in zf.namelist():
                    raise EvidenceError("ملف Excel تالف أو غير مقروء.")
            safety.check_xlsx(data)
        except safety.UnsafeFile as exc:
            raise EvidenceError(str(exc))
        except (zipfile.BadZipFile, OSError, ValueError):
            raise EvidenceError("ملف Excel تالف أو غير مقروء.")
    return data, ext


def store(owner: Owner, role: str, filename: str, content_type: str, data: bytes) -> dict:
    content, ext = validate(role, filename, content_type, data)
    count, used = usage(owner)
    if used + len(content) > (MAX_GUEST_BYTES if owner.kind == "g" else MAX_OWNER_BYTES):
        hint = "" if owner.kind != "g" else " أو سجّل الدخول لتحصل على مساحة أكبر"
        raise EvidenceError(f"امتلأت المساحة المخصصة لملفات ملف الإنجاز؛ احذف بعض الملفات{hint} ثم أعد المحاولة.")
    if owner.kind == "g" and count >= MAX_GUEST_FILES:
        raise EvidenceError("وصلت إلى الحد الأقصى للملفات في هذه الجلسة.")
    fid = uuid.uuid4().hex  # random stored name; the original name is only displayed
    name = clean_name(filename)
    if _ext(name) != ext:  # a re-encoded image keeps a name that matches what it is now
        name = (name.rsplit(".", 1)[0] if "." in name else name) + "." + ext
    meta = {"id": fid, "role": role, "name": name, "ext": ext, "size": len(content),
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if owner.kind == "u":
        base = _user_dir(owner)
        target = base / f"{fid}.{ext}"
        if not safety.contained(PORTFOLIO_DIR, target):
            raise EvidenceError("تعذّر حفظ الملف.")
        db.add_portfolio_file(owner.uid, fid, role, name, ext, len(content))  # raises AccountError when full
        try:
            tempfiles.write_atomic(target, content)
        except Exception:
            db.delete_portfolio_file(owner.uid, fid)
            raise
    else:
        GUEST_DIR.mkdir(parents=True, exist_ok=True)
        tempfiles.sweep(GUEST_CACHE)
        target = GUEST_DIR / f"{owner.key}_{fid}.{ext}"
        if not safety.contained(GUEST_DIR, target):
            raise EvidenceError("تعذّر حفظ الملف.")
        tempfiles.write_atomic(target, content)
        tempfiles.write_atomic(GUEST_DIR / f"{owner.key}_{fid}.json", json.dumps(meta, ensure_ascii=False))
    return meta


def adopt(guest: Owner, user: Owner) -> int:
    """A visitor who signs in keeps the files uploaded before: they move to the account under the same ids (so
    the steps that point at them still work). Stops quietly when the account's limit is reached; what is left
    stays the visitor's until it expires. Returns how many moved."""
    if guest.kind != "g" or user.kind != "u" or not GUEST_DIR.is_dir():
        return 0
    moved = 0
    for side in sorted(GUEST_DIR.glob(f"{guest.key}_*.json")):
        fid = side.name[len(guest.key) + 1:-5]
        meta = info(guest, fid)
        src = path_for(guest, fid, meta["ext"]) if meta else None
        if not meta or not src or meta.get("role") not in ROLES:
            continue
        target = _user_dir(user) / f"{fid}.{meta['ext']}"
        if not safety.contained(PORTFOLIO_DIR, target) or db.get_portfolio_file(user.uid, fid):
            continue
        try:
            data = src.read_bytes()
            db.add_portfolio_file(user.uid, fid, meta["role"], meta["name"], meta["ext"], len(data))
        except (OSError, db.AccountError):
            break
        try:
            tempfiles.write_atomic(target, data)
        except Exception:
            db.delete_portfolio_file(user.uid, fid)
            raise
        src.unlink(missing_ok=True)
        side.unlink(missing_ok=True)
        moved += 1
    return moved


def store_bytes(owner: Owner, role: str, filename: str, data: bytes) -> dict:
    """Files the platform itself adds (the demo): the same checks as an upload."""
    return store(owner, role, filename, "", data)


def delete(owner: Owner, fid: str) -> bool:
    meta = info(owner, fid)
    if not meta:
        return False
    path = path_for(owner, fid, meta["ext"])
    if owner.kind == "u":
        db.delete_portfolio_file(owner.uid, fid)
    else:
        (GUEST_DIR / f"{owner.key}_{fid}.json").unlink(missing_ok=True)
    if path:
        path.unlink(missing_ok=True)
    return True


def remove_user_dir(uid: int) -> None:
    """An account removed: its portfolio files go with it."""
    import shutil
    base = safety.contained(PORTFOLIO_DIR, PORTFOLIO_DIR / f"u{int(uid)}")
    if base and base.is_dir() and not (PORTFOLIO_DIR / f"u{int(uid)}").is_symlink():
        shutil.rmtree(base, ignore_errors=True)
