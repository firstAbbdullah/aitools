"""«ملف الإنجاز»: a step-by-step wizard that gathers a teacher's documents and chains the platform's own tools
into one file.

The wizard's state is one JSON document kept in the browser (sessionStorage). Step 1 holds the teacher's own
documents (qualification, CV, courses and certificates), appended whole to the combined PDF. Each tool step runs
the existing tool on the file uploaded in that step (tools.REGISTRY[...].process), so this module adds only the
joins between them: the schedule's teaching days driving the curriculum plan, and the demo.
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
import safety
import storage
import tempfiles
from tools import REGISTRY

STEPS = [
    ("personal", "الملفات الشخصية"),
    ("schedule", "تقسيم الجدول"),
    ("curriculum", "توزيع المنهج"),
    ("lesson", "معدّ الدروس"),
    ("activities", "أنشطة الصف"),
    ("decks", "العروض والاختبارات"),
    ("remedial", "حالات الضعف وعلاجها"),
    ("export", "المراجعة والتصدير"),
]
TOOL_OF = {"schedule": "trainer_schedule", "curriculum": "curriculum_planner", "lesson": "lesson_builder",
           "activities": "class_activities"}
CATEGORIES = {  # the teacher's own documents (step 1), in the order of the appendices
    "qualification": "المؤهل العلمي",
    "cv": "السيرة الذاتية",
    "certificate": "الدورات والشهادات",
}
MAX_PERSONAL = 20
MAX_DECKS = 70          # a term's lessons (one presentation each, of which the first page goes in the file) and exams
EXAM_KINDS = {"midterm": "اختبار نصفي", "final": "اختبار نهائي"}  # exam papers go in whole
MAX_CASES = 60          # students followed up for a weakness
MAX_EVIDENCE = 20       # evidence of the remedial work (worksheets, tests before and after...)
REMEDIES = [            # the remedies the teacher ticks for each case (a free one can be added)
    "إعادة شرح المهارة بطريقة مختلفة",
    "دروس تقوية",
    "أوراق عمل علاجية",
    "التعلم بالأقران",
    "التعلم باللعب والوسائل المحسوسة",
    "تكليفات منزلية قصيرة",
    "التواصل مع ولي الأمر",
    "إحالة إلى الموجه الطلابي",
]
RESULTS = ["تحسّن", "تحسّن جزئيًا", "لم يتحسّن", "قيد المتابعة"]
_GUESS = [  # a first guess of a document's kind from its name; the teacher can change it
    ("cv", re.compile(r"(سيرة|cv|resume|résumé|curriculum[ _-]?vitae)", re.I)),
    ("qualification", re.compile(r"(مؤهل|بكالوريوس|بكالريوس|ماجستير|دكتوراه|دبلوم|وثيقة التخرج|تخرج|degree|bachelor|master|diploma|phd)", re.I)),
]


class PortfolioError(ValueError):
    pass


def t(value, limit: int = 300) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()[:limit]


def para(value, limit: int = 3000) -> str:
    """Multi-line text: keeps line breaks, trims each line."""
    lines = [re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in str(value if value is not None else "").split("\n")]
    return "\n".join(ln for ln in lines if ln)[:limit]


def blank_state() -> dict:
    return {"version": 1, "step": 1, "personal": [], "files": {}, "schedule": {}, "curriculum": {}, "lesson": {},
            "activities": {}, "decks": [], "remedial": {"cases": [], "evidence": []}}


def guess_category(filename: str) -> str:
    name = str(filename or "")
    return next((key for key, rx in _GUESS if rx.search(name)), "certificate")


def personal(raw, owner: ev.Owner | None = None) -> list[dict]:
    """The step-1 documents in the teacher's order: a known kind, a title, and (with an owner) only files that are
    really theirs and of that kind; anything else is dropped, never read."""
    out, seen = [], set()
    for d in raw if isinstance(raw, list) else []:
        if not isinstance(d, dict) or not isinstance(d.get("id"), str) or d["id"] in seen:
            continue
        meta = ev.info(owner, d["id"]) if owner is not None else None
        if owner is not None and (not meta or meta["role"] != "personal"):
            continue
        seen.add(d["id"])
        category = d.get("category") if d.get("category") in CATEGORIES else guess_category(d.get("name"))
        title = t(d.get("title"), 160) or t(re.sub(r"\.[A-Za-z0-9]{2,5}$", "", str(d.get("name") or "")), 160) or CATEGORIES[category]
        out.append({"id": d["id"], "category": category, "title": title, "ext": (meta or d).get("ext", "")})
        if len(out) >= MAX_PERSONAL:
            break
    return out


def missing_personal(raw, owner: ev.Owner) -> list[str]:
    """Titles of step-1 documents the page lists but the server no longer has for this owner (expired, removed,
    or uploaded in another session): the teacher is told, never left wondering where they went."""
    kept = {d["id"] for d in personal(raw, owner)}
    out = []
    for d in raw if isinstance(raw, list) else []:
        if isinstance(d, dict) and isinstance(d.get("id"), str) and d["id"] not in kept:
            out.append(t(d.get("title"), 160) or t(d.get("name"), 160) or "ملف")
    return out[:MAX_PERSONAL]


def _owned(raw, owner: ev.Owner | None, role, limit: int) -> list[dict]:
    """Uploaded files listed by the page, in its order, with a title: (with an owner) only files that are really
    theirs and of that role; anything else is dropped, never read."""
    out, seen = [], set()
    for d in raw if isinstance(raw, list) else []:
        if not isinstance(d, dict) or not isinstance(d.get("id"), str) or d["id"] in seen:
            continue
        meta = ev.info(owner, d["id"]) if owner is not None else None
        roles = role if isinstance(role, tuple) else (role,)
        if owner is not None and (not meta or meta["role"] not in roles):
            continue
        seen.add(d["id"])
        title = t(d.get("title"), 160) or t(re.sub(r"\.[A-Za-z0-9]{2,5}$", "", str(d.get("name") or "")), 160) or "ملف"
        out.append({"id": d["id"], "title": title, "ext": (meta or d).get("ext", ""),
                    "role": (meta or {}).get("role") or d.get("role") or roles[0], "kind": d.get("kind")})
        if len(out) >= limit:
            break
    return out


def decks(raw, owner: ev.Owner | None = None) -> list[dict]:
    """Step 6: the lessons' presentations (the first page of each is kept) and the exam papers (whole), in the
    teacher's order. `kind`: "deck", or the kind of exam."""
    out = []
    for d in _owned(raw, owner, ("deck", "exam"), MAX_DECKS):
        d["kind"] = "deck" if d["role"] == "deck" else d["kind"] if d["kind"] in EXAM_KINDS else "midterm"
        out.append(d)
    return out


