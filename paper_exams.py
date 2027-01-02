"""تحليل الاختبار الورقي: after marking a paper exam, the teacher types each student's mark in each question; the class's
analysis (each question's average, the bands, who is below the pass mark) and its PDF and Excel. Kept per grade in
class_docs under «paper_exams»."""
import re
import secrets
import statistics
from datetime import date

from branding import Identity
from classes import ClassError, _pdf, _pdf_table, _xl_head, _xl_rows, _xlsx, text
from quiz_stats import _bars, _cell, _n, _pct, _tiles

MAX_EXAMS = 40
MAX_QUESTIONS = 30
MAX_MARK = 1000
KINDS = {"mcq": "اختيار", "tf": "صح وخطأ", "essay": "مقالي", "other": ""}
ORDINALS = ["الأول", "الثاني", "الثالث", "الرابع", "الخامس", "السادس", "السابع", "الثامن", "التاسع", "العاشر"]


def q_name(i: int) -> str:
    return f"السؤال {ORDINALS[i]}" if i < len(ORDINALS) else f"السؤال {i + 1}"


def _id(v, prefix: str = "") -> str:
    return v if isinstance(v, str) and re.fullmatch(r"[a-z0-9]{4,16}", v) else prefix + secrets.token_hex(4)


def _num(v, top: float):
    """A mark as a number from 0 to the question's marks (halves allowed); None when left empty or not a number."""
    if isinstance(v, bool) or v in (None, ""):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x != x or x < 0:
        return None
    return round(min(x, top) * 2) / 2


def clean_exam(e: dict, roster: list[dict]) -> dict:
    e = e if isinstance(e, dict) else {}
    qs, seen = [], set()
    for i, q in enumerate(e.get("questions") if isinstance(e.get("questions"), list) else []):
        if len(qs) >= MAX_QUESTIONS:
            break
        q = q if isinstance(q, dict) else {}
        top = _num(q.get("max"), MAX_MARK)
        if not top:
            continue
        qid = _id(q.get("id"), "q")
        while qid in seen:
            qid = "q" + secrets.token_hex(4)
        seen.add(qid)
        qs.append({"id": qid, "name": text(q.get("name"), 40) or q_name(len(qs)),
                   "kind": q.get("kind") if q.get("kind") in KINDS else "other", "max": top})
    ids = {s["id"] for s in roster}
    tops = {q["id"]: q["max"] for q in qs}
    marks = {}
    raw = e.get("marks") if isinstance(e.get("marks"), dict) else {}
    for sid, row in raw.items():
        if sid in ids and isinstance(row, dict):
            got = {qid: x for qid, v in row.items() if qid in tops and (x := _num(v, tops[qid])) is not None}
            if got:
                marks[sid] = got
    absent = sorted({s for s in (e.get("absent") if isinstance(e.get("absent"), list) else []) if s in ids})
    for sid in absent:
        marks.pop(sid, None)
    try:
        day = date.fromisoformat(str(e.get("date") or "")).isoformat()
    except ValueError:
        day = date.today().isoformat()
    pass_pct = e.get("pass")
    pass_pct = int(pass_pct) if isinstance(pass_pct, (int, float)) and not isinstance(pass_pct, bool) and 1 <= pass_pct <= 100 else 50
    return {"id": _id(e.get("id")), "title": text(e.get("title"), 80) or "اختبار", "date": day, "pass": pass_pct,
            "source": text(e.get("source"), 80), "questions": qs, "marks": marks, "absent": absent}


def exams(data, roster: list[dict]) -> list[dict]:
    return [clean_exam(e, roster) for e in (data if isinstance(data, list) else [])[:MAX_EXAMS] if isinstance(e, dict)]


def save(doc: list[dict], exam: dict, roster: list[dict]) -> tuple[list[dict], dict]:
    exam = clean_exam(exam, roster)
    if not exam["questions"]:
        raise ClassError("أضف سؤالًا واحدًا على الأقل ودرجته.")
    for i, e in enumerate(doc):
        if e["id"] == exam["id"]:
            doc[i] = exam
            return doc, exam
    if len(doc) >= MAX_EXAMS:
        raise ClassError(f"وصلت إلى الحد ({MAX_EXAMS} اختبارًا في الصف)؛ احذف اختبارًا قديمًا.")
    return doc + [exam], exam


