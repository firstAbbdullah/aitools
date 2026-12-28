"""التقرير الشهري: one grade's month for the principal, as a PDF the teacher sends: attendance (holidays left out),
behaviour notes, remedial plans and mobile quizzes in the month, and the honour board's first three."""
from datetime import date, timedelta
from xml.sax.saxutils import escape

import behaviour
import quizzes
import remedial
from branding import Identity
from classes import ClassError, _pdf, _pdf_table, full_date, period

HIJRI_MONTHS = ["محرم", "صفر", "ربيع الأول", "ربيع الآخر", "جمادى الأولى", "جمادى الآخرة", "رجب", "شعبان", "رمضان",
                "شوال", "ذو القعدة", "ذو الحجة"]
GREG_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
TOP = 10
REPEAT_BAD = 2  # bad notes in the month from which a student is listed


def months(today: date | None = None, n: int = 12) -> list[dict]:
    """The last n months, newest first, in both calendars: [{label, start, end, calendar}]."""
    from hijridate import Gregorian, Hijri
    today = today or date.today()
    out = []
    h = Gregorian(today.year, today.month, today.day).to_hijri()
    y, m = h.year, h.month
    for _ in range(n):
        a = Hijri(y, m, 1).to_gregorian()
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        b = Hijri(ny, nm, 1).to_gregorian() - timedelta(days=1)
        out.append({"label": f"{HIJRI_MONTHS[m - 1]} {y}هـ", "start": a.isoformat(), "end": b.isoformat(), "calendar": "hijri"})
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    y, m = today.year, today.month
    for _ in range(n):
        a = date(y, m, 1)
        b = (date(y + (m == 12), m % 12 + 1, 1)) - timedelta(days=1)
        out.append({"label": f"{GREG_MONTHS[m - 1]} {y}م", "start": a.isoformat(), "end": b.isoformat(), "calendar": "gregorian"})
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return out


def gather(uid: int, gid: int, roster: list[dict], days: dict[str, dict], start: str, end: str,
           off: dict[str, str], plans_raw, honor_rows: list[dict]) -> dict:
    a, b = period(start, end)
    s, e = a.isoformat(), b.isoformat()
    names = {x["id"]: x["name"] for x in roster}
    # attendance, holidays left out
    days = {d: m for d, m in days.items() if s <= d <= e and d not in off}
    per = {sid: {"p": 0, "l": 0, "e": 0, "a": 0} for sid in names}
    for marks in days.values():
        for sid, st in marks.items():
            if sid in per and st in per[sid]:
                per[sid][st] += 1
    tot = {k: sum(c[k] for c in per.values()) for k in ("p", "l", "e", "a")}
    marked = sum(tot.values())
    absent = sorted(((sid, c) for sid, c in per.items() if c["a"] or c["e"] or c["l"]),
                    key=lambda x: (-x[1]["a"], -x[1]["e"], -x[1]["l"]))[:TOP]
    att = {"days": len(days), "totals": tot, "rate": round(100 * (tot["p"] + tot["l"]) / marked) if marked else None,
           "rows": [{"name": names[sid], **c, "rate": round(100 * (c["p"] + c["l"]) / max(1, sum(c.values())))} for sid, c in absent]}
    # behaviour notes
    items = [n for n in behaviour.notes(uid, gid, None, s, e, behaviour.MAX_NOTES) if n["student_id"] in names]
    cnt: dict[str, dict] = {}
    for n in items:
        c = cnt.setdefault(n["student_id"], {"good": 0, "bad": 0, "last_bad": ""})
        c[n["kind"]] += 1
        if n["kind"] == "bad" and not c["last_bad"]:
            c["last_bad"] = " — ".join(x for x in (n["label"], n["text"]) if x)
    bad = sorted(((sid, c) for sid, c in cnt.items() if c["bad"] >= REPEAT_BAD), key=lambda x: -x[1]["bad"])[:TOP]
    good = sorted(((sid, c) for sid, c in cnt.items() if c["good"]), key=lambda x: -x[1]["good"])[:5]
    notes = {"good": sum(n["kind"] == "good" for n in items), "bad": sum(n["kind"] == "bad" for n in items),
             "bad_rows": [{"name": names[sid], **c} for sid, c in bad], "good_rows": [{"name": names[sid], **c} for sid, c in good]}
    # remedial plans running in the month (or made in it, without dates)
    plans = []
    for p in remedial.plans(plans_raw, roster):
        ps, pe = p["start"] or p["created"], p["end"] or p["start"] or p["created"]
        if ps <= e and pe >= s and p["students"]:
            plans.append({"title": p["title"] or "خطة علاجية", "subject": p["subject"], "students": len(p["students"]),
                          "skills": len(p["skills"]), "start": p["start"], "end": p["end"]})
    # mobile quizzes made in the month
    qs = []
    for q in quizzes.list_for(uid, gid):
        if s <= q["created_at"][:10] <= e:
            full = quizzes.get(uid, gid, q["id"])
            scores = [x["score"] for x in full["submissions"] if x["score"]["max"]]
            avg = round(100 * sum(x["total"] / x["max"] for x in scores) / len(scores)) if scores else None
            qs.append({"title": q["title"] or "اختبار قصير", "day": q["created_at"][:10], "questions": q["questions"],
                       "answers": len(scores), "avg": avg})
    qs.sort(key=lambda q: q["day"])
    top = [r for r in honor_rows if r["rank"] <= 3 and r["total"] > 0][:3]
    return {"start": s, "end": e, "students": len(roster), "attendance": att, "notes": notes, "plans": plans, "quizzes": qs,
            "honor": [{"rank": r["rank"], "name": r["name"], "total": r["total"]} for r in top]}