def remedial(raw, owner: ev.Owner | None = None) -> dict:
    """Step 7: the students followed up for a weakness, each with its remedies and result, and the evidence."""
    raw = raw if isinstance(raw, dict) else {}
    cases = []
    for c in raw.get("cases") if isinstance(raw.get("cases"), list) else []:
        if not isinstance(c, dict):
            continue
        ticked = c.get("remedies") if isinstance(c.get("remedies"), list) else []
        case = {"student": t(c.get("student"), 120), "grade": t(c.get("grade"), 60), "subject": t(c.get("subject"), 80),
                "weakness": t(c.get("weakness"), 300), "cause": t(c.get("cause"), 300),
                "remedies": [r for r in REMEDIES if r in ticked], "other": t(c.get("other"), 200),
                "period": t(c.get("period"), 80), "result": c.get("result") if c.get("result") in RESULTS else ""}
        if case["student"] or case["weakness"]:
            cases.append(case)
        if len(cases) >= MAX_CASES:
            break
    return {"cases": cases, "evidence": _owned(raw.get("evidence"), owner, "evidence", MAX_EVIDENCE)}


def missing_files(state: dict, owner: ev.Owner) -> list[tuple[str, list[str]]]:
    """For each step, the titles of files the page lists that the server no longer has for this owner."""
    state = state if isinstance(state, dict) else {}
    rem = state.get("remedial") if isinstance(state.get("remedial"), dict) else {}
    out = []
    for step, raw, role, limit in (("الخطوة 6", state.get("decks"), ("deck", "exam"), MAX_DECKS),
                                   ("الخطوة 7", rem.get("evidence"), "evidence", MAX_EVIDENCE)):
        kept = {d["id"] for d in _owned(raw, owner, role, limit)}
        gone = [t(d.get("title"), 160) or t(d.get("name"), 160) or "ملف" for d in (raw if isinstance(raw, list) else [])
                if isinstance(d, dict) and isinstance(d.get("id"), str) and d["id"] not in kept][:limit]
        if gone:
            out.append((step, gone))
    return out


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


