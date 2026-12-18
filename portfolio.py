"""«مُعدّ ملف الإنجاز»: a nine-step wizard that chains the platform's own tools into one teacher's portfolio.

The wizard's state is one JSON document (kept in the browser for visitors, in db.portfolio_drafts for
signed-in users). Each tool step runs the existing tool on a file of step 1 (tools.REGISTRY[...].process),
so this module adds only the joins between them: which file feeds which step, the schedule's teaching days
driving the curriculum plan, the remedial plans and the portfolio itself, and the demo.
"""
from __future__ import annotations

import json
import re
import secrets
import time
import uuid
from pathlib import Path

import analyzer
import curriculum_planner
import portfolio_evidence as ev
import portfolio_forms
import safety
import storage
import tempfiles
from tools import REGISTRY

STEPS = [
    ("files", "الملفات الأساسية"),
    ("schedule", "تقسيم الجدول"),
    ("curriculum", "توزيع المنهج"),
    ("lesson", "معدّ الدروس"),
    ("activities", "أنشطة الصف"),
    ("questions", "أسئلة الاختبارات"),
    ("remedial", "الخطة العلاجية"),
    ("portfolio", "ملف الإنجاز"),
    ("export", "المراجعة والتصدير"),
]
TOOL_OF = {"schedule": "trainer_schedule", "curriculum": "curriculum_planner", "lesson": "lesson_builder",
           "activities": "class_activities"}
SLOTS = ("schedule", "curriculum", "support")  # the step-1 files
MAX_AXES = 30
MAX_EVIDENCE = 40
MAX_STUDENTS = 60
DEMO_DIR = Path(__file__).resolve().parent / "static" / "portfolio" / "demo"


class PortfolioError(ValueError):
    pass


def t(value, limit: int = 300) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()[:limit]


def para(value, limit: int = 3000) -> str:
    """Multi-line text: keeps line breaks, trims each line."""
    lines = [re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in str(value if value is not None else "").split("\n")]
    return "\n".join(ln for ln in lines if ln)[:limit]


def blank_state() -> dict:
    return {"version": 1, "step": 1, "files": {}, "schedule": {}, "curriculum": {}, "lesson": {}, "activities": {},
            "questions": {"title": "", "items": []}, "remedial": {"students": []},
            "portfolio": {"cover": {}, "bio": "", "axes": [], "evidence": []}, "logo": ""}


# ---------------------------------------------------------------- running the existing tools

def _file(owner: ev.Owner, fid) -> tuple[str, bytes]:
    got = ev.read(owner, fid) if isinstance(fid, str) else None
    if not got:
        raise PortfolioError("الملف المطلوب غير موجود؛ ارفعه من جديد في الخطوة الأولى.")
    meta, data = got
    return f"{uuid.uuid4().hex[:8]}.{meta['ext']}", data  # the tool sees a neutral name with the real extension


def teaching_days(entries: list[dict], trainer: str = "", subject: str = "") -> list[int]:
    """Week days (0=Sunday..4=Thursday) on which the chosen teacher teaches the chosen subject."""
    days = set()
    for e in entries or []:
        if trainer and e.get("trainer") != trainer:
            continue
        if subject and e.get("subject") != subject:
            continue
        d = analyzer.day_index(str(e.get("day") or ""))
        if d is not None and 0 <= d < 5:
            days.add(d)
    return sorted(days)


def distribute_on_days(titles: list[str], n_weeks: int, days: list[int]) -> tuple[list[list[str]], int]:
    """The curriculum planner's distribution, but only on the days the schedule says the subject is taught."""
    if not days or len(days) >= 5:
        return curriculum_planner.distribute(titles, n_weeks)
    slots = n_weeks * len(days)
    flat, overflow = [""] * slots, max(0, len(titles) - slots)
    if len(titles) <= slots:
        flat[:len(titles)] = titles
    else:  # more lessons than teaching days: share days evenly, as the planner does
        per, extra = divmod(len(titles), slots)
        pos = 0
        for i in range(slots):
            take = per + (1 if i < extra else 0)
            flat[i] = "\n".join(titles[pos:pos + take])
            pos += take
    grid = []
    for w in range(n_weeks):
        row = [""] * 5
        for k, d in enumerate(days):
            row[d] = flat[w * len(days) + k]
        grid.append(row)
    return grid, overflow


