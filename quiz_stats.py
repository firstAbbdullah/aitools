"""تحليل الاختبارات القصيرة: what one quiz says about the class and about each student, the impact between a quiz
before teaching and one after, and the reports to print (PDF) or work on (Excel).

- The class: how many sent, the average, the highest and lowest, the median, how the marks spread, how many passed
  (half the marks or more); each question's share of right answers (easy, medium, hard) and, for multiple choice,
  how many picked each choice, so the wrong choice most picked shows the misconception; and the average by lesson.
- A student: their mark, each question right or wrong, their share by lesson, what they are strong and weak in.
- The impact: the same students in a quiz before and one after: each one's change, the class's average change, how
  many improved, and the normalized gain (how much of the room left to grow was gained).

The figures come from the attempt each student sent (the counted mark, best or last, is the one in the mark column).
Essays not marked yet count as zero in the shares and are flagged."""
import io
import statistics

import quizzes
from classes import ClassError, _pdf, _pdf_table, _xl_head, _xl_rows, _xlsx
from branding import Identity

PASS = 50        # percent
STRONG = 80      # a lesson the student got this share of or more
WEAK = 50        # below this share: needs support
EASY, HARD = 80, 40
BANDS = [(90, 100, "90–100"), (80, 89.99, "80–89"), (70, 79.99, "70–79"), (60, 69.99, "60–69"), (50, 59.99, "50–59"),
         (0, 49.99, "أقل من 50")]
NO_LESSON = "بدون درس محدد"


def _pct(a: float, b: float) -> float:
    return round(100 * a / b, 1) if b else 0.0


def _signed(x: float, unit: str = "") -> str:
    """+12.5% kept in this order inside Arabic text (a left-to-right run)."""
    return "\u202a" + (f"{x:+g}" if x else "0") + unit + "\u202c"


def _n(x: float) -> str:
    return f"{x:g}" if x != int(x) else str(int(x))


def level(share: float) -> str:
    return "سهل" if share >= EASY else "صعب" if share < HARD else "متوسط"


def _got(quiz: dict, q: dict, sub: dict) -> float:
    """The marks one student got on one question in the attempt they sent."""
    m = quizzes.mark_of(quiz, q["id"])
    a = sub["answers"].get(q["id"])
    if q["kind"] == "essay":
        return min(sub["essay"].get(q["id"], 0), m)
    return m if a is not None and a == q["answer"] else 0


def _done(quiz: dict) -> list[dict]:
    return [s for s in quiz["submissions"] if s["status"] == "done"]


def analyze(quiz: dict, names: dict | None = None) -> dict:
    """The class's figures for one quiz. `names`: submission id -> the roster name it is matched to."""
    subs = _done(quiz)
    top = quiz["max"]
    marks = [s["score"]["total"] for s in subs]
    shares = [_pct(m, top) for m in marks]
    out = {"title": quiz["title"], "mode": quiz["mode"], "max": top, "sent": len(subs),
           "waiting": sum(1 for s in subs if s["score"]["waiting"]), "questions": [], "lessons": [], "students": []}
    if subs:
        out.update(avg=round(statistics.mean(marks), 2), avg_pct=round(statistics.mean(shares), 1), high=max(marks),
                   low=min(marks), median=round(statistics.median(marks), 2),
                   passed=sum(1 for p in shares if p >= PASS), pass_pct=_pct(sum(1 for p in shares if p >= PASS), len(subs)),
                   spread=round(statistics.pstdev(shares), 1) if len(shares) > 1 else 0.0)
        out["bands"] = [{"label": lab, "count": sum(1 for p in shares if a <= p <= b)} for a, b, lab in BANDS]
    lessons: dict[str, list[float]] = {}
    for i, q in enumerate(quiz["questions"], 1):
        m = quizzes.mark_of(quiz, q["id"])
        got = [_got(quiz, q, s) for s in subs]
        right = sum(1 for g in got if g >= m)
        answered = sum(1 for s in subs if s["answers"].get(q["id"]) not in (None, ""))
        item = {"n": i, "id": q["id"], "kind": q["kind"], "text": q["text"], "mark": m, "lesson": q.get("lesson") or NO_LESSON,
                "share": _pct(sum(got), m * len(subs)) if subs else 0.0, "right": right, "blank": len(subs) - answered}
        item["level"] = level(item["share"])
        if q["kind"] == "mcq":
            counts = [0] * len(q["choices"])
            for s in subs:
                a = s["answers"].get(q["id"])
                if isinstance(a, int) and 0 <= a < len(counts):
                    counts[a] += 1
            item["choices"] = [{"text": c, "count": counts[k], "right": k == q["answer"]} for k, c in enumerate(q["choices"]) if c]
            wrong = [c for c in item["choices"] if not c["right"] and c["count"]]
            if wrong:
                w = max(wrong, key=lambda c: c["count"])
                item["trap"] = {"text": w["text"], "count": w["count"]}  # the misconception most picked
        elif q["kind"] == "tf":
            item["choices"] = [{"text": t, "count": sum(1 for s in subs if s["answers"].get(q["id"]) is v), "right": v == q["answer"]}
                               for t, v in (("صح", True), ("خطأ", False))]
        if subs:
            lessons.setdefault(item["lesson"], []).append((sum(got), m * len(subs)))
        out["questions"].append(item)
    out["lessons"] = [{"lesson": k, "share": _pct(sum(a for a, _ in v), sum(b for _, b in v)), "questions": len(v)}
                      for k, v in lessons.items()]
    out["lessons"].sort(key=lambda x: x["share"])
    names = names or {}
    ranked = sorted(subs, key=lambda s: -s["score"]["total"])
    for s in ranked:
        out["students"].append({"id": s["id"], "name": names.get(s["id"]) or s["name"], "typed": s["name"],
                                "total": s["score"]["total"], "pct": _pct(s["score"]["total"], top),
                                "waiting": s["score"]["waiting"], "seconds": s.get("seconds"), "leaves": s.get("leaves", 0)})
    return out