def chosen_logo(state: dict, owner: ev.Owner) -> bytes | None:
    """The logo uploaded for this portfolio in step 6 (only the owner's own, only a logo); None: none chosen."""
    fid = state.get("logo") if isinstance(state, dict) else None
    fid = fid.get("id") if isinstance(fid, dict) else fid
    meta = ev.info(owner, fid) if isinstance(fid, str) else None
    if not meta or meta["role"] != "logo":
        return None
    got = ev.read(owner, fid)
    return got[1] if got else None


# ---------------------------------------------------------------- demo

def _demo_pdf(title: str, blocks: list[str]) -> bytes:
    """A plain sample page (no letterhead): the demo lesson and the demo CV / qualification."""
    import io

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Spacer

    import branding
    branding.register_fonts()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=20 * mm,
                            bottomMargin=20 * mm, title=title)
    width = A4[0] - 40 * mm - 8
    story = []
    for block in blocks:
        first = not story
        story += [branding.pdf_paragraph(block, "Amiri-Bold" if first else "Amiri", 16 if first else 12, 2,
                                         branding.INK, width), Spacer(1, 4 * mm)]
    doc.build(story)
    return buf.getvalue()


def demo_lesson_pdf() -> bytes:
    """The sample lesson as a plain page (no letterhead, so only the lesson's own text is read)."""
    import samples
    return _demo_pdf("دورة الماء في الطبيعة", samples.LESSON.split("\n\n"))


DEMO_TEACHER = "أ. سالم الحربي"
DEMO_CV = ["السيرة الذاتية — أ. سالم الحربي (اسم وهمي)",
           "معلم علوم للمرحلة المتوسطة، بخبرة ثماني سنوات في التدريس، يهتم بالتعلم النشط والتجارب العملية.",
           "الخبرات: معلم علوم في مدرسة الأفق المتوسطة (2018 – الآن)، ومنسق نشاط علمي (2021 – 2023).",
           "المهارات: تصميم التجارب الصفية، وإعداد الاختبارات، وتوظيف التقنية في التعليم، والعمل ضمن فريق.",
           "اللغات: العربية (اللغة الأم)، والإنجليزية (جيد جدًا)."]
DEMO_DEGREE = ["وثيقة المؤهل العلمي (نسخة تجريبية)",
               "تشهد الجامعة الوهمية للعلوم بأن أ. سالم الحربي قد أتمّ متطلبات درجة البكالوريوس في العلوم (الفيزياء) "
               "بتقدير جيد جدًا، وذلك في العام الجامعي 2016 – 2017.",
               "هذه وثيقة تجريبية لأغراض العرض فقط ولا تمثّل شهادة حقيقية."]


def _demo_certificate() -> bytes:
    """A sample course certificate as a picture (Pillow), so the demo also shows an image in the appendix."""
    import io

    from PIL import Image, ImageDraw, ImageFont

    import branding
    img = Image.new("RGB", (1400, 990), (252, 250, 245))
    d = ImageDraw.Draw(img)
    d.rectangle((30, 30, 1370, 960), outline=(18, 122, 120), width=10)
    d.rectangle((60, 60, 1340, 930), outline=(159, 84, 17), width=3)
    regular = str(branding.FONT_DIR / "Amiri-Regular.ttf")
    bold = str(branding.FONT_DIR / "Amiri-Bold.ttf")

    def line(text, y, size, font=regular, fill=(40, 40, 40)):
        f = ImageFont.truetype(font, size)
        try:  # Pillow with raqm shapes Arabic itself; without it, shape it first
            box = d.textbbox((0, 0), text, font=f, direction="rtl")
            d.text(((1400 - (box[2] - box[0])) / 2, y), text, font=f, fill=fill, direction="rtl")
        except (KeyError, ValueError, OSError):
            shaped = branding.ar(text)
            box = d.textbbox((0, 0), shaped, font=f)
            d.text(((1400 - (box[2] - box[0])) / 2, y), shaped, font=f, fill=fill)

    line("شهادة إتمام برنامج تدريبي", 150, 76, bold, (18, 122, 120))
    line("تُمنح هذه الشهادة إلى", 330, 44)
    line(DEMO_TEACHER, 410, 64, bold)
    line("لإتمامه برنامج «استراتيجيات التعلم النشط» بواقع 12 ساعة تدريبية", 540, 42)
    line("شهادة تجريبية لأغراض العرض فقط", 800, 34, regular, (120, 120, 120))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