def _int(value, lo: int, hi: int, default: int | None) -> int | None:
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def run_step(step: str, owner: ev.Owner, body: dict) -> dict:
    """Runs one tool step on a step-1 file. `body` holds the file id and the step's options."""
    if step not in TOOL_OF:
        raise PortfolioError("خطوة غير معروفة.")
    tool = REGISTRY[TOOL_OF[step]]
    opts = {"start_page": _int(body.get("start_page"), 1, 2000, None), "end_page": _int(body.get("end_page"), 1, 2000, None)}
    if step == "activities" and not body.get("file") and body.get("text"):
        return {"pack": tool.action("generate", {"text": str(body.get("text"))[:20000], "mode": body.get("mode")})}
    name, data = _file(owner, body.get("file"))
    if step == "schedule":
        return {"result": tool.process([(name, data)], {})}
    if step == "curriculum":
        n_weeks = _int(body.get("weeks"), 1, curriculum_planner.MAX_WEEKS, curriculum_planner.DEFAULT_WEEKS)
        result = tool.process([(name, data)], {**opts, "weeks": n_weeks})
        days = [d for d in body.get("days") or [] if isinstance(d, int) and 0 <= d < 5]
        if days:  # linked to step 2: lessons only on the teacher's days for this subject
            titles = [lesson["title"] for lesson in result["lessons"]]
            result["grid"], _ = distribute_on_days(titles, n_weeks, sorted(set(days)))
            result["days"] = sorted(set(days))
        result["weeks"] = n_weeks
        result.pop("source", None)
        return {"result": result}
    if step == "lesson":
        opts.update({"questions": _int(body.get("questions"), 5, 40, 12), "slides": _int(body.get("slides"), 3, 30, 8),
                     "level": body.get("level") or "intermediate"})
        return {"pack": tool.process([(name, data)], opts)}
    if body.get("mode") in ("groups", "teams"):
        opts["mode"] = body["mode"]
    return {"pack": tool.process([(name, data)], opts)}


# ---------------------------------------------------------------- remedial plans and the portfolio

STUDENT_FIELDS = {"name": 120, "grade": 60, "subject": 80, "weaknesses": 1500, "goals": 1500, "actions": 1500,
                  "duration": 80, "owner": 120, "indicators": 1500, "notes": 1500}
COVER_FIELDS = {"name": 120, "role": 20, "field": 120, "organization": 160, "period": 80}
ROLES = {"teacher": "معلم", "trainer": "مدرب", "معلم": "معلم", "مدرب": "مدرب", "معلمة": "معلمة", "مدربة": "مدربة"}


def students(raw) -> list[dict]:
    out = []
    for s in raw if isinstance(raw, list) else []:
        if not isinstance(s, dict):
            continue
        row = {k: (para(s.get(k), n) if n > 200 else t(s.get(k), n)) for k, n in STUDENT_FIELDS.items()}
        if row["name"]:
            out.append(row)
        if len(out) >= MAX_STUDENTS:
            break
    return out


