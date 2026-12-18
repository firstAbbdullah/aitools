"""Pipelines: a signed-in user's saved chain of steps (read a PDF, tidy its text, make a branded PDF...).

A pipeline is a small JSON definition: the kind of file it starts from ("pdf" or "table") and up to MAX_STEPS
steps from STEPS. Each step takes what the previous one produced (a PDF, text or a table) and hands on what it
makes; steps marked "save" also write a file to the owner's "ملفاتي". The platform's own tools (TOOL_STEPS) are
steps too: each runs the tool on the file that reaches it, saves the tool's file, and hands that same file on, so
several tools can work one after another on one PDF or one table. The definition is checked here when it is
saved and again when it runs, so a step can never receive something it does not read.

A run is a job in a tempfiles cache that belongs to one user: the page calls `advance` again and again, and each
call does one small piece of work (one step, or a few pages of a long step), so the page can show every step's
state as it goes and nothing waits on one long request. Everything a run writes lives under its random token
and is swept with the rest of the working files; a run of another user reads as expired."""
from __future__ import annotations

import io
import json
import re
import secrets
import threading
import time
from pathlib import Path

import branding
import safety
import storage
import tempfiles
from analyzer import AnalysisError

RUN_DIR = storage.DATA_DIR / "cache" / "pipelines"
RUN_TTL = 2 * 3600
MAX_STEPS = 8
MAX_NAME = 80
MAX_TEXT_PAGES = 40           # pages read into text in one run
TEXT_CHUNK = 4                # pages read per call (each call stays short)
OCR_CHUNK = 1                 # pages made searchable per call
MAX_TEXT = 600_000            # characters of text carried between steps
TOKEN = re.compile(r"[0-9a-f]{32}")
EXPIRED = "انتهت صلاحية هذا التشغيل؛ شغّل المسار من جديد."
DOC_TOOL = "pipeline"         # tool id of the documents a pipeline makes (re-made later with a new identity)
DOC_TOOL_NAME = "مسارات العمل"

KIND_LABEL = {"pdf": "ملف PDF", "text": "نص", "table": "جدول"}

# type: what it reads -> what it hands on. "save": the format of the file it adds to "ملفاتي".
STEPS = {
    "pdf_pages": {"label": "اختيار صفحات", "in": "pdf", "out": "pdf",
                  "help": "يبقي الصفحات المحددة فقط، مثل 1-3، 5"},
    "pdf_text": {"label": "استخراج النص", "in": "pdf", "out": "text",
                 "help": f"يقرأ نص الصفحات (والصفحات المصوّرة بالتعرف الضوئي)، حتى {MAX_TEXT_PAGES} صفحة"},
    "pdf_searchable": {"label": "تحويل إلى PDF قابل للبحث", "in": "pdf", "out": "pdf", "save": "pdf",
                       "help": f"يضيف طبقة نص قابلة للبحث والنسخ، حتى {MAX_TEXT_PAGES} صفحة، ويحفظه في «ملفاتي»"},
    "pdf_save": {"label": "حفظ نسخة PDF", "in": "pdf", "out": "pdf", "save": "pdf",
                 "help": "يحفظ ملف PDF كما وصل إلى هذه الخطوة في «ملفاتي»"},
    "text_tidy": {"label": "تنسيق النص", "in": "text", "out": "text",
                  "help": "يرتب الأسطر والمسافات ويزيل ما لا يلزم"},
    "text_pdf": {"label": "مستند PDF بهويتك", "in": "text", "out": "text", "save": "pdf",
                 "help": "ينشئ مستندًا جديدًا بترويسة اسمك وجهتك وشعارك المحفوظ ويحفظه في «ملفاتي»"},
    "table_clean": {"label": "تنظيف الجدول", "in": "table", "out": "table",
                    "help": "يزيل الصفوف الفارغة والمكررة ويوحّد المسافات والأرقام"},
    "table_export": {"label": "تصدير الجدول", "in": "table", "out": "table", "save": "table",
                     "help": "يحفظ الجدول في «ملفاتي» بصيغة Excel (بترويسة هويتك) أو CSV"},
}