def student(quiz: dict, sub: dict, name: str | None = None) -> dict:
    """One student's quiz: each question, the share by lesson, strengths and what to work on."""
    rows, lessons = [], {}
    for i, q in enumerate(quiz["questions"], 1):
        m = quizzes.mark_of(quiz, q["id"])
        g = _got(quiz, q, sub)
        a = sub["answers"].get(q["id"])
        mine = ("—" if a is None else ("صح" if a else "خطأ") if q["kind"] == "tf" else
                q["choices"][a] if q["kind"] == "mcq" and isinstance(a, int) and a < len(q["choices"]) else str(a))
        right = (q["choices"][q["answer"]] if q["kind"] == "mcq" else ("صح" if q["answer"] else "خطأ") if q["kind"] == "tf"
                 else (q.get("answer") or ""))
        state = "pending" if q["kind"] == "essay" and a and q["id"] not in sub["essay"] else \
            "right" if g >= m else "part" if g > 0 else "wrong"
        rows.append({"n": i, "text": q["text"], "kind": q["kind"], "mark": m, "got": g, "mine": mine, "right": right,
                     "state": state, "lesson": q.get("lesson") or NO_LESSON})
        lessons.setdefault(q.get("lesson") or NO_LESSON, [0.0, 0.0])
        lessons[q.get("lesson") or NO_LESSON][0] += g
        lessons[q.get("lesson") or NO_LESSON][1] += m
    by = [{"lesson": k, "share": _pct(a, b)} for k, (a, b) in lessons.items()]
    total = sum(r["got"] for r in rows)  # the attempt shown question by question
    return {"name": name or sub["name"], "total": total, "max": quiz["max"],
            "pct": _pct(total, quiz["max"]), "waiting": sum(1 for r in rows if r["state"] == "pending"), "questions": rows,
            "lessons": by, "strong": [x["lesson"] for x in by if x["share"] >= STRONG and x["lesson"] != NO_LESSON],
            "weak": [x["lesson"] for x in by if x["share"] < WEAK and x["lesson"] != NO_LESSON],
            "wrong": [r["n"] for r in rows if r["state"] == "wrong"]}