def portfolio(raw, owner: ev.Owner | None = None) -> dict:
    """Cover, summary, axes (in the user's order) and evidence; evidence pointing at a file that isn't the
    owner's is dropped, and a link to an axis that no longer exists becomes "general"."""
    raw = raw if isinstance(raw, dict) else {}
    cover_raw = raw.get("cover") if isinstance(raw.get("cover"), dict) else {}
    cover = {k: t(cover_raw.get(k), n) for k, n in COVER_FIELDS.items()}
    cover["role"] = ROLES.get(cover["role"], "معلم")
    axes, ids = [], set()
    for a in raw.get("axes") if isinstance(raw.get("axes"), list) else []:
        if not isinstance(a, dict) or not t(a.get("title")):
            continue
        aid = t(a.get("id"), 40) or uuid.uuid4().hex[:10]
        if aid in ids:
            aid = uuid.uuid4().hex[:10]
        ids.add(aid)
        axes.append({"id": aid, "title": t(a.get("title"), 160), "description": para(a.get("description"), 2500)})
        if len(axes) >= MAX_AXES:
            break
    evidence = []
    for e in raw.get("evidence") if isinstance(raw.get("evidence"), list) else []:
        if not isinstance(e, dict):
            continue
        fid = e.get("file") if isinstance(e.get("file"), str) else ""
        if owner is not None:
            meta = ev.info(owner, fid)
            if not meta or meta["role"] != "evidence":
                continue
        evidence.append({"file": fid, "title": t(e.get("title"), 160) or "شاهد", "description": para(e.get("description"), 1200),
                         "axis": e.get("axis") if e.get("axis") in ids else ""})
        if len(evidence) >= MAX_EVIDENCE:
            break
    return {"cover": cover, "bio": para(raw.get("bio"), 2500), "axes": axes, "evidence": evidence}


def questions(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    return {"title": t(raw.get("title"), 160), "items": portfolio_forms.sanitize(raw.get("items"))}


def draft_title(state: dict) -> str:
    cover = ((state.get("portfolio") or {}).get("cover") or {}) if isinstance(state, dict) else {}
    name = t(cover.get("name"), 80) if isinstance(cover, dict) else ""
    return f"ملف إنجاز {name}".strip() if name else "ملف إنجاز بلا عنوان"


# ---------------------------------------------------------------- demo

DEMO_EVIDENCE = [
    ("evidence-class.png", "حصة تطبيقية في المختبر", "طلاب الصف الأول المتوسط ينفّذون تجربة تبخّر الماء ضمن درس دورة الماء.", 0),
    ("evidence-certificate.png", "شهادة حضور برنامج تدريبي", "برنامج «استراتيجيات التعلم النشط» بواقع 12 ساعة تدريبية.", 1),
    ("evidence-chart.png", "تحسّن نتائج الطلاب", "مقارنة متوسط الدرجات قبل الخطة العلاجية وبعدها (من 61% إلى 78%).", 2),
]
DEMO_QUESTIONS_CSV = (
    "Timestamp,Email Address,Score,ما الذي يحدث للماء عند تسخينه؟,اختر مراحل دورة الماء,السحب تتكون من بخار الماء المتكاثف,"
    "اذكر مثالًا على التكاثف من حياتك اليومية\n"
    "2025/10/05 08:01,s1@example.com,3 / 4,يتبخر,التبخر;التكاثف;الهطول,صواب,قطرات الماء على كأس بارد\n"
    "2025/10/05 08:03,s2@example.com,2 / 4,يتجمد,التبخر;الهطول,صواب,الندى\n"
    "2025/10/05 08:04,s3@example.com,2 / 4,يتبخر,التبخر;التكاثف,خطأ,بخار الحمام على المرآة\n"
    "Answer key,,,يتبخر,التبخر;التكاثف;الهطول,صواب,\n"
)


def demo_lesson_pdf() -> bytes:
    """The sample lesson as a plain page (no letterhead, so only the lesson's own text is read)."""
    import io

    import samples
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Spacer

    import branding
    branding.register_fonts()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=20 * mm,
                            bottomMargin=20 * mm, title="دورة الماء في الطبيعة")
    width = A4[0] - 40 * mm - 8
    story = []
    for block in samples.LESSON.split("\n\n"):
        first = not story
        story += [branding.pdf_paragraph(block, "Amiri-Bold" if first else "Amiri", 16 if first else 12, 2,
                                         branding.INK, width), Spacer(1, 4 * mm)]
    doc.build(story)
    return buf.getvalue()


