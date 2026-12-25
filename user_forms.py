"""«نماذجي»: the forms and templates a signed-in user keeps in the profile (the school's PowerPoint template, the
exam paper form), to pick from inside a tool instead of uploading them again each time.

Each form is stored as a safe copy (no links to outside files) under STORAGE_DIR/forms/u<id>/<hex>.<ext>; the
tool that uses it checks it again, exactly as if it had just been uploaded."""
import logging
import re
import secrets
import shutil
from pathlib import Path

import db
import safety
import tempfiles
import uploads
from analyzer import AnalysisError

FORMS_DIR = uploads.STORAGE_DIR / "forms"
MAX_FORMS = 20
MAX_TOTAL_BYTES = 200 * 1024 * 1024
MAX_NAME = 80
# kind -> what it is, the files it takes, its size limit, the tools that use it
KINDS = {
    "slides": {"label": "قالب عرض PowerPoint", "ext": (".pptx", ".potx", ".ppsx"), "store": ".pptx", "max_mb": 40,
               "tools": ("slides_template",), "hint": "قالب PowerPoint المعتمد في مدرستك (pptx أو potx)"},
    "exam": {"label": "نموذج ورقة اختبار", "ext": (".docx",), "store": ".docx", "max_mb": 20,
             "tools": ("exam_builder",), "hint": "ورقة الاختبار بترويسة مدرستك (Word بصيغة docx)"},
}
TOOL_KIND = {tool: kind for kind, k in KINDS.items() for tool in k["tools"]}
_STORED_RE = re.compile(r"^u(\d+)/[0-9a-f]{20}\.(pptx|docx)$")
log = logging.getLogger("platform.forms")


def clean_name(value, fallback: str = "") -> str:
    text = re.sub(r"[\x00-\x1f\x7f<>]", "", str(value or "")).strip()
    text = re.sub(r"\s+", " ", text)[:MAX_NAME].strip()
    return text or fallback


def name_from_file(filename: str) -> str:
    return clean_name(Path(str(filename or "")).stem.replace("_", " "), "نموذج")


def _path(stored: str | None, uid: int | None = None):
    if not stored or not isinstance(stored, str):
        return None
    m = _STORED_RE.match(stored)
    if not m or (uid is not None and int(m.group(1)) != int(uid)):
        return None
    return safety.contained(FORMS_DIR, FORMS_DIR / stored)


def file_path(stored: str | None, uid: int):
    path = _path(stored, uid)
    return path if path and path.is_file() else None


def _check(prepared: Path, kind: str) -> None:
    """The copy opens as what it claims to be."""
    try:
        if kind == "slides":
            from pptx import Presentation
            Presentation(str(prepared))
        else:
            import docx
            docx.Document(str(prepared))
    except Exception:
        raise AnalysisError("تعذّر فتح الملف؛ تأكد أنه غير تالف واحفظه من جديد ثم ارفعه.")


def save(user: dict, kind: str, filename: str, data: bytes, name: str = "", default: bool = False) -> dict:
    """Keep a new form; returns its record. Raises AnalysisError with a message for the user."""
    spec = KINDS.get(kind)
    if not spec:
        raise AnalysisError("اختر نوع النموذج.")
    low = Path(str(filename or "")).name.lower()
    if low.endswith((".ppt", ".pot", ".doc")):
        raise AnalysisError("الملف بصيغة Office القديمة؛ افتحه واحفظه بصيغة " + ("pptx" if kind == "slides" else "docx") + " ثم ارفعه.")
    if not low.endswith(spec["ext"]):
        raise AnalysisError(f"{spec['label']} يكون ملفًا بصيغة " + " أو ".join(e[1:] for e in spec["ext"]) + ".")
    if not data:
        raise AnalysisError("الملف فارغ.")
    if len(data) > spec["max_mb"] * 1048576:
        raise AnalysisError(f"حجم الملف يتجاوز {spec['max_mb']} ميجابايت.")
    if not safety.signature_ok(low, data):
        raise AnalysisError(safety.signature_message(low))
    uid = int(user["id"])
    count, used = db.forms_usage(uid)
    if count >= MAX_FORMS:
        raise AnalysisError(f"وصلت إلى الحد ({MAX_FORMS} نموذجًا)؛ احذف نموذجًا لا تحتاجه ثم أعد المحاولة.")
    folder = FORMS_DIR / f"u{uid}"
    folder.mkdir(parents=True, exist_ok=True)
    stored = f"u{uid}/{secrets.token_hex(10)}{spec['store']}"
    dest = _path(stored, uid)
    work = folder / f".in-{secrets.token_hex(8)}.part"
    try:
        tempfiles.write_atomic(work, data)
        if kind == "slides":
            import slides_template
            slides_template._copy_template(work, dest)
        else:
            import doc_convert
            doc_convert._safe_docx(work, dest)
        _check(dest, kind)
        size = dest.stat().st_size
        if used + size > MAX_TOTAL_BYTES:
            raise AnalysisError("مساحة النماذج ممتلئة؛ احذف نموذجًا لا تحتاجه ثم أعد المحاولة.")
        rec = db.add_form(uid, kind, clean_name(name, name_from_file(filename)), Path(str(filename)).name[:200],
                          stored, size, default)
    except BaseException:
        if dest:
            dest.unlink(missing_ok=True)
        raise
    finally:
        work.unlink(missing_ok=True)
    log.info("form saved kind=%s size=%s", kind, size)
    return rec


def remove(stored: str | None, uid: int) -> None:
    path = _path(stored, uid)
    if path:
        path.unlink(missing_ok=True)


def remove_user_dir(uid: int) -> None:
    path = safety.contained(FORMS_DIR, FORMS_DIR / f"u{int(uid)}")
    if path and not (FORMS_DIR / f"u{int(uid)}").is_symlink():
        shutil.rmtree(path, ignore_errors=True)


def public(rec: dict) -> dict:
    """A form as the page sees it (never the stored path)."""
    spec = KINDS.get(rec["kind"], {})
    return {"id": rec["id"], "kind": rec["kind"], "kind_label": spec.get("label", ""), "name": rec["name"],
            "file_name": rec["file_name"], "size": rec["size"], "default": bool(rec["is_default"]),
            "created_at": rec["created_at"], "tools": list(spec.get("tools", ()))}


def read(user: dict, form_id: int, tool_id: str) -> tuple[str, bytes]:
    """The form's file for a tool, as (upload name, bytes); refuses a form of another kind."""
    rec = db.get_form(int(user["id"]), int(form_id))
    if not rec:
        raise LookupError("form not found")
    if TOOL_KIND.get(tool_id) != rec["kind"]:
        raise AnalysisError("هذا النموذج لا يناسب هذه الأداة.")
    path = file_path(rec["stored_name"], user["id"])
    if not path:
        raise AnalysisError("ملف النموذج غير موجود؛ احذفه من «نماذجي» وارفعه من جديد.")
    stem = re.sub(r"[\\/:*?\"<>|]", "", rec["name"]).strip() or "نموذج"
    return f"{stem}{KINDS[rec['kind']]['store']}", path.read_bytes()