def impact(pre: dict, post: dict, pre_ids: dict, post_ids: dict, roster: list[dict]) -> dict:
    """قياس الأثر: the students who sent both quizzes (matched to the class list), before and after."""
    def by_student(quiz, ids):
        out = {}
        for s in _done(quiz):
            sid = ids.get(s["id"])
            if sid:
                out[sid] = _pct(s["score"]["total"], quiz["max"])
        return out
    a, b = by_student(pre, pre_ids), by_student(post, post_ids)
    name = {s["id"]: s["name"] for s in roster}
    rows = []
    for sid in [s["id"] for s in roster if s["id"] in a and s["id"] in b]:
        x, y = a[sid], b[sid]
        gain = round((y - x) / (100 - x), 2) if x < 100 else None
        rows.append({"id": sid, "name": name[sid], "pre": x, "post": y, "change": round(y - x, 1), "gain": gain})
    out = {"pre": pre["title"], "post": post["title"], "rows": rows, "both": len(rows),
           "only_pre": sum(1 for k in a if k not in b), "only_post": sum(1 for k in b if k not in a),
           "unmatched": sum(1 for s in _done(pre) if not pre_ids.get(s["id"])) + sum(1 for s in _done(post) if not post_ids.get(s["id"]))}
    if rows:
        x = statistics.mean(r["pre"] for r in rows)
        y = statistics.mean(r["post"] for r in rows)
        out.update(pre_avg=round(x, 1), post_avg=round(y, 1), change=round(y - x, 1),
                   gain=round((y - x) / (100 - x), 2) if x < 100 else None,
                   improved=sum(1 for r in rows if r["change"] > 0), same=sum(1 for r in rows if r["change"] == 0),
                   declined=sum(1 for r in rows if r["change"] < 0),
                   pre_pass=sum(1 for r in rows if r["pre"] >= PASS), post_pass=sum(1 for r in rows if r["post"] >= PASS))
        out["verdict"] = verdict(out)
    rows.sort(key=lambda r: -r["change"])
    return out


def verdict(d: dict) -> str:
    """A plain sentence on the impact, by the normalized gain (Hake: high 0.7+, medium 0.3+, low below)."""
    g = d.get("gain")
    if d["change"] <= 0:
        return "لم يتحسن متوسط الصف بين الاختبارين؛ يحتاج الدرس مراجعة أو أسلوبًا آخر."
    if g is None:
        return "تحسّن متوسط الصف."
    if g >= 0.7:
        return "أثر مرتفع: تحسّن الصف تحسنًا كبيرًا بعد التدريس."
    if g >= 0.3:
        return "أثر متوسط: تحسّن واضح في مستوى الصف."
    return "أثر منخفض: تحسّن محدود؛ قد يحتاج الدرس دعمًا إضافيًا."


# ---------------------------------------------------------------- the reports

def _bars(rows: list[tuple[str, float]], width: float, ident: Identity, top: float = 100):
    """A plain horizontal bar chart drawn in the PDF: a label on the right, the bar, the value at its end."""
    import branding
    from reportlab.graphics.shapes import Drawing, Rect, String
    from reportlab.lib import colors
    h_row, label_w = 16, 70
    d = Drawing(width, h_row * len(rows) + 4)
    bar_w = width - label_w - 36
    for i, (label, v) in enumerate(rows):
        y = d.height - (i + 1) * h_row
        d.add(String(width, y + 4, branding.ar(label), fontName="Amiri", fontSize=9.5, textAnchor="end",
                     fillColor=colors.HexColor("#" + branding.INK)))
        x0 = width - label_w
        d.add(Rect(x0 - bar_w, y + 3, bar_w, 9, fillColor=colors.HexColor("#" + ident.palette.soft), strokeColor=None))
        w = bar_w * (v / top if top else 0)
        if w > 0:
            d.add(Rect(x0 - w, y + 3, w, 9, fillColor=colors.HexColor("#" + ident.palette.primary), strokeColor=None, rx=2, ry=2))
        d.add(String(x0 - bar_w - 4, y + 4, _n(round(v, 1)), fontName="Amiri", fontSize=9.5, textAnchor="end",
                     fillColor=colors.HexColor("#" + branding.INK)))
    return d


def _tiles(items: list[tuple[str, str]], width: float, ident: Identity):
    import branding
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle
    para = branding.pdf_paragraph
    cells = [[para(v, "Amiri-Bold", 15, 1, ident.palette.primary), para(k, "Amiri", 9.5, 1, branding.MUTED)] for k, v in items]
    t = Table([[c for c in reversed(cells)]], colWidths=[width / len(items)] * len(items))
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#" + branding.GRID)),
                           ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#" + branding.GRID)),
                           ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#" + ident.palette.stripe)),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 5)]))
    return t


def _cell(text: str, size: float = 9.5):
    import branding
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph
    import mathtext
    from xml.sax.saxutils import escape  # a student's name or answer is plain text, never markup
    return Paragraph(escape(branding.ar(mathtext.plain(text))), ParagraphStyle("c", fontName="Amiri", fontSize=size, leading=size * 1.4,
                                                                       alignment=TA_RIGHT))