DEMO_DECKS = ["دورة الماء في الطبيعة", "حالات المادة الثلاث", "الطاقة الشمسية واستخداماتها"]
DEMO_CASES = [
    {"student": "طالب (أ)", "grade": "الأول المتوسط / 2", "subject": "العلوم", "weakness": "التمييز بين التبخر والتكاثف",
     "cause": "خلط بين المفهومين وضعف في قراءة الرسوم التوضيحية",
     "remedies": ["إعادة شرح المهارة بطريقة مختلفة", "أوراق عمل علاجية"], "period": "أسبوعان", "result": "تحسّن"},
    {"student": "طالب (ب)", "grade": "الأول المتوسط / 1", "subject": "العلوم", "weakness": "حل مسائل تحويل الوحدات",
     "cause": "ضعف في مهارات الضرب والقسمة", "remedies": ["دروس تقوية", "التعلم بالأقران", "التواصل مع ولي الأمر"],
     "period": "ثلاثة أسابيع", "result": "تحسّن جزئيًا"},
    {"student": "طالب (ج)", "grade": "الأول المتوسط / 2", "subject": "العلوم", "weakness": "كتابة خطوات التجربة العلمية بترتيبها",
     "cause": "قلة المشاركة في العمل المخبري", "remedies": ["التعلم باللعب والوسائل المحسوسة", "تكليفات منزلية قصيرة"],
     "period": "أسبوعان", "result": "قيد المتابعة"},
]


def _demo_deck(title: str) -> bytes:
    """A sample presentation saved as PDF: a title slide and a second slide (only the first is kept)."""
    import io

    from reportlab.lib.pagesizes import landscape, A4
    from reportlab.pdfgen.canvas import Canvas

    import branding
    branding.register_fonts()
    buf = io.BytesIO()
    w, h = landscape(A4)
    c = Canvas(buf, pagesize=(w, h))
    c.setFillColorRGB(0.07, 0.31, 0.24)
    c.rect(0, 0, w, h, fill=1, stroke=0)
    c.setFillColorRGB(0.66, 0.45, 0.12)
    c.rect(0, h * 0.36, w, 8, fill=1, stroke=0)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Amiri-Bold", 46)
    c.drawCentredString(w / 2, h * 0.55, branding.ar(title))
    c.setFont("Amiri", 22)
    c.drawCentredString(w / 2, h * 0.44, branding.ar("العلوم · الأول المتوسط"))
    c.showPage()
    c.setFont("Amiri-Bold", 30)
    c.drawCentredString(w / 2, h * 0.8, branding.ar("أهداف الدرس"))
    c.showPage()
    c.save()
    return buf.getvalue()


