"""الخطة العلاجية: the teacher picks the students who need help, the skills they are weak in (lessons from the question
bank or typed) and the ways of helping them (from a ready list or typed), with a period and a goal. Two files: one plan
for the group (each student's mark before, an empty column for after, signatures) and one page for each student
(with a follow-up table and a line for the parent's signature)."""
import io
import re
import secrets
from datetime import date

import branding
from branding import Identity
from classes import ClassError, _pdf_table, day, full_date, text

MAX_PLANS = 30
MAX_SKILLS = 15
MAX_SKILL = 120
MAX_METHODS = 12
MAX_METHOD = 80
MAX_GOAL = 300
MAX_NOTE = 120
MAX_MARK_TEXT = 12
FOLLOW_ROWS = 8
METHODS = ["إعادة شرح المهارة بطريقة مختلفة", "التعلم بالأقران", "أوراق عمل علاجية", "التعلم باللعب", "الوسائل التعليمية والمحسوسات",
           "تقسيم المهارة إلى خطوات صغيرة", "التعزيز والتشجيع المستمر", "واجبات منزلية قصيرة بمتابعة ولي الأمر",
           "حصص تقوية إضافية", "اختبار قصير بعد كل مهارة"]
MODES = {"group": "خطة المجموعة", "students": "صفحة لكل طالب", "both": "الاثنين"}


def _list(items, n: int, size: int) -> list[str]:
    out, seen = [], set()
    for x in items if isinstance(items, list) else []:
        t = text(x, size)
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out[:n]


def _day(v) -> str:
    try:
        return day(v) if v else ""
    except ClassError:
        return ""


def clean_plan(p: dict, roster: list[dict]) -> dict:
    p = p if isinstance(p, dict) else {}
    ids = {s["id"] for s in roster}
    students, seen = [], set()
    for s in p.get("students") if isinstance(p.get("students"), list) else []:
        if isinstance(s, dict) and s.get("id") in ids and s["id"] not in seen:
            seen.add(s["id"])
            students.append({"id": s["id"], "before": text(s.get("before"), MAX_MARK_TEXT), "note": text(s.get("note"), MAX_NOTE)})
    pid = p.get("id") if isinstance(p.get("id"), str) and re.fullmatch(r"[a-f0-9]{8,16}", p.get("id")) else secrets.token_hex(5)
    return {"id": pid, "title": text(p.get("title"), 80), "subject": text(p.get("subject"), 60),
            "skills": _list(p.get("skills"), MAX_SKILLS, MAX_SKILL), "methods": _list(p.get("methods"), MAX_METHODS, MAX_METHOD),
            "start": _day(p.get("start")), "end": _day(p.get("end")), "goal": text(p.get("goal"), MAX_GOAL),
            "students": students, "created": _day(p.get("created")) or date.today().isoformat()}


def plans(data, roster: list[dict]) -> list[dict]:
    return [clean_plan(p, roster) for p in (data if isinstance(data, list) else [])[:MAX_PLANS] if isinstance(p, dict)]


def save(doc: list[dict], plan: dict, roster: list[dict]) -> tuple[list[dict], dict]:
    plan = clean_plan(plan, roster)
    for i, p in enumerate(doc):
        if p["id"] == plan["id"]:
            plan["created"] = p["created"]
            doc[i] = plan
            return doc, plan
    if len(doc) >= MAX_PLANS:
        raise ClassError(f"وصلت إلى الحد ({MAX_PLANS} خطة في الصف)؛ احذف خطة قديمة.")
    return doc + [plan], plan


def _span(plan: dict, calendar: str) -> str:
    a, b = plan["start"], plan["end"]
    if a and b:
        if b < a:
            a, b = b, a
        return f"من {full_date(date.fromisoformat(a), calendar)} إلى {full_date(date.fromisoformat(b), calendar)}"
    if a:
        return f"تبدأ {full_date(date.fromisoformat(a), calendar)}"
    return ""