def demo(owner: ev.Owner) -> dict:
    """A complete state with invented content: the sample schedule and book pages run through the real tools,
    and the evidence images and coloured logo shipped in static/portfolio/demo."""
    import samples
    state = blank_state()
    files = {}
    for slot, tool_id in (("schedule", "trainer_schedule"), ("curriculum", "curriculum_planner")):
        name, _media, data = samples.get(tool_id)
        files[slot] = ev.public(ev.store_bytes(owner, "source", name, data))
    files["support"] = ev.public(ev.store_bytes(owner, "source", "عينة - درس دورة الماء.pdf", demo_lesson_pdf()))
    state["files"] = files
    sched = run_step("schedule", owner, {"file": files["schedule"]["id"]})["result"]
    trainer = "أ. سالم الحربي"
    subject = next((e["subject"] for e in sched["entries"] if e["trainer"] == trainer), "")
    days = teaching_days(sched["entries"], trainer, subject)
    state["schedule"] = {"file": files["schedule"]["id"], "result": sched, "trainer": trainer, "subject": subject}
    cur = run_step("curriculum", owner, {"file": files["curriculum"]["id"], "weeks": 10, "days": days})["result"]
    state["curriculum"] = {"file": files["curriculum"]["id"], "result": cur, "weeks": 10, "days": days, "linked": True,
                           "header": {"subject": "العلوم", "stage": "الأول المتوسط", "teacher": trainer,
                                      "organization": "مدرسة الأفق المتوسطة", "term": "الفصل الدراسي الأول",
                                      "title": "خطة توزيع منهج العلوم", "start_date": "", "calendar": "gregorian"}}
    lesson = run_step("lesson", owner, {"file": files["support"]["id"], "questions": 10, "slides": 6})["pack"]
    state["lesson"] = {"file": files["support"]["id"], "pack": lesson, "title": "درس دورة الماء"}
    acts = run_step("activities", owner, {"file": files["support"]["id"], "mode": "groups"})["pack"]
    state["activities"] = {"file": files["support"]["id"], "pack": acts}
    state["questions"] = {"title": "اختبار قصير: دورة الماء", "items": portfolio_forms.parse("form.csv", DEMO_QUESTIONS_CSV.encode())}
    state["remedial"] = {"students": students([
        {"name": "طالب تجريبي (أ)", "grade": "الأول المتوسط", "subject": "العلوم",
         "weaknesses": "الخلط بين التبخر والتكاثف\nصعوبة قراءة الرسم البياني", "goals": "أن يميّز بين مراحل دورة الماء الأربع",
         "actions": "بطاقات مفاهيم مصوّرة\nتعلم بالأقران مرتين أسبوعيًا\nتجربة عملية قصيرة", "duration": "4 أسابيع",
         "owner": trainer, "indicators": "إجابة 4 من 5 أسئلة صحيحة في اختبار قصير", "notes": "تواصل مع ولي الأمر أسبوعيًا"},
        {"name": "طالبة تجريبية (ب)", "grade": "الأول المتوسط", "subject": "العلوم",
         "weaknesses": "ضعف في كتابة الإجابات المطوّلة", "goals": "كتابة فقرة علمية من 3 جمل مترابطة",
         "actions": "أمثلة لإجابات مكتوبة\nتغذية راجعة فردية", "duration": "3 أسابيع", "owner": trainer,
         "indicators": "تحسن درجة السؤال المقالي إلى 7 من 10", "notes": ""},
    ])}
    axes = [{"id": "ax-teach", "title": "التخطيط والتدريس", "description": "إعداد خطط الدروس وتوزيع المنهج وتنويع استراتيجيات التدريس."},
            {"id": "ax-growth", "title": "التطوير المهني", "description": "حضور البرامج التدريبية وتبادل الخبرات مع الزملاء."},
            {"id": "ax-results", "title": "نتائج الطلاب", "description": "متابعة مستوى الطلاب وتنفيذ الخطط العلاجية وقياس أثرها."}]
    evidence = []
    for fname, title, desc, ax in DEMO_EVIDENCE:
        path = DEMO_DIR / fname
        if path.is_file():
            meta = ev.store_bytes(owner, "evidence", fname, path.read_bytes())
            evidence.append({"file": meta["id"], "title": title, "description": desc, "axis": axes[ax]["id"],
                             "name": meta["name"], "ext": meta["ext"]})
    state["portfolio"] = {"cover": {"name": trainer, "role": "معلم", "field": "العلوم - المرحلة المتوسطة",
                                    "organization": "مدرسة الأفق المتوسطة", "period": "الفصل الدراسي الأول 1447هـ"},
                          "bio": "معلم علوم بخبرة ثماني سنوات في المرحلة المتوسطة، يهتم بالتعلم النشط والتجارب العملية "
                                 "وتوظيف التقنية في الصف، ويحرص على متابعة الطلاب المتعثرين بخطط علاجية فردية.",
                          "axes": axes, "evidence": evidence}
    logo = DEMO_DIR / "logo.png"
    if logo.is_file():
        state["logo"] = ev.public(ev.store_bytes(owner, "logo", "logo.png", logo.read_bytes()))
    state["step"] = 9
    return state