def bands(pass_pct: int) -> list[tuple[float, float, str]]:
    """The grades a mark falls in: fixed ones above 65%, and «مقبول» from the pass mark; below it «دون النجاح»."""
    out = [(90, 100, "ممتاز (90% فأكثر)"), (80, 89.99, "جيد جدًا (80 إلى 89%)"), (65, 79.99, "جيد (65 إلى 79%)")]
    if pass_pct < 65:
        out.append((pass_pct, 64.99, f"مقبول ({pass_pct} إلى 64%)"))
    out = [(max(a, pass_pct), b, lab) for a, b, lab in out if b >= pass_pct]
    return out + [(0, pass_pct - 0.01, "دون النجاح")]


def analyze(exam: dict, roster: list[dict]) -> dict:
    """The class's figures. A student counts once all the questions have a mark; the others are «ناقص»."""
    qs, top = exam["questions"], sum(q["max"] for q in exam["questions"])
    absent = set(exam["absent"])
    rows, missing = [], []
    for s in roster:
        if s["id"] in absent:
            continue
        got = exam["marks"].get(s["id"], {})
        if not got:
            continue
        if len(got) < len(qs):
            missing.append({"id": s["id"], "name": s["name"], "left": len(qs) - len(got)})
            continue
        total = sum(got.values())
        rows.append({"id": s["id"], "name": s["name"], "total": total, "pct": _pct(total, top), "marks": got})
    out = {"title": exam["title"], "date": exam["date"], "max": top, "pass": exam["pass"], "sat": len(rows),
           "absent": [s["name"] for s in roster if s["id"] in absent], "missing": missing,
           "not_marked": [s["name"] for s in roster if s["id"] not in absent and not exam["marks"].get(s["id"])],
           "questions": [], "students": sorted(rows, key=lambda r: -r["total"]), "bands": []}
    for i, q in enumerate(qs):
        share = _pct(sum(r["marks"][q["id"]] for r in rows), q["max"] * len(rows)) if rows else 0.0
        out["questions"].append({"n": i + 1, "id": q["id"], "name": q["name"], "kind": KINDS[q["kind"]], "max": q["max"], "share": share})
    if rows:
        marks = [r["total"] for r in rows]
        passed = sum(1 for r in rows if r["pct"] >= exam["pass"])
        out.update(avg=round(statistics.mean(marks), 2), avg_pct=round(statistics.mean(r["pct"] for r in rows), 1),
                   high=max(marks), low=min(marks), passed=passed, pass_pct=_pct(passed, len(rows)))
        out["bands"] = [{"label": lab, "count": sum(1 for r in rows if a <= r["pct"] <= b), "fail": a == 0}
                        for a, b, lab in bands(exam["pass"])]
        if len(qs) > 1:
            weak = min(out["questions"], key=lambda q: q["share"])
            if weak["share"] < max(q["share"] for q in out["questions"]):
                out["weakest"] = weak["n"]
    out["below"] = [{"id": r["id"], "name": r["name"], "total": r["total"]} for r in sorted(rows, key=lambda r: r["total"]) if r["pct"] < exam["pass"]]
    return out


def _qlabel(q: dict) -> str:
    return q["name"] + (f" ({q['kind']})" if q["kind"] else "")