# the platform's tools as steps: they read a PDF or a table, save the tool's own file in the chosen format and hand
# on what they received. "tool": the registry id; "formats": format -> file extension it saves.
TOOL_STEPS = {
    "tool_schedule": {"tool": "trainer_schedule", "label": "تنظيم وتقسيم جداول المدربين", "in": ("table", "pdf"),
                      "formats": {"pdf": "pdf", "xlsx": "xlsx"},
                      "help": "يقسّم الجدول العام إلى جدول مستقل ومنسّق لكل مدرب ويحفظه في «ملفاتي»"},
    "tool_lesson": {"tool": "lesson_builder", "label": "مُعدّ الدروس والعروض", "in": ("pdf",),
                    "formats": {"pdf": "pdf", "pptx": "pptx", "kahoot": "xlsx", "quizizz": "xlsx"},
                    "help": "يعدّ من الدرس بنك أسئلة بإجاباته أو عرضًا تقديميًا أو مسابقة، ويحفظه في «ملفاتي»"},
    "tool_curriculum": {"tool": "curriculum_planner", "label": "مُوزِّع المنهج والخطط الفصلية", "in": ("pdf",),
                        "formats": {"pdf": "pdf", "xlsx": "xlsx"},
                        "help": "يوزّع دروس فهرس الكتاب على أسابيع الفصل تبدأ من الأحد القادم، ويحفظ الخطة في «ملفاتي»"},
    "tool_activities": {"tool": "class_activities", "label": "مُعدّ أنشطة الصف والمجموعات", "in": ("pdf",),
                        "formats": {"pdf": "pdf", "xlsx": "xlsx"},
                        "help": "يعدّ من الدرس بطاقات مراجعة وتحديًا للمجموعات ونشاط صح أم خطأ، ويحفظها في «ملفاتي»"},
}
for _k, _v in TOOL_STEPS.items():
    STEPS[_k] = {"label": _v["label"], "in": _v["in"], "out": "same", "save": "fmt", "tool": _v["tool"], "help": _v["help"]}
TOOL_FILE_LABEL = {"tool_schedule": "جداول المدربين", "tool_curriculum": "خطة توزيع المنهج", "tool_activities": "أنشطة الصف",
                   "tool_lesson": {"pdf": "بنك الأسئلة", "pptx": "العرض التقديمي", "kahoot": "مسابقة Kahoot",
                                   "quizizz": "مسابقة Quizizz"}}


def reads(spec: dict, kind: str) -> bool:
    return kind in spec["in"] if isinstance(spec["in"], tuple) else spec["in"] == kind


def hands_on(spec: dict, kind: str) -> str:
    return kind if spec["out"] == "same" else spec["out"]


# options of each step: name -> (kind, default, allowed values or max length)
OPTIONS = {
    "pdf_pages": {"pages": ("text", "1-3", 60)},
    "pdf_text": {"ocr": ("bool", True, None)},
    "pdf_searchable": {"lang": ("choice", "ara+eng", ("ara+eng", "ara", "eng")), "title": ("text", "", 120)},
    "pdf_save": {"title": ("text", "", 120)},
    "text_tidy": {"markers": ("bool", True, None), "join": ("bool", True, None), "blank": ("bool", True, None),
                  "tashkeel": ("bool", False, None), "digits": ("choice", "keep", ("keep", "latin", "arabic"))},
    "text_pdf": {"title": ("text", "", 120), "size": ("choice", "normal", ("small", "normal", "large")),
                 "pages": ("bool", False, None), "logo": ("bool", True, None)},
    "table_clean": {"trim": ("bool", True, None), "empty": ("bool", True, None), "dedupe": ("bool", True, None),
                    "digits": ("choice", "keep", ("keep", "latin", "arabic"))},
    "table_export": {"fmt": ("choice", "xlsx", ("xlsx", "csv")), "title": ("text", "", 120), "header": ("bool", True, None)},
    "tool_schedule": {"fmt": ("choice", "pdf", ("pdf", "xlsx"))},
    "tool_lesson": {"fmt": ("choice", "pptx", ("pptx", "pdf", "kahoot", "quizizz")),
                    "level": ("choice", "intermediate", ("beginner", "intermediate", "advanced"))},
    "tool_curriculum": {"fmt": ("choice", "pdf", ("pdf", "xlsx")),
                        "weeks": ("choice", "10", ("6", "8", "10", "12", "14", "16", "18"))},
    "tool_activities": {"fmt": ("choice", "pdf", ("pdf", "xlsx")), "mode": ("choice", "groups", ("groups", "pairs", "whole"))},
}

TEMPLATES = [  # ready-made pipelines offered when the user has none yet
    {"name": "من PDF إلى مستند منسّق بهويتي", "source": "pdf",
     "steps": [{"type": "pdf_text"}, {"type": "text_tidy"}, {"type": "text_pdf"}]},
    {"name": "صفحات مختارة قابلة للبحث", "source": "pdf",
     "steps": [{"type": "pdf_pages", "options": {"pages": "1-5"}}, {"type": "pdf_searchable"}]},
    {"name": "تنظيف جدول وحفظه بهويتي", "source": "table",
     "steps": [{"type": "table_clean"}, {"type": "table_export"}]},
    {"name": "درس كامل: عرض وبنك أسئلة وأنشطة", "source": "pdf",
     "steps": [{"type": "tool_lesson", "options": {"fmt": "pptx"}}, {"type": "tool_lesson", "options": {"fmt": "pdf"}},
               {"type": "tool_activities"}]},
    {"name": "جداول المدربين من الجدول العام", "source": "table",
     "steps": [{"type": "table_clean"}, {"type": "tool_schedule"}]},
]