def demo(owner: ev.Owner) -> dict:
    """A complete state with invented content: sample personal documents, and the sample schedule, book pages and
    lesson run through the real tools."""
    import samples
    state = blank_state()
    docs = [("qualification", "مؤهل - بكالوريوس العلوم.pdf", "بكالوريوس العلوم (الفيزياء)", _demo_pdf("المؤهل العلمي", DEMO_DEGREE)),
            ("cv", "السيرة الذاتية.pdf", "السيرة الذاتية", _demo_pdf("السيرة الذاتية", DEMO_CV)),
            ("certificate", "شهادة التعلم النشط.png", "برنامج استراتيجيات التعلم النشط", _demo_certificate())]
    for category, name, title, data in docs:
        meta = ev.public(ev.store_bytes(owner, "personal", name, data))
        state["personal"].append({**meta, "category": category, "title": title})
    files = {}
    for slot, tool_id in (("schedule", "trainer_schedule"), ("curriculum", "curriculum_planner")):
        name, _media, data = samples.get(tool_id)
        files[slot] = ev.public(ev.store_bytes(owner, "source", name, data))
    files["lesson"] = ev.public(ev.store_bytes(owner, "source", "عينة - درس دورة الماء.pdf", demo_lesson_pdf()))
    state["files"] = files
    sched = run_step("schedule", owner, {"file": files["schedule"]["id"]})["result"]
    trainer = DEMO_TEACHER
    subject = next((e["subject"] for e in sched["entries"] if e["trainer"] == trainer), "")
    days = teaching_days(sched["entries"], trainer, subject)
    state["schedule"] = {"file": files["schedule"]["id"], "result": sched, "trainer": trainer, "subject": subject}
    cur = run_step("curriculum", owner, {"file": files["curriculum"]["id"], "weeks": 10, "days": days})["result"]
    state["curriculum"] = {"file": files["curriculum"]["id"], "result": cur, "weeks": 10, "days": days, "linked": True,
                           "header": {"subject": "العلوم", "stage": "الأول المتوسط", "teacher": trainer,
                                      "organization": "مدرسة الأفق المتوسطة", "term": "الفصل الدراسي الأول",
                                      "title": "خطة توزيع منهج العلوم", "start_date": "", "calendar": "gregorian"}}
    lesson = run_step("lesson", owner, {"file": files["lesson"]["id"], "questions": 10, "slides": 6})["pack"]
    state["lesson"] = {"file": files["lesson"]["id"], "pack": lesson, "title": "درس دورة الماء"}
    acts = run_step("activities", owner, {"file": files["lesson"]["id"], "mode": "groups"})["pack"]
    state["activities"] = {"file": files["lesson"]["id"], "pack": acts}
    for title in DEMO_DECKS:
        meta = ev.public(ev.store_bytes(owner, "deck", f"{title}.pdf", _demo_deck(title)))
        state["decks"].append({**meta, "title": title, "kind": "deck"})
    for kind in EXAM_KINDS:
        term = "منتصف الفصل" if kind == "midterm" else "نهاية الفصل"
        title = "أسئلة الاختبار النصفي" if kind == "midterm" else "أسئلة الاختبار النهائي"
        paper = _demo_pdf(title, [f"{title} — العلوم — الأول المتوسط (عينة تجريبية)", f"اختبار {term}، الزمن: ساعة واحدة.",
                                  "السؤال الأول: اختر الإجابة الصحيحة: يتحول الماء من سائل إلى غاز بعملية (التبخر / التكاثف / التجمد).",
                                  "السؤال الثاني: ضع علامة صح أو خطأ: تتكون السحب من تكاثف بخار الماء.",
                                  "السؤال الثالث: اشرح بأسلوبك مراحل دورة الماء في الطبيعة."])
        meta = ev.public(ev.store_bytes(owner, "exam", f"{title}.pdf", paper))
        state["decks"].append({**meta, "title": title, "kind": kind})
    sheet = _demo_pdf("ورقة عمل علاجية", ["ورقة عمل علاجية: التبخر والتكاثف (عينة تجريبية)",
                                         "1. اكتب تعريف التبخر بأسلوبك.", "2. اكتب تعريف التكاثف بأسلوبك.",
                                         "3. صنّف المواقف التالية إلى تبخر أو تكاثف: جفاف الملابس، قطرات الماء على كأس بارد."])
    meta = ev.public(ev.store_bytes(owner, "evidence", "ورقة عمل علاجية.pdf", sheet))
    state["remedial"] = {"cases": [dict(c) for c in DEMO_CASES],
                         "evidence": [{**meta, "title": "ورقة عمل علاجية: التبخر والتكاثف"}]}
    state["step"] = len(STEPS)
    return state


# ---------------------------------------------------------------- generated files waiting to be downloaded
BUILD_DIR = storage.DATA_DIR / "cache" / "portfolio_builds"
BUILD_TTL = 2 * 3600
BUILD_CACHE = tempfiles.register("portfolio_builds", BUILD_DIR, BUILD_TTL, 1024 * 1024 * 1024, ("json",))
BUILD_TOKEN = re.compile(r"^[0-9a-f]{32}$")
OUT_KEY = re.compile(r"^[a-z][a-z0-9]{1,11}-(pdf|zip|docx)$")


def _build_path(token: str, suffix: str) -> Path | None:
    if not BUILD_TOKEN.match(token or "") or not re.fullmatch(r"[a-z0-9.-]{1,24}", suffix):
        return None
    return safety.contained(BUILD_DIR, BUILD_DIR / f"{token}.{suffix}")


def save_build(owner: ev.Owner, outputs: list[dict]) -> str:
    """Keeps the generated files until they are downloaded (visitors) or the cache expires."""
    tempfiles.sweep(BUILD_CACHE)
    token = secrets.token_hex(16)
    for o in outputs:
        tempfiles.write_atomic(_build_path(token, f"{o['key']}.{o['fmt']}"), o["content"])
    meta = {"owner": [owner.kind, owner.key], "created": time.time(),
            "outputs": [{k: o[k] for k in ("key", "name", "fmt", "pages", "size", "size_text", "title", "saved")}
                        for o in outputs]}
    tempfiles.write_atomic(_build_path(token, "json"), json.dumps(meta, ensure_ascii=False))
    return token


def build_output(owner: ev.Owner, token: str, key: str) -> tuple[dict, Path] | None:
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
    file = _build_path(token, f"{key}.{out['fmt']}")
    if not file or not file.is_file() or file.is_symlink():
        return None
    return out, file