def class_pdf(ident: Identity, grade: str, teacher: str, a: dict) -> bytes:
    ident.title = ident.title or "تحليل نتائج اختبار"
    ident.extra = [("الصف", grade), ("الاختبار", a["title"]), ("التاريخ", a["date"]), ("الدرجة العظمى", _n(a["max"])),
                   ("عدد من اختبروا", str(a["sat"]))] + ([("المعلم", teacher)] if teacher else [])

    def story(width):
        import branding
        from reportlab.lib.units import mm
        from reportlab.platypus import Spacer
        para = branding.pdf_paragraph
        out = []

        def section(t):
            out.extend([Spacer(1, 5 * mm), para(t, "Amiri-Bold", 13.5, 2, ident.palette.primary), Spacer(1, 1.5 * mm)])

        if not a["sat"]:
            out.append(para("ما فيه طالب مكتملة درجاته في هذا الاختبار.", "Amiri", 11, 2, branding.MUTED, width))
            return out
        out.append(_tiles([("متوسط الصف", f"{_n(a['avg'])} من {_n(a['max'])}"), ("نجحوا", f"{a['passed']} من {a['sat']}"),
                           ("نسبة النجاح", f"{_n(a['pass_pct'])}%"), ("أعلى درجة", _n(a["high"])), ("أقل درجة", _n(a["low"]))], width, ident))
        notes = []
        if a["absent"]:
            notes.append("الغائبون: " + "، ".join(a["absent"]) + ".")
        if a["missing"]:
            notes.append("درجاتهم ناقصة ولم تدخل في التحليل: " + "، ".join(m["name"] for m in a["missing"]) + ".")
        for t in notes:
            out.append(para(t, "Amiri", 10, 2, branding.MUTED, width))
        section("متوسط كل سؤال (نسبة الدرجة اللي حصلها الصف)")
        out.append(_bars([(q["name"][:16], q["share"]) for q in a["questions"]], width * 0.85, ident))
        section(f"توزيع الطلاب (درجة النجاح {a['pass']}%)")
        rows = [["التقدير", "عدد الطلاب"]] + [[b["label"], str(b["count"])] for b in a["bands"]]
        out.append(_pdf_table(rows, [width * 0.5, width * 0.2], ident, 10.5))
        section("نتائج الطلاب (الأعلى أولًا)")
        head = ["م", "اسم الطالب"] + [f"س{q['n']}" for q in a["questions"]] + ["المجموع", "النسبة"]
        body = [[str(i), _cell(s["name"])] + [_n(s["marks"][q["id"]]) for q in a["questions"]] + [_n(s["total"]), f"{_n(s['pct'])}%"]
                for i, s in enumerate(a["students"], 1)]
        nq = len(a["questions"])
        qw = min(14 * mm, (width - 10 * mm - 45 * mm - 2 * 18 * mm) / max(nq, 1))
        out.append(_pdf_table([head] + body, [10 * mm, width - 10 * mm - nq * qw - 2 * 18 * mm] + [qw] * nq + [18 * mm, 18 * mm], ident, 9.5))
        section("توصيات")
        tips = []
        if a.get("weakest"):
            q = a["questions"][a["weakest"] - 1]
            tips.append(f"إعادة شرح فكرة {q['name']}: متوسط الصف فيه {_n(q['share'])}%.")
        if a["below"]:
            names = [b["name"] for b in a["below"]]
            tips.append(f"خطة علاجية للطلاب دون درجة النجاح: " + "، ".join(names[:12]) + ("…" if len(names) > 12 else "") + ".")
        if not tips:
            tips.append("مستوى الصف جيد في هذا الاختبار.")
        for t in tips:
            out.append(para("• " + t, "Amiri", 11, 2, branding.INK, width))
        return out

    return _pdf(ident, story, landscape_=False)


def class_xlsx(ident: Identity, grade: str, a: dict) -> bytes:
    """Two sheets: each student's marks question by question, and each question's average with the summary."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "الطلاب"
    ws.sheet_view.rightToLeft = True
    ident.title = f"نتائج {a['title']}"
    ident.extra = [("الصف", grade), ("التاريخ", a["date"])]
    qs = a["questions"]
    header = ["م", "اسم الطالب"] + [f"{q['name']} (من {_n(q['max'])})" for q in qs] + ["المجموع", "النسبة", "الحالة"]
    row = _xl_head(ws, len(header), ident, header, [5, 30] + [12] * len(qs) + [10, 10, 14])
    _xl_rows(ws, row + 1, [[i, s["name"]] + [s["marks"][q["id"]] for q in qs] + [s["total"], s["pct"] / 100,
                                                                                  "ناجح" if s["pct"] >= a["pass"] else "دون النجاح"]
                           for i, s in enumerate(a["students"], 1)])
    for r in range(row + 1, row + 1 + len(a["students"])):
        ws.cell(r, len(qs) + 4).number_format = "0%"
    ws2 = wb.create_sheet("الأسئلة والملخص")
    ws2.sheet_view.rightToLeft = True
    r2 = _xl_head(ws2, 3, ident, ["البيان", "الدرجة", "المتوسط"], [30, 10, 12])
    rows = [[_qlabel(q), q["max"], q["share"] / 100] for q in qs]
    if a["sat"]:
        rows += [["عدد من اختبروا", "", a["sat"]], ["متوسط الصف", a["max"], a["avg"]], ["نجحوا", "", a["passed"]],
                 ["نسبة النجاح", "", a["pass_pct"] / 100], ["أعلى درجة", "", a["high"]], ["أقل درجة", "", a["low"]]]
    _xl_rows(ws2, r2 + 1, rows, name_cols=1)
    for r in range(r2 + 1, r2 + 1 + len(qs)):
        ws2.cell(r, 3).number_format = "0%"
    if a["sat"]:
        ws2.cell(r2 + len(qs) + 4, 3).number_format = "0%"
    return _xlsx(wb, ident, "تحليل نتائج اختبار")