class PipelineError(ValueError):
    pass


# ---------------------------------------------------------------- definitions

def _option(kind: str, default, spec, value):
    if kind == "bool":
        return default if value is None else value not in (False, 0, "0", "false", "off", "")
    if kind == "choice":
        return value if value in spec else default
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value if value is not None else default))
    return re.sub(r"\s+", " ", text).strip()[:spec]


def clean_step(raw) -> dict:
    if not isinstance(raw, dict) or raw.get("type") not in STEPS:
        raise PipelineError("خطوة غير معروفة في المسار.")
    t = raw["type"]
    _tool_of(t)  # a platform tool switched off by the administration cannot be added or run
    given = raw.get("options") if isinstance(raw.get("options"), dict) else {}
    opts = {k: _option(kind, default, spec, given.get(k)) for k, (kind, default, spec) in OPTIONS[t].items()}
    if t == "pdf_pages":
        page_set(opts["pages"] or "1", 10_000)  # refuses a range it cannot read
    return {"type": t, "options": opts}


def validate(raw) -> dict:
    """A definition the engine can run: known steps, each one reading what the step before hands on, and at
    least one step that saves a file. Raises PipelineError with a message for the user."""
    if not isinstance(raw, dict):
        raise PipelineError("طلب غير صالح")
    name = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]+", " ", str(raw.get("name") or ""))).strip()[:MAX_NAME]
    if not name:
        raise PipelineError("اكتب اسمًا للمسار.")
    source = raw.get("source")
    if source not in ("pdf", "table"):
        raise PipelineError("اختر نوع الملف الذي يبدأ منه المسار.")
    steps = raw.get("steps")
    if not isinstance(steps, list) or not steps:
        raise PipelineError("أضف خطوة واحدة على الأقل.")
    if len(steps) > MAX_STEPS:
        raise PipelineError(f"الحد الأقصى {MAX_STEPS} خطوات في المسار الواحد.")
    out, kind = [], source
    for i, s in enumerate(steps, 1):
        step = clean_step(s)
        spec = STEPS[step["type"]]
        if not reads(spec, kind):
            need = " أو ".join(KIND_LABEL[k] for k in (spec["in"] if isinstance(spec["in"], tuple) else (spec["in"],)))
            raise PipelineError(f"الخطوة {i} «{spec['label']}» تحتاج {need}، "
                                f"لكن ما يصل إليها {KIND_LABEL[kind]}. غيّر ترتيب الخطوات.")
        kind = hands_on(spec, kind)
        out.append(step)
    if not any("save" in STEPS[s["type"]] for s in out):
        raise PipelineError("أضف أداة من أدوات المنصة أو خطوة تحفظ ملفًا (مثل «مستند PDF بهويتك» أو «تصدير الجدول») ليكون للمسار ناتج.")
    return {"name": name, "source": source, "steps": out}


def catalogue() -> dict:
    """What the page needs to build a pipeline (labels, what each step reads and hands on, options)."""
    import pdf_text
    import tools
    on = {t.id for t in tools.enabled_tools()}
    steps = {k: {**v, "in": list(v["in"]) if isinstance(v["in"], tuple) else [v["in"]],
                 "options": {n: {"kind": o[0], "default": o[1], "choices": list(o[2]) if o[0] == "choice" else None}
                             for n, o in OPTIONS[k].items()}}
             for k, v in STEPS.items() if "tool" not in v or v["tool"] in on}
    return {"steps": steps, "kinds": KIND_LABEL, "max_steps": MAX_STEPS, "templates": TEMPLATES,
            "ocr": pdf_text.ocr_available()}


def _tool_of(step_type: str):
    """The platform tool a tool step runs (None for the other steps); refused while the tool is switched off."""
    spec = STEPS.get(step_type) or {}
    if "tool" not in spec:
        return None
    import tools
    tool = tools.get_enabled(spec["tool"])
    if not tool:
        raise PipelineError(f"أداة «{spec['label']}» متوقفة حاليًا في المنصة؛ احذف هذه الخطوة من المسار أو انتظر إعادتها.")
    return tool


# ---------------------------------------------------------------- small pieces of work

def page_set(spec: str, total: int) -> list[int]:
    """"1-3, 5, 8-" -> page numbers (1-based) that exist, in order, without repeats."""
    pages = []
    for part in re.split(r"[,،]", spec or ""):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d{1,5})\s*(?:[-–—]\s*(\d{0,5}))?", part)
        if not m:
            raise PipelineError(f"نطاق الصفحات «{part}» غير مفهوم؛ اكتب مثل 1-3، 5")
        a = int(m.group(1))
        b = a if m.group(2) is None else (int(m.group(2)) if m.group(2) else total)
        if a < 1 or b < a:
            raise PipelineError(f"نطاق الصفحات «{part}» غير صحيح.")
        pages.extend(range(a, min(b, total) + 1))
    return list(dict.fromkeys(pages))