def class_pdf(ident: Identity, grade: str, teacher: str, a: dict) -> bytes:
    ident.title = ident.title or "تحليل نتائج اختبار"
    ident.extra = [("الصف", grade), ("الاختبار", a["title"]), ("الدرجة العظمى", _n(a["max"])),
                   ("عدد من سلّموا", str(a["sent"]))] + ([("المعلم", teacher)] if teacher else [])

    def story(width):
        import branding
        from reportlab.lib.units import mm
        from reportlab.platypus import Spacer
        para = branding.pdf_paragraph
        out = []

        def section(t):
            out.extend([Spacer(1, 5 * mm), para(t, "Amiri-Bold", 13.5, 2, ident.palette.primary), Spacer(1, 1.5 * mm)])

        if not a["sent"]:
            out.append(para("لم يسلّم أحد هذا الاختبار بعد.", "Amiri", 11, 2, branding.MUTED, width))
            return out
        out.append(_tiles([("المتوسط", f"{_n(a['avg'])} من {_n(a['max'])}"), ("النسبة", f"{_n(a['avg_pct'])}%"),
                           ("أعلى درجة", _n(a["high"])), ("أدنى درجة", _n(a["low"])),
                           ("نسبة النجاح", f"{_n(a['pass_pct'])}%")], width, ident))
        if a["waiting"]:
            out.append(para(f"تنبيه: {a['waiting']} من الطلاب لديهم إجابات مقالية لم تُصحح بعد، وتُحسب صفرًا حتى تصحيحها.",
                            "Amiri", 10, 2, branding.MUTED, width))
        section("توزيع الدرجات (عدد الطلاب في كل فئة نسبة)")
        out.append(_bars([(b["label"], b["count"]) for b in a["bands"]], width * 0.7, ident, max(b["count"] for b in a["bands"]) or 1))
        if len(a["lessons"]) > 1 or (a["lessons"] and a["lessons"][0]["lesson"] != NO_LESSON):
            section("مستوى الصف في كل درس (نسبة الإجابات الصحيحة)")
            out.append(_bars([(x["lesson"][:28], x["share"]) for x in a["lessons"]], width * 0.85, ident))
        section("تحليل الأسئلة")
        rows = [["م", "السؤال", "الدرس", "الدرجة", "نسبة الصحيح", "المستوى", "الخيار الخاطئ الأكثر"]]
        for q in a["questions"]:
            trap = f"{q['trap']['text']} ({q['trap']['count']})" if q.get("trap") else "—"
            rows.append([str(q["n"]), _cell(q["text"]), _cell(q["lesson"], 9), _n(q["mark"]), f"{_n(q['share'])}%", q["level"],
                         _cell(trap, 9)])
        out.append(_pdf_table(rows, [8 * mm, width - 8 * mm - 32 * mm - 14 * mm - 22 * mm - 16 * mm - 34 * mm, 32 * mm, 14 * mm,
                                     22 * mm, 16 * mm, 34 * mm], ident, 9.5, first_wide=0))
        section("نتائج الطلاب (الأعلى أولًا)")
        rows = [["م", "اسم الطالب", "الدرجة", "النسبة", "الحالة"]] + [
            [str(i), s["name"], _n(s["total"]), f"{_n(s['pct'])}%",
             "ينتظر تصحيح المقالي" if s["waiting"] else "ناجح" if s["pct"] >= PASS else "يحتاج دعمًا"]
            for i, s in enumerate(a["students"], 1)]
        out.append(_pdf_table(rows, [10 * mm, width - 10 * mm - 3 * 26 * mm - 34 * mm, 26 * mm, 26 * mm, 34 * mm], ident, 10))
        hard = [q for q in a["questions"] if q["level"] == "صعب"]
        weak = [x["lesson"] for x in a["lessons"] if x["share"] < WEAK and x["lesson"] != NO_LESSON]
        section("توصيات")
        tips = []
        if hard:
            tips.append("إعادة شرح أفكار الأسئلة الصعبة: " + "، ".join(str(q["n"]) for q in hard) + ".")
        if weak:
            tips.append("مراجعة الدروس التي قلّ فيها مستوى الصف: " + "، ".join(weak) + ".")
        low = [s["name"] for s in a["students"] if s["pct"] < PASS and not s["waiting"]]
        if low:
            tips.append(f"خطة علاجية للطلاب دون {PASS}%: " + "، ".join(low[:12]) + ("…" if len(low) > 12 else "") + ".")
        if not tips:
            tips.append("مستوى الصف جيد في هذا الاختبار.")
        for t in tips:
            out.append(para("• " + t, "Amiri", 11, 2, branding.INK, width))
        return out

    return _pdf(ident, story, landscape_=False)