def file(ident: Identity, grade: str, teacher: str, label: str, data: dict, calendar: str = "hijri") -> bytes:
    if not data["students"]:
        raise ClassError("أضف طلاب الصف أولًا في «كشف الطلاب».")
    a, b = date.fromisoformat(data["start"]), date.fromisoformat(data["end"])
    ident.title = ident.title or "التقرير الشهري"
    ident.extra = [("الصف", grade), ("الشهر", label or f"من {full_date(a, calendar)} إلى {full_date(b, calendar)}"),
                   ("عدد الطلاب", str(data["students"]))] + ([("المعلم", teacher)] if teacher else [])

    def story(width):
        import branding
        from reportlab.lib.units import mm
        from reportlab.platypus import Spacer, Table, TableStyle
        para = branding.pdf_paragraph
        out = []

        def section(t):
            out.extend([Spacer(1, 5 * mm), para(t, "Amiri-Bold", 13.5, 2, ident.palette.primary), Spacer(1, 1.5 * mm)])

        def line(t):
            out.append(para(t, "Amiri", 11, 2, branding.INK, width))

        def none(t):
            out.append(para(t, "Amiri", 10.5, 2, branding.MUTED, width))

        at = data["attendance"]
        section("الحضور والغياب")
        if not at["days"]:
            none("لم يُسجَّل حضور في هذا الشهر.")
        else:
            t = at["totals"]
            line(f"أيام مسجّلة: {at['days']} · نسبة الحضور: {at['rate']}% · غياب: {t['a']} · غياب بعذر: {t['e']} · تأخر: {t['l']}")
            if at["rows"]:
                out.append(Spacer(1, 2 * mm))
                line("الطلاب الذين غابوا أو تأخروا (الأكثر أولًا):")
                rows = [["م", "اسم الطالب", "غائب", "بعذر", "متأخر", "نسبة الحضور"]] + [
                    [str(i), r["name"], str(r["a"]), str(r["e"]), str(r["l"]), f"{r['rate']}%"] for i, r in enumerate(at["rows"], 1)]
                out.append(_pdf_table(rows, [10 * mm, width - 10 * mm - 4 * 24 * mm, 24 * mm, 24 * mm, 24 * mm, 24 * mm], ident, 10.5))
            else:
                line("لا غياب ولا تأخر على أي طالب.")
        nt = data["notes"]
        section("الملاحظات السلوكية")
        if not nt["good"] and not nt["bad"]:
            none("لم تُسجَّل ملاحظات في هذا الشهر.")
        else:
            line(f"ملاحظات إيجابية: {nt['good']} · ملاحظات سلبية: {nt['bad']}")
            if nt["bad_rows"]:
                out.append(Spacer(1, 2 * mm))
                line(f"طلاب تكررت عليهم الملاحظات السلبية ({REPEAT_BAD} فأكثر):")
                from reportlab.lib.styles import ParagraphStyle
                from reportlab.lib.enums import TA_RIGHT
                from reportlab.platypus import Paragraph
                cell = ParagraphStyle("c", fontName="Amiri", fontSize=10, leading=14, alignment=TA_RIGHT)
                rows = [["م", "اسم الطالب", "سلبية", "إيجابية", "آخر ملاحظة سلبية"]] + [
                    [str(i), r["name"], str(r["bad"]), str(r["good"]), Paragraph(escape(branding.ar(r["last_bad"])), cell)] for i, r in enumerate(nt["bad_rows"], 1)]
                out.append(_pdf_table(rows, [10 * mm, 50 * mm, 18 * mm, 18 * mm, width - 96 * mm], ident, 10.5, first_wide=0))
            if nt["good_rows"]:
                out.append(Spacer(1, 2 * mm))
                line("الأكثر ملاحظات إيجابية: " + "، ".join(f"{r['name']} ({r['good']})" for r in nt["good_rows"]))
        section("الخطط العلاجية")
        if not data["plans"]:
            none("لا توجد خطط علاجية في هذا الشهر.")
        else:
            span = lambda p: (f"{full_date(date.fromisoformat(p['start']), calendar)} – {full_date(date.fromisoformat(p['end']), calendar)}"
                              if p["start"] and p["end"] else "—")
            rows = [["الخطة", "المادة", "الطلاب", "المهارات", "المدة"]] + [
                [p["title"], p["subject"] or "—", str(p["students"]), str(p["skills"]), span(p)] for p in data["plans"]]
            out.append(_pdf_table(rows, [width - 30 * mm - 2 * 18 * mm - 55 * mm, 30 * mm, 18 * mm, 18 * mm, 55 * mm], ident, 10.5))
        section("الاختبارات القصيرة بالجوال")
        if not data["quizzes"]:
            none("لم تُجرَ اختبارات قصيرة في هذا الشهر.")
        else:
            rows = [["الاختبار", "التاريخ", "الأسئلة", "الإجابات", "المتوسط"]] + [
                [q["title"], full_date(date.fromisoformat(q["day"]), calendar), str(q["questions"]), str(q["answers"]),
                 f"{q['avg']}%" if q["avg"] is not None else "—"] for q in data["quizzes"]]
            out.append(_pdf_table(rows, [width - 4 * 26 * mm, 26 * mm, 26 * mm, 26 * mm, 26 * mm], ident, 10.5))
        if data["honor"]:
            section("أوائل لوحة الشرف")
            places = ["الأول", "الثاني", "الثالث"]
            line(" · ".join(f"{places[r['rank'] - 1]}: {r['name']} ({r['total']} نقطة)" for r in data["honor"]))
        roles = ["معلم المادة", "مدير المدرسة"]
        t = Table([[para(r, "Amiri-Bold", 11, 1) for r in reversed(roles)],
                   [para("التوقيع: ..................", "Amiri", 10, 1) for _ in roles]], colWidths=[width / 2] * 2)
        t.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, -1), 5)]))
        out += [Spacer(1, 10 * mm), t]
        return out

    return _pdf(ident, story, landscape_=False)