# ---------------------------------------------------------------- generated files waiting to be downloaded
BUILD_DIR = storage.DATA_DIR / "cache" / "portfolio_builds"
BUILD_TTL = 2 * 3600
BUILD_CACHE = tempfiles.register("portfolio_builds", BUILD_DIR, BUILD_TTL, 1024 * 1024 * 1024, ("json",))
BUILD_TOKEN = re.compile(r"^[0-9a-f]{32}$")
OUT_KEY = re.compile(r"^[a-z]{2,12}-(pdf|docx|zip)$")


def _build_path(token: str, suffix: str) -> Path | None:
    if not BUILD_TOKEN.match(token or "") or not re.fullmatch(r"[a-z0-9.-]{1,24}", suffix):
        return None
    return safety.contained(BUILD_DIR, BUILD_DIR / f"{token}.{suffix}")


def save_build(owner: ev.Owner, outputs: list[dict], previews: dict) -> str:
    """Keeps the generated files until they are downloaded (visitors) or the cache expires. `previews` maps an
    output key to the PDF that shows it (a DOCX is previewed through its PDF twin)."""
    tempfiles.sweep(BUILD_CACHE)
    token = secrets.token_hex(16)
    for o in outputs:
        tempfiles.write_atomic(_build_path(token, f"{o['key']}.{o['fmt']}"), o["content"])
    for key, data in previews.items():
        tempfiles.write_atomic(_build_path(token, f"{key}.view.pdf"), data)
    meta = {"owner": [owner.kind, owner.key], "created": time.time(),
            "outputs": [{k: o[k] for k in ("key", "name", "fmt", "pages", "size", "size_text", "title", "saved")}
                        for o in outputs]}
    tempfiles.write_atomic(_build_path(token, "json"), json.dumps(meta, ensure_ascii=False))
    return token


def build_output(owner: ev.Owner, token: str, key: str, preview: bool = False) -> tuple[dict, Path] | None:
    """The file of one output, only for the owner of the build (anyone else: not found)."""
    if not OUT_KEY.match(key or ""):
        return None
    path = _build_path(token, "json")
    try:
        meta = json.loads(path.read_text("utf-8")) if path else None
    except (OSError, ValueError):
        return None
    if not meta or meta.get("owner") != [owner.kind, owner.key]:
        return None
    out = next((o for o in meta["outputs"] if o["key"] == key), None)
    if not out:
        return None
    file = _build_path(token, f"{key}.view.pdf" if preview and out["fmt"] == "docx" else f"{key}.{out['fmt']}")
    if not file or not file.is_file() or file.is_symlink():
        return None
    return out, file