_TASHKEEL = re.compile(r"[ً-ٰٟ]")
_MARKER = re.compile(r"^\[صفحة (\d+)\]$")


def tidy(text: str, o: dict) -> str:
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in (text or "").replace("\r", "").split("\n")]
    lines = [ln.replace("ـ", "") for ln in lines]  # tatweel
    if o.get("tashkeel"):
        lines = [_TASHKEEL.sub("", ln) for ln in lines]
    if o.get("digits") == "latin":
        lines = [ln.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")) for ln in lines]
    elif o.get("digits") == "arabic":
        lines = [ln.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")) for ln in lines]
    if not o.get("markers"):
        lines = [ln for ln in lines if not _MARKER.match(ln)]
    if o.get("join"):  # a line broken in the middle of a sentence joins the next one
        out = []
        for ln in lines:
            if (out and ln and out[-1] and not _MARKER.match(ln) and not _MARKER.match(out[-1])
                    and not re.search(r"[.!؟?:؛…»\")]$", out[-1]) and not re.match(r"^([-•*–]|\d+[.)-])\s", ln)):
                out[-1] = f"{out[-1]} {ln}"
            else:
                out.append(ln)
        lines = out
    text = "\n".join(lines)
    if o.get("blank"):
        text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def render_doc(spec: dict, profile: dict, logo: bytes | None) -> tuple[bytes, dict]:
    """A new A4 document from text, with the owner's identity (name, organisation, logo and its colours).
    `spec` is all that is needed to make it again later (kept as the saved file's recipe)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import Spacer
    text = str(spec.get("text") or "")
    title = branding.clip(spec.get("title") or "مستند", 150)
    use_logo = logo if spec.get("logo", True) else None
    ident = branding.Identity(title=title, organization=branding.clip((profile or {}).get("organization"), 150),
                              author=branding.clip((profile or {}).get("full_name"), 120), logo=use_logo)
    ident.palette = branding.logo_palette(use_logo)
    size = {"small": 10, "normal": 11.5, "large": 13.5}.get(spec.get("size"), 11.5)
    buf = io.BytesIO()
    margin = 18 * mm
    doc = branding.pdf_document(buf, A4, ident, margin)
    width = A4[0] - 2 * margin
    story = branding.pdf_letterhead(ident, width)
    paras = words = 0
    for block in re.split(r"\n\s*\n", text):
        block = block.strip()
        if not block:
            continue
        m = _MARKER.match(block.split("\n", 1)[0])
        if m:
            rest = block.split("\n", 1)[1].strip() if "\n" in block else ""
            if spec.get("pages"):
                story += [Spacer(1, 2 * mm), branding.pdf_paragraph(f"صفحة {m.group(1)}", "Amiri-Bold", size,
                                                                    2, ident.palette.primary, width)]
            block = rest
            if not block:
                continue
        for chunk in _chunks(block, 1800):  # long blocks in pieces: each piece can move to the next page
            story.append(branding.pdf_paragraph(chunk, "Amiri", size, 2, branding.INK, width))
        story.append(Spacer(1, size * 0.6))
        paras += 1
        words += len(block.split())
    if not paras:
        raise PipelineError("لا يوجد نص لإنشاء المستند؛ تأكد أن الملف يحتوي على نص مقروء.")
    branding.pdf_build(doc, story, ident)
    data = buf.getvalue()
    facts = {"facts": [("الفقرات", str(paras)), ("الكلمات", f"{words:,}".replace(",", "٬"))], "warnings": []}
    return data, facts


def _chunks(block: str, limit: int) -> list[str]:
    lines, out, cur = block.split("\n"), [], ""
    for ln in lines:
        if cur and len(cur) + len(ln) > limit:
            out.append(cur)
            cur = ln
        else:
            cur = f"{cur}\n{ln}" if cur else ln
    if cur:
        out.append(cur)
    return out


# ---------------------------------------------------------------- runs

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _cache() -> tempfiles.Cache:
    return tempfiles.register("pipelines", RUN_DIR, RUN_TTL, 800 * 1024 * 1024, ("json",))


def _path(token: str, suffix: str) -> Path:
    if not TOKEN.fullmatch(token or "") or not re.fullmatch(r"[a-z0-9]{1,12}", suffix):
        raise PipelineError(EXPIRED)
    path = safety.contained(RUN_DIR, RUN_DIR / f"{token}.{suffix}")
    if not path:
        raise PipelineError(EXPIRED)
    return path


def _load(token: str, uid: int) -> dict:
    try:
        meta = json.loads(_path(token, "json").read_text("utf-8"))
    except (OSError, ValueError):
        raise PipelineError(EXPIRED)
    if meta.get("owner") != int(uid):
        raise PipelineError(EXPIRED)  # someone else's run reads exactly like an expired one
    return meta


def _store(token: str, meta: dict) -> None:
    tempfiles.write_atomic(_path(token, "json"), json.dumps(meta, ensure_ascii=False))


def _lock(token: str) -> threading.Lock:
    with _locks_guard:
        if len(_locks) > 500:
            _locks.clear()
        return _locks.setdefault(token, threading.Lock())


def start(uid: int, pipeline: dict, filename: str, data: bytes) -> dict:
    """Begin a run of a saved pipeline on one file. The definition is checked again and copied into the run,
    so editing the pipeline meanwhile does not change a run that has started."""
    definition = validate({**pipeline.get("definition", {}), "name": pipeline.get("name")})
    name = Path(filename or "file").name[:200]
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if definition["source"] == "pdf":
        if ext != "pdf" or not data.lstrip()[:5].startswith(b"%PDF"):
            raise PipelineError("هذا المسار يبدأ من ملف PDF؛ اختر ملف PDF.")
        _check_pdf(data)
    elif ext not in ("xlsx", "xls", "csv"):
        raise PipelineError("هذا المسار يبدأ من جدول؛ اختر ملف Excel أو CSV.")
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    tempfiles.sweep(_cache())
    token = secrets.token_hex(16)
    src_suffix = "src" + ext
    tempfiles.write_atomic(_path(token, src_suffix), data)
    meta = {"owner": int(uid), "pipeline_id": pipeline.get("id"), "name": definition["name"], "source": name,
            "created": time.time(), "steps": definition["steps"], "at": 0, "work": {}, "done": False,
            "current": {"kind": definition["source"], "file": src_suffix},
            "state": [{"status": "wait", "message": "", "facts": [], "progress": None, "file": None}
                      for _ in definition["steps"]]}
    _store(token, meta)
    return public(token, meta)


def _check_pdf(data: bytes) -> int:
    import pymupdf
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        raise PipelineError("تعذر فتح ملف PDF؛ تأكد من أنه ملف سليم.")
    try:
        if doc.needs_pass and not doc.authenticate(""):
            raise PipelineError("ملف PDF محمي بكلمة مرور؛ افتح حمايته ثم أعد المحاولة.")
        if doc.page_count == 0:
            raise PipelineError("ملف PDF لا يحتوي على صفحات.")
        return doc.page_count
    finally:
        doc.close()
        tempfiles.release_mupdf()


def public(token: str, meta: dict) -> dict:
    steps = [{"type": s["type"], "label": STEPS[s["type"]]["label"], **st} for s, st in zip(meta["steps"], meta["state"])]
    return {"token": token, "name": meta["name"], "source": meta["source"], "at": meta["at"], "done": meta["done"],
            "steps": steps, "failed": any(s["status"] == "bad" for s in meta["state"])}


def status(token: str, uid: int) -> dict:
    return public(token, _load(token, uid))


def cancel(token: str, uid: int) -> None:
    _load(token, uid)
    _drop_table(_load(token, uid))
    tempfiles.remove_job(_cache(), token)


def _drop_table(meta: dict) -> None:
    tok = (meta.get("current") or {}).get("table", {}).get("token") if isinstance(meta.get("current"), dict) else None
    if tok:
        try:
            import data_cleaner
            tempfiles.remove_job(data_cleaner._cache(), tok)
        except Exception:
            pass


def advance(token: str, uid: int, ctx) -> dict:
    """Do the next piece of the run. `ctx` gives what only the app knows: ctx.profile (name, organisation),
    ctx.logo() (the saved logo bytes or None) and ctx.save(fmt, filename, content, payload, recipe, facts) ->
    saved file record (or None). One call at a time per run; a second call meanwhile just reads the state."""
    lock = _lock(token)
    if not lock.acquire(blocking=False):
        return {**status(token, uid), "busy": True}
    try:
        meta = _load(token, uid)
        if meta["done"]:
            return public(token, meta)
        i = meta["at"]
        step, st = meta["steps"][i], meta["state"][i]
        st["status"] = "run"
        try:
            finished = _run(token, meta, step, st, ctx)
        except (PipelineError, AnalysisError, ValueError) as exc:
            st.update(status="bad", message=str(exc)[:400])
            finished = None
        except Exception as exc:  # never a raw error on the page; the step says it failed and the run stops
            storage.log_error(f"pipeline step {step['type']}", exc)
            st.update(status="bad", message="تعذر إكمال هذه الخطوة بسبب خطأ غير متوقع.")
            finished = None
        if finished is None:  # failed: the rest is skipped and the run ends
            for later in meta["state"][i + 1:]:
                later["status"] = "skip"
            meta["done"] = True
        elif finished:
            st["status"] = "ok"
            meta["work"] = {}
            meta["at"] = i + 1
            meta["done"] = meta["at"] >= len(meta["steps"])
        if meta["done"]:
            _drop_table(meta)
        _store(token, meta)
        return public(token, meta)
    finally:
        lock.release()


def _read(token: str, meta: dict) -> bytes:
    try:
        return _path(token, meta["current"]["file"]).read_bytes()
    except (OSError, KeyError):
        raise PipelineError(EXPIRED)


def _hand_on(token: str, meta: dict, kind: str, content: bytes | str, suffix: str) -> None:
    tempfiles.write_atomic(_path(token, suffix), content)
    old = meta["current"].get("file")
    meta["current"] = {**{k: v for k, v in meta["current"].items() if k == "table"}, "kind": kind, "file": suffix}
    if old and old != suffix and not old.startswith("src"):
        _path(token, old).unlink(missing_ok=True)


def _stem(meta: dict) -> str:
    return meta["source"].rsplit(".", 1)[0]


def _run(token: str, meta: dict, step: dict, st: dict, ctx) -> bool:
    """One piece of one step. True: the step is complete; False: more pieces follow (call again)."""
    t, o, i = step["type"], step["options"], meta["at"]
    if t == "pdf_pages":
        import pymupdf
        doc = pymupdf.open(stream=_read(token, meta), filetype="pdf")
        try:
            if doc.needs_pass:
                doc.authenticate("")
            pages = page_set(o["pages"] or "1", doc.page_count)
            if not pages:
                raise PipelineError(f"لا توجد صفحات ضمن النطاق «{o['pages']}»؛ الملف فيه {branding.pages_text(doc.page_count)}.")
            doc.select([p - 1 for p in pages])
            data = doc.tobytes(garbage=3, deflate=True)
        finally:
            doc.close()
            tempfiles.release_mupdf()
        _hand_on(token, meta, "pdf", data, f"s{i}pdf")
        st["facts"] = [["الصفحات", branding.pages_text(len(pages))]]
        return True

    if t == "pdf_text":
        import pdf_text
        data = _read(token, meta)
        w = meta["work"]
        if "total" not in w:
            w.update(total=_check_pdf(data), next=1, parts=[], empty=0, notes=[])
        last = min(w["total"], MAX_TEXT_PAGES)
        a, b = w["next"], min(w["next"] + TEXT_CHUNK - 1, last)
        if o["ocr"]:  # pages' own text, and pictures of text read by OCR
            got = pdf_text.extract(data, a, b, max_pages=TEXT_CHUNK)
            short = [r["page"] for r in got["pages"] if r["status"] == "empty"]
            parts = [got["text"]] if got["text"] else []
            empty = 0
            for n in short:  # a page with only a little text keeps that text (rather than being dropped)
                own = _embedded_only(data, n, n)
                if own["text"]:
                    parts.append(own["text"])
                empty += own["empty"]
            res = {"text": _in_order("\n\n".join(parts)), "empty": empty}
        else:
            res = _embedded_only(data, a, b)
        w["parts"].append(res["text"])
        w["empty"] += res["empty"]
        w["next"] = b + 1
        st["progress"] = [b, last]
        if b < last:
            return False
        text = "\n\n".join(p for p in w["parts"] if p).strip()[:MAX_TEXT]
        if not text:
            raise PipelineError("لم يُعثر على نص مقروء في هذا الملف.")
        _hand_on(token, meta, "text", text, f"s{i}txt")
        st["facts"] = [["الصفحات المقروءة", branding.pages_text(last - w["empty"])], ["الكلمات", f"{len(text.split()):,}".replace(",", "٬")]]
        if w["total"] > MAX_TEXT_PAGES:
            st["facts"].append(["ملاحظة", f"قُرئت أول {MAX_TEXT_PAGES} صفحة من {w['total']}"])
        if w["empty"]:
            st["facts"].append(["بلا نص", branding.pages_text(w["empty"])])
        return True

    if t == "text_tidy":
        before = _read(token, meta).decode("utf-8")
        text = tidy(before, o)
        if not text:
            raise PipelineError("لم يبق نص بعد التنسيق.")
        _hand_on(token, meta, "text", text, f"s{i}txt")
        st["facts"] = [["الأسطر", f"{before.count(chr(10)) + 1} ← {text.count(chr(10)) + 1}"]]
        return True

    if t == "text_pdf":
        text = _read(token, meta).decode("utf-8")
        spec = {"kind": "doc", "text": text, "title": o["title"] or _stem(meta), "size": o["size"],
                "pages": o["pages"], "logo": o["logo"]}
        logo = ctx.logo() if o["logo"] else None
        data, facts = render_doc(spec, ctx.profile, logo)
        if o["logo"] and not logo:
            facts["warnings"].append("لا يوجد شعار محفوظ في ملفك الشخصي؛ أُنشئ المستند دون شعار.")
        _save(st, ctx, "pdf", f"{spec['title']}.pdf", data, {"title": spec["title"]}, spec, facts)
        return True

    if t in ("pdf_save", "pdf_searchable"):
        data = _read(token, meta)
        title = o["title"] or _stem(meta)
        facts = None
        if t == "pdf_searchable":
            done = _searchable(token, meta, st, o, title)
            if done is None:
                return False
            data, facts = done
            _hand_on(token, meta, "pdf", data, f"s{i}pdf")
        _save(st, ctx, "pdf", f"{title}.pdf", data, {"title": title}, None, facts)
        return True

    if t in TOOL_STEPS:
        _tool_step(token, meta, step, st, ctx)
        return True

    if t == "table_clean":
        tbl = _table(token, meta)
        opts = tbl.setdefault("options", {})
        opts.update(trim=o["trim"], collapse=o["trim"], drop_empty_rows=o["empty"], drop_empty_cols=o["empty"],
                    dedupe="row" if o["dedupe"] else "none", digits=o["digits"])
        import data_cleaner
        _, _, df, out, rep, _ = data_cleaner.run({"token": tbl["token"], "sheet": tbl["sheet"], "options": opts})
        st["facts"] = [["الصفوف", f"{len(df)} ← {len(out)}"], ["الأعمدة", f"{len(df.columns)} ← {len(out.columns)}"]]
        removed = rep["empty_rows"] + rep["duplicates"]
        if removed:
            st["facts"].append(["المحذوف", branding.rows_text(removed)])
        return True

    if t == "table_export":
        import data_cleaner
        tbl = _table(token, meta)
        title = o["title"] or _stem(meta)
        payload = {"token": tbl["token"], "sheet": tbl["sheet"], "options": tbl.get("options", {}), "title": title,
                   "header": {"show": o["header"], "title": title}, "profile": ctx.profile}
        logo = ctx.logo() if o["fmt"] == "xlsx" and o["header"] else None
        content, ext, facts = data_cleaner.export_with_summary(payload, o["fmt"], logo)
        _save(st, ctx, ext, f"{title}.{ext}", content, {"title": title}, None, facts)
        return True

    raise PipelineError("خطوة غير معروفة في المسار.")


def _input_file(token: str, meta: dict) -> tuple[str, bytes]:
    """The file a tool step reads: the PDF as it reached the step, or the table (cleaned if a step cleaned it)."""
    cur = meta["current"]
    if cur["kind"] == "pdf":
        return f"{_stem(meta)}.pdf", _read(token, meta)
    if cur["file"] == "srcxlsx" and not cur.get("table", {}).get("options"):
        return f"{_stem(meta)}.xlsx", _read(token, meta)  # the table as uploaded
    import data_cleaner  # cleaned by an earlier step, or CSV / old Excel: a plain Excel copy of the table
    tbl = _table(token, meta)
    content, _, _ = data_cleaner.export_with_summary({"token": tbl["token"], "sheet": tbl["sheet"],
                                                      "options": tbl.get("options", {}), "header": {"show": False}}, "xlsx", None)
    return f"{_stem(meta)}.xlsx", content


def _next_sunday() -> str:
    from datetime import date, timedelta
    today = date.today()
    return (today + timedelta(days=(6 - today.weekday()) % 7 or 7)).isoformat()


def _tool_step(token: str, meta: dict, step: dict, st: dict, ctx) -> None:
    """Runs a platform tool on the file that reached this step and saves the tool's file; the step hands on the
    same file it received, so the next tool works on it too."""
    t, o = step["type"], step["options"]
    tool = _tool_of(t)
    name, data = _input_file(token, meta)
    prof = ctx.profile
    fmt = o["fmt"]
    if t == "tool_schedule":
        payload = tool.process([(name, data)], {})
        payload["title"] = _stem(meta)
        facts = [["الحصص", str(len(payload.get("entries") or []))],
                 ["المدربون", str(len({e["trainer"] for e in payload.get("entries") or []}))]]
    elif t == "tool_lesson":
        pack = tool.process([(name, data)], {"level": o["level"]})
        payload = {"pack": {**pack, "meta": {}}, "title": _stem(meta), "organization": prof.get("organization", ""),
                   "author": prof.get("full_name", "")}
        facts = [["الأسئلة", str(len(pack.get("mcq") or []) + len(pack.get("true_false") or []) + len(pack.get("short_answer") or []))],
                 ["الشرائح", str(len(pack.get("slides") or []))]]
    elif t == "tool_curriculum":
        weeks = int(o["weeks"])
        plan = tool.process([(name, data)], {"weeks": weeks})
        payload = {"header": {"teacher": prof.get("full_name", ""), "organization": prof.get("organization", ""),
                              "title": _stem(meta), "start_date": _next_sunday(), "weeks": weeks},
                   "grid": plan["grid"]}
        facts = [["الدروس", str(len(plan.get("lessons") or []))], ["الأسابيع", str(weeks)]]
    else:
        pack = tool.process([(name, data)], {"mode": o["mode"], "teacher": prof.get("full_name", ""),
                                            "organization": prof.get("organization", ""), "title": _stem(meta)})
        payload = {"pack": pack}
        facts = [["الأنشطة", str(len(pack.get("activities") or []))], ["البطاقات", str(len(pack.get("cards") or []))]]
    res = tool.export(payload, fmt, ctx.logo())
    label = TOOL_FILE_LABEL[t][fmt] if isinstance(TOOL_FILE_LABEL[t], dict) else TOOL_FILE_LABEL[t]
    ext = res.filename.rsplit(".", 1)[-1]
    summary = {"facts": facts, "warnings": list((res.summary or {}).get("warnings") or [])}
    rec = ctx.save(ext, f"{_stem(meta)} - {label}.{ext}", res.content, {"title": _stem(meta)}, None, summary,
                   tool=(tool.id, tool.name))
    st["facts"] = facts
    if summary["warnings"]:
        st["message"] = " ".join(summary["warnings"])[:400]
    st["file"] = {"id": rec["id"], "name": rec["name"], "fmt": rec["fmt"], "size": rec["size"]} if rec else None


def _in_order(text: str) -> str:
    """Page blocks ("[صفحة n]" ...) sorted by page number."""
    blocks = [b for b in re.split(r"\n\n(?=\[صفحة \d+\]\n)", text) if b.strip()]
    key = lambda b: int(m.group(1)) if (m := re.match(r"\[صفحة (\d+)\]", b)) else 0
    return "\n\n".join(sorted(blocks, key=key))


def _embedded_only(data: bytes, a: int, b: int) -> dict:
    """The pages' own text, without reading pictures (the quick choice)."""
    import pymupdf
    doc = pymupdf.open(stream=data, filetype="pdf")
    parts, empty = [], 0
    try:
        for n in range(a, b + 1):
            text = doc[n - 1].get_text("text", sort=True).strip()
            if text:
                parts.append(f"[صفحة {n}]\n{text}")
            else:
                empty += 1
    finally:
        doc.close()
        tempfiles.release_mupdf()
    return {"text": "\n\n".join(parts), "empty": empty}


def _table(token: str, meta: dict) -> dict:
    """The table being worked on: the source read once by the data cleaner (its own cache, swept with it)."""
    cur = meta["current"]
    if "table" not in cur:
        import data_cleaner
        view = data_cleaner.build([(meta["source"], _read(token, meta))], {})
        cur["table"] = {"token": view["token"], "sheet": view.get("sheet", 0), "options": {}}
    return cur["table"]


def _searchable(token: str, meta: dict, st: dict, o: dict, title: str):
    """Searchable copy through the OCR tool, one page per call. None while pages remain; then (pdf, facts)."""
    import pdf_ocr
    import pdf_text
    w = meta["work"]
    if "ocr" not in w:
        if not pdf_text.ocr_available():
            raise PipelineError("خدمة التعرف الضوئي غير متاحة على الخادم حاليًا.")
        job = pdf_ocr.start([("source.pdf", _read(token, meta))], {"start": 1, "end": MAX_TEXT_PAGES})
        w.update(ocr=job["token"], pages=[p["n"] for p in job["pages"]], next=0, total=job["total"])
        st["progress"] = [0, len(w["pages"])]
        return None
    if w["next"] < len(w["pages"]):
        n = w["pages"][w["next"]]
        try:
            pdf_ocr.run_page({"token": w["ocr"], "page": n, "lang": o["lang"]})
        except (ValueError, AnalysisError):
            pass  # a page that cannot be read stays as it is in the output
        w["next"] += 1
        st["progress"] = [w["next"], len(w["pages"])]
        if w["next"] < len(w["pages"]):
            return None
    try:
        data, stats = pdf_ocr.build_pdf({"token": w["ocr"], "title": title})
        facts = pdf_ocr.summary(stats)
    finally:
        try:
            tempfiles.remove_job(pdf_ocr._cache(), w["ocr"])
        except Exception:
            pass
    if w["total"] > MAX_TEXT_PAGES:
        facts.setdefault("warnings", []).append(f"عولجت أول {MAX_TEXT_PAGES} صفحة من {w['total']}.")
    return data, facts


def _save(st: dict, ctx, fmt: str, filename: str, content: bytes, payload: dict, recipe: dict | None, facts) -> None:
    rec = ctx.save(fmt, filename, content, payload, recipe, facts)
    if facts and facts.get("facts"):
        st["facts"] = [list(map(str, f))[:2] for f in facts["facts"]][:6]
    if facts and facts.get("warnings"):
        st["message"] = " ".join(facts["warnings"])[:400]
    st["file"] = {"id": rec["id"], "name": rec["name"], "fmt": rec["fmt"], "size": rec["size"]} if rec else None