def students_pdf(ident: Identity, grade: str, teacher: str, title: str, items: list[dict]) -> bytes:
    """A page per student: the mark, the lessons, and each question."""
    if not items:
        raise ClassError("اختر طالبًا واحدًا على الأقل.")
    ident.title = ident.title or "تقرير الطالب في اختبار"
    ident.extra = [("الصف", grade), ("الاختبار", title)] + ([("المعلم", teacher)] if teacher else [])

    def story(width):
        import branding
        from reportlab.lib.units import mm
        from reportlab.platypus import PageBreak, Spacer
        para = branding.pdf_paragraph
        out = []
        for k, s in enumerate(items):
            if k:
                out.append(PageBreak())
            out.append(para(s["name"], "Amiri-Bold", 15, 2, ident.palette.primary, width))
            out.append(Spacer(1, 2 * mm))
            out.append(_tiles([("الدرجة", f"{_n(s['total'])} من {_n(s['max'])}"), ("النسبة", f"{_n(s['pct'])}%"),
                               ("أسئلة خاطئة", str(len(s["wrong"])))], width, ident))
            if s["waiting"]:
                out.append(para("إجابات مقالية لم تُصحح بعد.", "Amiri", 10, 2, branding.MUTED, width))
            if s["strong"]:
                out.append(para("نقاط القوة: " + "، ".join(s["strong"]), "Amiri", 11, 2, branding.INK, width))
            if s["weak"]:
                out.append(para("يحتاج دعمًا في: " + "، ".join(s["weak"]), "Amiri", 11, 2, branding.INK, width))
            if len(s["lessons"]) > 1 or (s["lessons"] and s["lessons"][0]["lesson"] != NO_LESSON):
                out.append(Spacer(1, 3 * mm))
                out.append(_bars([(x["lesson"][:28], x["share"]) for x in s["lessons"]], width * 0.85, ident))
            out.append(Spacer(1, 3 * mm))
            mark = {"right": "صحيحة", "wrong": "خاطئة", "part": "جزئية", "pending": "للتصحيح"}
            rows = [["م", "السؤال", "إجابته", "الصحيحة", "الدرجة", "الحكم"]] + [
                [str(r["n"]), _cell(r["text"], 9), _cell(r["mine"][:120], 9), _cell(r["right"][:80], 9),
                 f"{_n(r['got'])} / {_n(r['mark'])}", mark[r["state"]]] for r in s["questions"]]
            out.append(_pdf_table(rows, [8 * mm, width - 8 * mm - 40 * mm - 34 * mm - 18 * mm - 18 * mm, 40 * mm, 34 * mm,
                                         18 * mm, 18 * mm], ident, 9.5, first_wide=0))
        return out

    return _pdf(ident, story, landscape_=False)


def impact_pdf(ident: Identity, grade: str, teacher: str, d: dict) -> bytes:
    ident.title = ident.title or "تقرير قياس الأثر"
    ident.extra = [("الصف", grade), ("الاختبار القبلي", d["pre"]), ("الاختبار البعدي", d["post"]),
                   ("الطلاب في الاختبارين", str(d["both"]))] + ([("المعلم", teacher)] if teacher else [])

    def story(width):
        import branding
        from reportlab.lib.units import mm
        from reportlab.platypus import Spacer
        para = branding.pdf_paragraph
        out = []
        if not d["rows"]:
            out.append(para("لا يوجد طلاب حلّوا الاختبارين وارتبطوا بكشف الصف.", "Amiri", 11, 2, branding.MUTED, width))
            return out
        out.append(_tiles([("متوسط القبلي", f"{_n(d['pre_avg'])}%"), ("متوسط البعدي", f"{_n(d['post_avg'])}%"),
                           ("التغير", _signed(d["change"], "%")), ("الكسب المعدّل", _n(d["gain"]) if d["gain"] is not None else "—"),
                           ("تحسّن", f"{d['improved']} من {d['both']}")], width, ident))
        out.append(Spacer(1, 3 * mm))
        out.append(para(d["verdict"], "Amiri-Bold", 12, 2, branding.INK, width))
        out.append(para(f"الناجحون ({PASS}% فأكثر): {d['pre_pass']} قبل التدريس، و{d['post_pass']} بعده. "
                        f"تحسّن {d['improved']}، وثبت {d['same']}، وتراجع {d['declined']}.", "Amiri", 10.5, 2, branding.INK, width))
        out.append(para("الكسب المعدّل = (البعدي − القبلي) ÷ (100 − القبلي): نسبة ما تحقق من التحسن الممكن.", "Amiri", 9.5, 2,
                        branding.MUTED, width))
        out.append(Spacer(1, 4 * mm))
        rows = [["م", "اسم الطالب", "القبلي", "البعدي", "التغير", "الكسب المعدّل"]] + [
            [str(i), r["name"], f"{_n(r['pre'])}%", f"{_n(r['post'])}%", _signed(r["change"]), _n(r["gain"]) if r["gain"] is not None else "—"]
            for i, r in enumerate(d["rows"], 1)]
        out.append(_pdf_table(rows, [10 * mm, width - 10 * mm - 4 * 24 * mm, 24 * mm, 24 * mm, 24 * mm, 24 * mm], ident, 10))
        return out

    return _pdf(ident, story, landscape_=False)