def file(ident: Identity, grade: str, plan: dict, roster: list[dict], mode: str = "group", calendar: str = "hijri") -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Spacer, Table, TableStyle
    if mode not in MODES:
        raise ClassError("اختر شكل الملف.")
    names = {s["id"]: s["name"] for s in roster}
    students = [s for s in plan["students"] if s["id"] in names]
    if not students:
        raise ClassError("اختر الطلاب المشمولين بالخطة أولًا.")
    if not plan["skills"]:
        raise ClassError("أضف مهارة واحدة على الأقل.")
    span = _span(plan, calendar)
    heading = plan["title"] or "خطة علاجية"
    ident.title = ident.title or heading
    base = [("الصف", grade)] + ([("المادة", plan["subject"])] if plan["subject"] else []) + ([("المدة", span)] if span else [])
    buf = io.BytesIO()
    doc = branding.pdf_document(buf, A4, ident, 12 * mm)
    width = A4[0] - 24 * mm
    para = branding.pdf_paragraph

    def section(title):
        return [Spacer(1, 4 * mm), para(title, "Amiri-Bold", 13, 2, ident.palette.primary), Spacer(1, 1.5 * mm)]

    def bullets(items):
        return [para(f"{i}. {x}", "Amiri", 11, 2, branding.INK, width) for i, x in enumerate(items, 1)]

    def signs(roles):
        n = len(roles)
        t = Table([[para(r, "Amiri-Bold", 11, 1) for r in reversed(roles)],
                   [para("الاسم: ....................", "Amiri", 10, 1) for _ in roles],
                   [para("التوقيع: ..................", "Amiri", 10, 1) for _ in roles]], colWidths=[width / n] * n)
        t.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, -1), 5), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        return [Spacer(1, 10 * mm), t]

    def body_parts():
        out = section("المهارات المستهدفة") + bullets(plan["skills"])
        if plan["methods"]:
            out += section("الأساليب العلاجية") + bullets(plan["methods"])
        if plan["goal"]:
            out += section("الهدف") + [para(plan["goal"], "Amiri", 11, 2, branding.INK, width)]
        return out

    story = []
    if mode in ("group", "both"):
        ident.extra = base + [("عدد الطلاب", str(len(students)))]
        story += branding.pdf_letterhead(ident, width, heading)
        story += body_parts()
        story += section("الطلاب المشمولون بالخطة")
        rows = [["م", "اسم الطالب", "الدرجة قبل العلاج", "الدرجة بعد العلاج", "ملاحظات"]]
        rows += [[str(i), names[s["id"]], s["before"], "", s["note"]] for i, s in enumerate(students, 1)]
        story.append(_pdf_table(rows, [10 * mm, width - 10 * mm - 2 * 30 * mm - 50 * mm, 30 * mm, 30 * mm, 50 * mm], ident, 10.5))
        story += signs(["معلم المادة", "الموجّه الطلابي", "مدير المدرسة"])
    if mode in ("students", "both"):
        for k, s in enumerate(students):
            if story:
                story.append(PageBreak())
            ident.extra = [("الطالب", names[s["id"]])] + base + ([("الدرجة قبل العلاج", s["before"])] if s["before"] else [])
            story += branding.pdf_letterhead(ident, width, heading)
            story += body_parts()
            if s["note"]:
                story += section("ملاحظة المعلم") + [para(s["note"], "Amiri", 11, 2, branding.INK, width)]
            story += section("متابعة تنفيذ الخطة")
            rows = [["م", "التاريخ", "المهارة", "ما نُفّذ", "مستوى التقدم"]] + [[str(i), "", "", "", ""] for i in range(1, FOLLOW_ROWS + 1)]
            t = _pdf_table(rows, [10 * mm, 28 * mm, 45 * mm, width - 10 * mm - 28 * mm - 45 * mm - 32 * mm, 32 * mm], ident, 10.5, first_wide=0)
            t.setStyle(TableStyle([("TOPPADDING", (0, 1), (-1, -1), 9), ("BOTTOMPADDING", (0, 1), (-1, -1), 10)]))
            story.append(t)
            story += signs(["معلم المادة", "ولي الأمر"])
    branding.pdf_build(doc, story, ident)
    return buf.getvalue()