def class_xlsx(ident: Identity, grade: str, quiz: dict, a: dict, names: dict) -> bytes:
    """Three sheets: each student's marks question by question, each question's figures, the summary."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "الطلاب"
    ws.sheet_view.rightToLeft = True
    qs = quiz["questions"]
    ident.title = f"نتائج {a['title']}"
    ident.extra = [("الصف", grade)]
    header = ["م", "اسم الطالب", "الدرجة", "النسبة"] + [f"س{i}" for i in range(1, len(qs) + 1)]
    row = _xl_head(ws, len(header), ident, header, [5, 30, 10, 10] + [7] * len(qs))
    subs = {s["id"]: s for s in _done(quiz)}
    _xl_rows(ws, row + 1, [[i, s["name"], s["total"], s["pct"] / 100] + [_got(quiz, q, subs[s["id"]]) for q in qs]
                           for i, s in enumerate(a["students"], 1)])
    for r in range(row + 1, row + 1 + len(a["students"])):
        ws.cell(r, 4).number_format = "0%"
    ws2 = wb.create_sheet("الأسئلة")
    ws2.sheet_view.rightToLeft = True
    h2 = ["م", "السؤال", "الدرس", "الدرجة", "نسبة الصحيح", "المستوى", "أجابوا صحيحًا", "تركوه", "الخيار الخاطئ الأكثر"]
    r2 = _xl_head(ws2, len(h2), ident, h2, [5, 50, 22, 8, 12, 10, 12, 8, 28])
    import mathtext
    _xl_rows(ws2, r2 + 1, [[q["n"], mathtext.plain(q["text"]), q["lesson"], q["mark"], q["share"] / 100, q["level"], q["right"],
                            q["blank"], f"{q['trap']['text']} ({q['trap']['count']})" if q.get("trap") else ""] for q in a["questions"]])
    for r in range(r2 + 1, r2 + 1 + len(a["questions"])):
        ws2.cell(r, 5).number_format = "0%"
    if a["sent"]:
        ws3 = wb.create_sheet("الملخص")
        ws3.sheet_view.rightToLeft = True
        r3 = _xl_head(ws3, 2, ident, ["البيان", "القيمة"], [30, 16])
        _xl_rows(ws3, r3 + 1, [["عدد من سلّموا", a["sent"]], ["الدرجة العظمى", a["max"]], ["المتوسط", a["avg"]],
                               ["نسبة المتوسط", f"{a['avg_pct']}%"], ["أعلى درجة", a["high"]], ["أدنى درجة", a["low"]],
                               ["الوسيط", a["median"]], ["نسبة النجاح", f"{a['pass_pct']}%"]], name_cols=1)
    return _xlsx(wb, ident, "تحليل نتائج اختبار")


def impact_xlsx(ident: Identity, grade: str, d: dict) -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "قياس الأثر"
    ws.sheet_view.rightToLeft = True
    ident.title = "قياس الأثر"
    ident.extra = [("الصف", grade), ("القبلي", d["pre"]), ("البعدي", d["post"])]
    header = ["م", "اسم الطالب", "القبلي %", "البعدي %", "التغير", "الكسب المعدّل"]
    row = _xl_head(ws, len(header), ident, header, [5, 30, 12, 12, 10, 14])
    _xl_rows(ws, row + 1, [[i, r["name"], r["pre"], r["post"], r["change"], r["gain"] if r["gain"] is not None else ""]
                           for i, r in enumerate(d["rows"], 1)])
    return _xlsx(wb, ident, "قياس الأثر")
