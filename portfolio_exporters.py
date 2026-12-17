"""The files of «مُعدّ ملف الإنجاز»: every output of the wizard as PDF (ReportLab, from scratch) and DOCX
(python-docx, right-to-left), one combined PDF / DOCX, and a ZIP.

Each output is first described as a list of neutral blocks (heading, paragraph, table, card, image...), built
from the data the existing tools return and cleaned with their own sanitizers. The same blocks are then drawn
by the PDF writer and by the DOCX writer, so both formats always say the same thing. Evidence PDFs are merged
into the PDF with PyMuPDF (which also draws their thumbnails). The colours come from the logo (branding).
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, timedelta

import analyzer
import branding
import class_activities
import curriculum_planner
import lesson_builder
import portfolio
import portfolio_evidence as ev
import portfolio_forms
import tempfiles

IMAGE_MAX_SIDE = 1400        # evidence drawn at ~200 dpi over the page width: plenty for print, small files
THUMB_ZOOM = 1.4
DAY_NAMES = curriculum_planner.DAYS
SECTIONS = [  # key, title (in the order of the combined file)
    ("portfolio", "ملف الإنجاز"),
    ("schedule", "الجدول الدراسي"),
    ("curriculum", "خطة توزيع المنهج"),
    ("lesson", "إعداد الدرس"),
    ("activities", "أنشطة الصف"),
    ("questions", "أسئلة الاختبار"),
    ("remedial", "الخطط العلاجية"),
]
TITLES = dict(SECTIONS)
FILE_NAMES = {"portfolio": "ملف-الإنجاز", "schedule": "الجدول-الدراسي", "curriculum": "توزيع-المنهج",
              "lesson": "إعداد-الدرس", "activities": "أنشطة-الصف", "questions": "أسئلة-الاختبار",
              "remedial": "الخطط-العلاجية", "all": "ملف-الإنجاز-الكامل"}
MEDIA = {"pdf": "application/pdf",
         "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "zip": "application/zip"}


class ExportError(ValueError):
    pass


# ---------------------------------------------------------------- the neutral document

@dataclass
class Section:
    key: str
    title: str
    blocks: list = field(default_factory=list)
    attachments: list = field(default_factory=list)  # (title, pdf bytes): appended whole after the document

    def h(self, text, level=2):
        self.blocks.append(("h", level, str(text)))

    def p(self, text, muted=False):
        if str(text or "").strip():
            self.blocks.append(("p", str(text), muted))

    def kv(self, pairs):
        pairs = [(k, str(v)) for k, v in pairs if str(v or "").strip()]
        if pairs:
            self.blocks.append(("kv", pairs))

    def table(self, header, rows, widths=None):
        if rows:
            self.blocks.append(("table", [str(x) for x in header], [[str(c or "") for c in r] for r in rows], widths))

    def items(self, items, numbered=False):
        items = [str(i) for i in items if str(i or "").strip()]
        if items:
            self.blocks.append(("list", items, numbered))

    def card(self, title, lines):
        self.blocks.append(("card", str(title), [str(x) for x in lines if str(x or "").strip()]))

    def image(self, data: bytes, caption: str = "", max_h_mm: float = 110):
        self.blocks.append(("image", data, caption, max_h_mm))


@dataclass
class Package:
    """What one output holds: the identity, a cover (or a simple heading) and its sections."""
    title: str
    ident: branding.Identity
    cover: dict | None
    sections: list
    key: str


MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


def arabic_date(d: date) -> str:
    """17 ديسمبر 2026: words between the numbers keep their order in right-to-left text."""
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def _plain(text, limit=4000) -> str:
    return re.sub(r"[ \t]+", " ", str(text if text is not None else "")).strip()[:limit]


# ---------------------------------------------------------------- identity: colours from the logo

def brand(logo: bytes | None, title: str, organization: str, author: str) -> branding.Identity:
    """The identity of the generated files. The palette is the logo's dominant colours (Pillow: shrunk,
    quantized, transparent / white / black / grey pixels ignored), darkened until white text on the primary
    and the accent on white reach WCAG contrast; no logo or no clear colour: the platform's colours."""
    ident = branding.Identity(branding.clip(title, 150), branding.clip(organization, 150), branding.clip(author, 120), logo)
    ident.palette = branding.logo_palette(logo)
    return ident


# ---------------------------------------------------------------- building the sections from the wizard state

def _image_for_print(data: bytes) -> bytes:
    """Evidence image bounded to IMAGE_MAX_SIDE (ratio kept), flattened on white, as JPEG."""
    from PIL import Image
    with Image.open(io.BytesIO(data)) as src:
        src.load()
        img = src.convert("RGBA")
    try:
        img.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE))
        flat = Image.new("RGB", img.size, "white")
        try:
            flat.paste(img, mask=img.getchannel("A"))
            buf = io.BytesIO()
            flat.save(buf, "JPEG", quality=86, optimize=True)
            return buf.getvalue()
        finally:
            flat.close()
    finally:
        img.close()


def _pdf_thumb(data: bytes) -> tuple[bytes | None, int]:
    """First page of an attached PDF as an image (PyMuPDF) and its page count."""
    import pymupdf
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            pix = doc[0].get_pixmap(matrix=pymupdf.Matrix(THUMB_ZOOM, THUMB_ZOOM), alpha=False)
            return pix.tobytes("jpeg", jpg_quality=82), doc.page_count
    except Exception:
        return None, 0
    finally:
        tempfiles.release_mupdf()


def section_portfolio(state: dict, owner: ev.Owner) -> Section:
    pf = portfolio.portfolio(state.get("portfolio"), owner)
    sec = Section("portfolio", TITLES["portfolio"])
    if pf["bio"]:
        sec.h("نبذة مختصرة", 1)
        sec.p(pf["bio"])
    groups = [(a, [e for e in pf["evidence"] if e["axis"] == a["id"]]) for a in pf["axes"]]
    general = [e for e in pf["evidence"] if not e["axis"]]
    if general:
        groups.append(({"title": "شواهد عامة", "description": ""}, general))
    if not groups and not pf["bio"]:
        return sec
    for n, (axis, evidence) in enumerate(groups, 1):
        sec.h(f"{n}. {axis['title']}", 1)
        sec.p(axis["description"])
        for e in evidence:
            got = ev.read(owner, e["file"])
            if not got:
                continue
            meta, data = got
            if meta["ext"] == "pdf":
                thumb, pages = _pdf_thumb(data)
                sec.h(e["title"], 3)
                sec.p(e["description"])
                if thumb:
                    sec.image(thumb, f"الصفحة الأولى من المرفق ({branding.pages_text(pages)}) — مُرفق كاملًا في الملحق", 90)
                sec.attachments.append((e["title"], data))
            else:
                sec.h(e["title"], 3)
                sec.p(e["description"])
                try:
                    sec.image(_image_for_print(data), e["title"])
                except Exception:
                    sec.p("تعذّر عرض هذه الصورة.", True)
    return sec


def _cover(state: dict) -> dict:
    pf = portfolio.portfolio(state.get("portfolio"))
    return pf["cover"]


def section_schedule(state: dict) -> Section:
    sec = Section("schedule", TITLES["schedule"])
    sc = state.get("schedule") if isinstance(state.get("schedule"), dict) else {}
    res = sc.get("result") if isinstance(sc.get("result"), dict) else {}
    entries = analyzer.sanitize(res.get("entries"))
    if not entries:
        return sec
    trainer = portfolio.t(sc.get("trainer"), 120)
    subject = portfolio.t(sc.get("subject"), 120)
    slots = [str(s) for s in res.get("slots") or []] or sorted({e["time_slot"] for e in entries})
    slots = slots[:10]
    people = [trainer] if trainer and any(e["trainer"] == trainer for e in entries) else \
        list(dict.fromkeys(e["trainer"] for e in entries))[:20]
    for who in people:
        mine = [e for e in entries if e["trainer"] == who]
        sec.h(who if len(people) > 1 or not trainer else f"جدول {who}", 1 if len(people) > 1 else 2)
        if who == trainer:
            sec.kv([("المادة المرتبطة بالخطة", subject), ("عدد الحصص الأسبوعية", str(len(mine))),
                    ("أيام تدريس المادة", "، ".join(DAY_NAMES[d] for d in portfolio.teaching_days(mine, who, subject)))])
        rows = []
        for d in DAY_NAMES:
            row = [d]
            for s in slots:
                cell = [e for e in mine if analyzer.day_index(e["day"]) == DAY_NAMES.index(d) and e["time_slot"] == s]
                row.append("\n".join(" - ".join(filter(None, [e["subject"], e["level"], e["room"]])) for e in cell))
            rows.append(row)
        sec.table(["اليوم", *slots], rows, [0.13] + [0.87 / max(1, len(slots))] * len(slots))
    found = analyzer.conflicts(entries)
    if found:
        sec.h("تنبيهات", 3)
        sec.p(f"يوجد {len(found)} تعارض في أوقات المدربين في الجدول الأصلي.", True)
    return sec


def _plan(state: dict) -> dict | None:
    cur = state.get("curriculum") if isinstance(state.get("curriculum"), dict) else {}
    res = cur.get("result") if isinstance(cur.get("result"), dict) else {}
    if not res.get("grid"):
        return None
    h = dict(cur.get("header") or {}) if isinstance(cur.get("header"), dict) else {}
    try:
        curriculum_planner.parse_start(h.get("start_date"))
    except Exception:  # no start date yet: the coming Sunday
        today = date.today()
        h["start_date"] = (today + timedelta(days=(6 - today.weekday()) % 7)).isoformat()
    h["weeks"] = len(res["grid"])
    return curriculum_planner.sanitize_plan({"header": h, "grid": res["grid"]})


def section_curriculum(state: dict) -> Section:
    sec = Section("curriculum", TITLES["curriculum"])
    plan = _plan(state)
    if not plan:
        return sec
    h = plan["header"]
    cur = state.get("curriculum") or {}
    days = [d for d in cur.get("days") or [] if isinstance(d, int) and 0 <= d < 5]
    sec.kv([("المادة", h["subject"]), ("الصف / المرحلة", h["stage"]), ("المعلم", h["teacher"]), ("الفصل", h["term"]),
            ("التقويم", plan["calendar"]["calendar_label"]),
            ("أيام التدريس (من الجدول)", "، ".join(DAY_NAMES[d] for d in days) if days else "")])
    rows = []
    for w, week in zip(plan["calendar"]["weeks"], plan["grid"]):
        rows.append([f"{w['label']}\n{w['start']} - {w['end']}", *week])
    sec.table(["الأسبوع", *DAY_NAMES], rows, [0.2] + [0.16] * 5)
    res = cur.get("result") or {}
    units = [u for u in res.get("units") or [] if isinstance(u, dict)]
    if units:
        sec.h("الوحدات والدروس", 2)
        for u in units[:20]:
            sec.card(portfolio.t(u.get("title"), 200) or "وحدة",
                     [portfolio.t(x.get("title") if isinstance(x, dict) else x, 200) for x in (u.get("lessons") or [])[:40]])
    return sec


def section_lesson(state: dict) -> Section:
    sec = Section("lesson", TITLES["lesson"])
    raw = (state.get("lesson") or {}).get("pack") if isinstance(state.get("lesson"), dict) else None
    if not isinstance(raw, dict):
        return sec
    try:
        pack = lesson_builder.normalize(raw)
    except (AttributeError, TypeError):
        return sec
    title = portfolio.t((state.get("lesson") or {}).get("title"), 160)
    for n, les in enumerate(pack["lessons"][:6]):
        sec.h((title if n == 0 and title else les["title"]) or "الدرس", 1)
        sec.p(les["summary"])
        sec.table(["المفهوم", "التعريف"], [[t["term"], t["definition"]] for t in les["key_terms"][:20]], [0.3, 0.7])
    if pack["mcq"]:
        sec.h("أسئلة الاختيار من متعدد", 2)
        for i, q in enumerate(pack["mcq"], 1):
            sec.card(f"{i}. {q['question']}", [f"• {o}" + ("  (الإجابة الصحيحة)" if k == q["answer_index"] else "")
                                               for k, o in enumerate(q["options"])]
                     + ([f"التوضيح: {q['explanation']}"] if q["explanation"] else []))
    if pack["true_false"]:
        sec.h("صواب أو خطأ", 2)
        sec.table(["العبارة", "الإجابة"], [[q["statement"], "صواب" if q["answer"] else "خطأ"] for q in pack["true_false"]],
                  [0.8, 0.2])
    if pack["short_answer"]:
        sec.h("أسئلة الإجابة القصيرة", 2)
        sec.table(["السؤال", "الإجابة المقترحة"], [[q["question"], q["answer"]] for q in pack["short_answer"]], [0.5, 0.5])
    if pack["slides"]:
        sec.h("مخطط العرض التقديمي", 2)
        for i, s in enumerate(pack["slides"], 1):
            sec.card(f"الشريحة {i}: {s['title']}", s["bullets"])
    return sec


def section_activities(state: dict) -> Section:
    sec = Section("activities", TITLES["activities"])
    raw = (state.get("activities") or {}).get("pack") if isinstance(state.get("activities"), dict) else None
    if not isinstance(raw, dict):
        return sec
    try:
        pack = class_activities.normalize(raw)
    except (AttributeError, TypeError):
        return sec
    h = pack["header"]
    sec.kv([("طريقة التنظيم", h["mode_label"]), ("المدة", h["duration"]), ("المجموعات", "، ".join(h["teams"]))])
    for a in pack["activities"]:
        sec.card(a["name"], [f"الهدف: {a['objective']}" if a["objective"] else "", f"المدة: {a['duration']}" if a["duration"] else "",
                             ("المواد: " + "، ".join(a["materials"])) if a["materials"] else "",
                             *[f"{i}. {s}" for i, s in enumerate(a["steps"], 1)]])
    if pack["rules"]:
        sec.h("قواعد النشاط", 2)
        sec.items(pack["rules"], True)
    if pack["cards"]:
        sec.h("بطاقات النشاط", 2)
        sec.table(["النوع", "الوجه الأمامي", "الوجه الخلفي"], [[c["kind"], c["front"], c["back"]] for c in pack["cards"]],
                  [0.14, 0.43, 0.43])
    for r in pack["rounds"]:
        if r["items"]:
            sec.h(f"{r['title']} ({r['points']} نقطة لكل سؤال)", 2)
            sec.table(["المجموعة", "السؤال", "الإجابة"],
                      [[h["teams"][it["team"]] if it["team"] < len(h["teams"]) else "", it["question"], it["answer"]]
                       for it in r["items"]], [0.18, 0.52, 0.3])
    if pack["true_false"]:
        sec.h("صواب أو خطأ", 2)
        sec.table(["العبارة", "الإجابة"], [[q["statement"], "صواب" if q["answer"] else "خطأ"] for q in pack["true_false"]],
                  [0.8, 0.2])
    if pack["matching"]:
        sec.h("التوصيل", 2)
        sec.table(["المفهوم", "التعريف"], [[m["term"], m["definition"]] for m in pack["matching"]], [0.3, 0.7])
    return sec


def section_questions(state: dict) -> Section:
    sec = Section("questions", TITLES["questions"])
    qs = portfolio.questions(state.get("questions"))
    if not qs["items"]:
        return sec
    if qs["title"]:
        sec.h(qs["title"], 1)
    counts = {}
    for q in qs["items"]:
        counts[q["type"]] = counts.get(q["type"], 0) + 1
    sec.kv([("عدد الأسئلة", str(len(qs["items"]))),
            ("الأنواع", "، ".join(f"{portfolio_forms.TYPES[k]} ({v})" for k, v in counts.items()))])
    for i, q in enumerate(qs["items"], 1):
        lines = [f"النوع: {portfolio_forms.TYPES[q['type']]}" + (f" — الدرجة: {q['points']}" if q["points"] else "")]
        answers = {a.strip() for a in re.split(r"[;؛]", q["answer"]) if a.strip()}
        lines += [f"• {o}" + ("  (الإجابة الصحيحة)" if o in answers else "") for o in q["options"]]
        if q["answer"] and q["type"] in ("short", "paragraph", "truefalse"):
            lines.append(f"الإجابة: {q['answer']}")
        elif q["type"] in ("choice", "checkbox") and not answers:
            lines.append("لم تُحدَّد إجابة صحيحة.")
        sec.card(f"{i}. {q['text']}", lines)
    return sec


REMEDIAL_LABELS = [("grade", "الصف"), ("subject", "المادة"), ("weaknesses", "نقاط الضعف"), ("goals", "الأهداف"),
                   ("actions", "الإجراءات والاستراتيجيات"), ("duration", "المدة"), ("owner", "المسؤول عن التنفيذ"),
                   ("indicators", "مؤشرات التحقق"), ("notes", "ملاحظات")]


def section_remedial(state: dict) -> Section:
    sec = Section("remedial", TITLES["remedial"])
    rem = state.get("remedial") if isinstance(state.get("remedial"), dict) else {}
    people = portfolio.students(rem.get("students"))
    if not people:
        return sec
    sec.table(["#", "الطالب", "الصف", "المادة", "المدة"],
              [[str(i), s["name"], s["grade"], s["subject"], s["duration"]] for i, s in enumerate(people, 1)],
              [0.07, 0.33, 0.22, 0.2, 0.18])
    for s in people:
        sec.h(f"الخطة العلاجية: {s['name']}", 2)
        sec.kv([(label, s[k]) for k, label in REMEDIAL_LABELS])
    return sec


BUILDERS = {"schedule": section_schedule, "curriculum": section_curriculum, "lesson": section_lesson,
            "activities": section_activities, "questions": section_questions, "remedial": section_remedial}


def sections(state: dict, owner: ev.Owner) -> dict:
    """Every output that has content, by key."""
    out = {}
    for key, _title in SECTIONS:
        sec = section_portfolio(state, owner) if key == "portfolio" else BUILDERS[key](state)
        if sec.blocks or (key == "portfolio" and any(_cover(state).get(k) for k in ("name", "organization"))):
            out[key] = sec
    return out


# ---------------------------------------------------------------- PDF (ReportLab)

def _pdf_table(rows, widths, total, pal, header=True, font_size=9.5):
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle
    n = max(len(r) for r in rows)
    fr = widths if widths and len(widths) == n else [1 / n] * n
    col_w = [total * f for f in fr]
    data = []
    for ri, r in enumerate(rows):
        cells = []
        for ci in range(n):
            text = r[ci] if ci < len(r) else ""
            head = header and ri == 0
            cells.append(branding.pdf_paragraph(text, "Amiri-Bold" if head else "Amiri", font_size, 2,
                                                "FFFFFF" if head else branding.INK, col_w[ci] - 8))
        data.append(cells[::-1])  # right-to-left: the first column on the right
    t = Table(data, colWidths=col_w[::-1], repeatRows=1 if header else 0)
    style = [("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#" + branding.GRID)),
             ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (0, 0), (-1, -1), 4),
             ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + pal.primary)))
        for i in range(1, len(data)):
            if i % 2 == 0:
                style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#" + pal.stripe)))
    t.setStyle(TableStyle(style))
    return t


class _Heading:
    """Marks a flowable as a contents entry (and a PDF bookmark)."""

    @staticmethod
    def mark(flowable, text: str, level: int, key: str):
        flowable._toc = (text, level, key)
        return flowable


def _pdf_blocks(sec: Section, width: float, pal, start_key: str) -> list:
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.platypus import CondPageBreak, Image, KeepTogether, Spacer, Table, TableStyle
    out = []
    for i, b in enumerate(sec.blocks):
        kind = b[0]
        if kind == "h":
            _, level, text = b
            size = {1: 15, 2: 13, 3: 11.5}[level]
            color = pal.primary if level < 3 else pal.secondary
            para = branding.pdf_paragraph(text, "Amiri-Bold", size, 2, color, width - 8)
            out.append(CondPageBreak(30 * mm))
            if level == 1:
                bar = Table([[para]], colWidths=[width])
                bar.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 1.2, colors.HexColor("#" + pal.secondary)),
                                         ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                         ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
                out.append(_Heading.mark(bar, text, 1, f"{start_key}-{i}"))
            else:
                out.append(para)
            out.append(Spacer(1, 1.5 * mm))
        elif kind == "p":
            _, text, muted = b
            for chunk in [c for c in re.split(r"\n{2,}", text) if c.strip()]:
                out.append(branding.pdf_paragraph(chunk, "Amiri", 10.5 if muted else 11.5, 2,
                                                  branding.MUTED if muted else branding.INK, width - 8))
            out.append(Spacer(1, 2 * mm))
        elif kind == "kv":
            rows = [[k, v] for k, v in b[1]]
            t = _pdf_table(rows, [0.28, 0.72], width, pal, header=False, font_size=10.5)
            t.setStyle(TableStyle([("BACKGROUND", (1, 0), (1, -1), colors.HexColor("#" + pal.soft))]))  # labels (right)
            out += [t, Spacer(1, 3 * mm)]
        elif kind == "table":
            _, header, rows, widths = b
            out += [_pdf_table([header, *rows], widths, width, pal), Spacer(1, 3 * mm)]
        elif kind == "list":
            _, items, numbered = b
            for n, it in enumerate(items, 1):
                out.append(branding.pdf_paragraph(f"{n}. {it}" if numbered else f"• {it}", "Amiri", 11, 2, branding.INK, width - 6 * mm))
            out.append(Spacer(1, 2 * mm))
        elif kind == "card":
            _, title, lines = b
            inner = [branding.pdf_paragraph(title, "Amiri-Bold", 11.5, 2, pal.dark, width - 10 * mm)]
            inner += [branding.pdf_paragraph(x, "Amiri", 10.5, 2, branding.INK, width - 10 * mm) for x in lines]
            card = Table([[inner]], colWidths=[width])
            card.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#" + branding.GRID)),
                                      ("LINEAFTER", (0, 0), (-1, -1), 3, colors.HexColor("#" + pal.secondary)),
                                      ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#" + pal.stripe)),
                                      ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                                      ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
            out += [card if len(lines) > 25 else KeepTogether([card]), Spacer(1, 2.5 * mm)]
        elif kind == "image":
            _, data, caption, max_h = b
            from PIL import Image as PILImage
            with PILImage.open(io.BytesIO(data)) as im:
                w, h = im.size
            sc = min(width * 0.9 / w, max_h * mm / h)
            pic = Image(io.BytesIO(data), width=w * sc, height=h * sc)
            pic.hAlign = "CENTER"
            group = [pic]
            if caption:
                group.append(branding.pdf_paragraph(caption, "Amiri", 9.5, 1, branding.MUTED, width))
            out += [KeepTogether(group), Spacer(1, 3 * mm)]
    return out


def _canvas(ident: branding.Identity, margin: float, has_cover: bool, extra_pages: int):
    """Header (title and organisation) and footer (page n of N) on every page but the cover; N counts the
    attachments merged in afterwards, so their stamped numbers continue the same sequence."""
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    pal = ident.palette

    class PortfolioCanvas(Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved = []

        def showPage(self):
            self._saved.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved) + extra_pages
            for state in self._saved:
                self.__dict__.update(state)
                if not (has_cover and self._pageNumber == 1):
                    self._decorate(total)
                super().showPage()
            self._saved = []
            super().save()

        def _decorate(self, total: int):
            w, h = self._pagesize
            self.saveState()
            self.setStrokeColor(colors.HexColor("#" + pal.primary))
            self.setLineWidth(0.8)
            self.line(margin, h - 12 * mm, w - margin, h - 12 * mm)
            self.setFont("Amiri", 9)
            self.setFillColor(colors.HexColor("#" + branding.MUTED))
            self.drawRightString(w - margin, h - 10.5 * mm, branding.ar(branding.clip(ident.title, 70)))
            self.drawString(margin, h - 10.5 * mm, branding.ar(branding.clip(ident.organization or ident.author, 60)
                                                                 or branding.PLATFORM))
            self.setStrokeColor(colors.HexColor("#" + pal.secondary))
            self.setLineWidth(0.5)
            self.line(margin, 11 * mm, w - margin, 11 * mm)
            self.drawCentredString(w / 2, 6.5 * mm, branding.ar(f"صفحة {self._pageNumber} من {total}"))
            self.restoreState()

    return PortfolioCanvas


def _cover_flowables(pkg: Package, width: float, height: float) -> list:
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, PageBreak, Spacer, Table, TableStyle
    pal, cover = pkg.ident.palette, pkg.cover or {}
    out = [Spacer(1, 22 * mm)]
    if pkg.ident.logo:
        lb, w, h = branding.logo_image(pkg.ident.logo, 400, 800)
        sc = min(38 * mm / h, 80 * mm / w)
        pic = Image(lb, width=w * sc, height=h * sc)
        pic.hAlign = "CENTER"
        out += [pic, Spacer(1, 10 * mm)]
    band = Table([[branding.pdf_paragraph(pkg.title, "Amiri-Bold", 28, 1, "FFFFFF", width - 20 * mm)],
                  [branding.pdf_paragraph(cover.get("period") or "", "Amiri", 13, 1, "FFFFFF", width - 20 * mm)]],
                 colWidths=[width])
    band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#" + pal.primary)),
                              ("TOPPADDING", (0, 0), (-1, 0), 14), ("BOTTOMPADDING", (0, -1), (-1, -1), 14),
                              ("LINEBELOW", (0, -1), (-1, -1), 4, colors.HexColor("#" + pal.secondary))]))
    out += [band, Spacer(1, 14 * mm)]
    pairs = [("الاسم", cover.get("name")), ("الصفة", cover.get("role")), ("التخصص / المجال", cover.get("field")),
             ("الجهة", cover.get("organization")), ("الفترة / الفصل", cover.get("period"))]
    rows = [[k, v] for k, v in pairs if v]
    if rows:
        t = _pdf_table(rows, [0.3, 0.7], width * 0.8, pal, header=False, font_size=13)
        t.hAlign = "CENTER"
        t.setStyle(TableStyle([("BACKGROUND", (1, 0), (1, -1), colors.HexColor("#" + pal.soft))]))
        out.append(t)
    out += [Spacer(1, 18 * mm), branding.pdf_paragraph(f"تاريخ الإصدار: {arabic_date(date.today())}", "Amiri", 10, 1,
                                                       branding.MUTED, width), PageBreak()]
    return out


def _contents(entries: list, width: float, pal) -> list:
    """The contents page: every level-1 heading with its page number."""
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Spacer
    rows = [[("— " if lvl > 0 else "") + text, str(page)] for text, lvl, page in entries]
    out = [branding.pdf_paragraph("المحتويات", "Amiri-Bold", 18, 2, pal.primary, width), Spacer(1, 4 * mm)]
    if rows:
        out.append(_pdf_table([["العنوان", "الصفحة"], *rows], [0.85, 0.15], width, pal))
    out.append(PageBreak())
    return out


def _story(pkg: Package, width: float, height: float, entries: list | None) -> list:
    from reportlab.platypus import PageBreak
    story = []
    if pkg.cover is not None:
        story += _cover_flowables(pkg, width, height)
    else:
        story += branding.pdf_letterhead(pkg.ident, width, pkg.title)
    multi = len(pkg.sections) > 1 or pkg.cover is not None
    if multi:
        story += _contents(entries or [(TITLES.get(s.key, s.title), 0, 0) for s in pkg.sections], width, pkg.ident.palette)
    for n, sec in enumerate(pkg.sections):
        if multi:
            if n:
                story.append(PageBreak())
            head = branding.pdf_paragraph(sec.title, "Amiri-Bold", 20, 2, pkg.ident.palette.primary, width - 8)
            story.append(_Heading.mark(head, sec.title, 0, f"s{n}"))
        story += _pdf_blocks(sec, width, pkg.ident.palette, f"s{n}")
    return story


def render_pdf(pkg: Package) -> tuple[bytes, int]:
    """The package as a PDF; attachments merged at the end with PyMuPDF. Returns (bytes, page count)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate
    branding.register_fonts()
    attachments = [a for s in pkg.sections for a in s.attachments]
    extra = 0
    for _, data in attachments:
        extra += _page_count(data)
    margin = 17 * mm
    width, height = A4[0] - 2 * margin, A4[1]

    class Doc(SimpleDocTemplate):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.found = []
            self.depth = -1

        def afterFlowable(self, flowable):
            mark = getattr(flowable, "_toc", None)
            if mark:
                text, level, key = mark
                level = min(level, self.depth + 1)  # an outline never skips a level
                self.depth = level
                self.found.append((text, level, self.page))

    def build(entries):
        buf = io.BytesIO()
        doc = Doc(buf, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=18 * mm, bottomMargin=17 * mm,
                  title=pkg.ident.title or pkg.title, author=pkg.ident.author or pkg.ident.organization or branding.PLATFORM,
                  subject=pkg.title, creator=branding.PLATFORM, producer=branding.PLATFORM, lang="ar")
        doc.build(_story(pkg, width, height, entries),
                  canvasmaker=_canvas(pkg.ident, margin, pkg.cover is not None, extra))
        return buf.getvalue(), doc.found

    data, found = build(None)
    if len(pkg.sections) > 1 or pkg.cover is not None:  # second pass: the contents page with the real page numbers
        data, found = build(found)
    return finish_pdf(data, found, attachments, pkg)


def _page_count(data: bytes) -> int:
    import pymupdf
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            return doc.page_count
    finally:
        tempfiles.release_mupdf()


def finish_pdf(data: bytes, found: list, attachments: list, pkg: Package) -> tuple[bytes, int]:
    """PyMuPDF: the bookmarks (outline) from the headings' pages, then the attachments merged in."""
    import pymupdf
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            doc.set_toc([[lvl + 1, text, page] for text, lvl, page in found])
            data = doc.tobytes(garbage=3, deflate=True)
    finally:
        tempfiles.release_mupdf()
    if attachments:
        data = merge_attachments(data, attachments, pkg)
    return data, _page_count(data)


def merge_attachments(data: bytes, attachments: list, pkg: Package) -> bytes:
    """Evidence PDFs appended whole (PyMuPDF), each with a bookmark, and stamped with the same header and
    page numbers as the pages before them."""
    import pymupdf
    from reportlab.lib.units import mm
    font = str(branding.FONT_DIR / "Amiri-Regular.ttf")
    pal = pkg.ident.palette
    amiri = pymupdf.Font(fontfile=font)
    rgb = lambda hx: tuple(int(hx[i:i + 2], 16) / 255 for i in (0, 2, 4))  # noqa: E731
    try:
        with pymupdf.open(stream=data, filetype="pdf") as out:
            toc = out.get_toc(simple=True)
            starts = []
            for title, pdf in attachments:
                with pymupdf.open(stream=pdf, filetype="pdf") as src:
                    starts.append((title, out.page_count + 1))
                    out.insert_pdf(src)
            total = out.page_count
            first = starts[0][1] if starts else total + 1
            for i in range(first - 1, total):
                page = out[i]
                w, h = page.rect.width, page.rect.height
                m = 17 * mm
                page.draw_line((m, h - 11 * mm), (w - m, h - 11 * mm), color=rgb(pal.secondary), width=0.5)
                label = branding.ar(f"صفحة {i + 1} من {total}")
                tw = amiri.text_length(label, fontsize=9)
                page.insert_text((w / 2 - tw / 2, h - 6.5 * mm), label, fontname="amiri", fontfile=font, fontsize=9,
                                 color=rgb(branding.MUTED))
            toc.append([1, "الملاحق", first])
            toc += [[2, f"ملحق: {title}", p] for title, p in starts]
            out.set_toc(toc)
            branding.mupdf_metadata(out, pkg.ident.title or pkg.title, pkg.ident.author, pkg.title)
            return out.tobytes(garbage=3, deflate=True)
    finally:
        tempfiles.release_mupdf()


# ---------------------------------------------------------------- DOCX (python-docx, right to left)

def _docx_rtl(paragraph, center=False):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    ppr = paragraph._p.get_or_add_pPr()
    if ppr.find(qn("w:bidi")) is None:
        ppr.insert(0, OxmlElement("w:bidi"))
    if center:
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    return paragraph


def _docx_run(paragraph, text, size=11.5, bold=False, color=None):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    run = paragraph.add_run(text)
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = "Amiri"
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    rpr = run._r.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    for k in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        fonts.set(qn(k), "Amiri")
    if bold:
        rpr.append(OxmlElement("w:bCs"))
    szcs = OxmlElement("w:szCs")
    szcs.set(qn("w:val"), str(int(size * 2)))
    rpr.append(szcs)
    return run


def _docx_para(container, text, size=11.5, bold=False, color=None, center=False, space_after=4):
    from docx.shared import Pt
    p = container.add_paragraph()
    _docx_rtl(p, center)
    p.paragraph_format.space_after = Pt(space_after)
    lines = str(text).split("\n")
    for i, line in enumerate(lines):
        _docx_run(p, line, size, bold, color)
        if i < len(lines) - 1:
            p.runs[-1].add_break()
    return p


def _shade(cell, fill: str):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tcpr.append(shd)


def _docx_table(doc, rows, widths, pal, header=True, size=10):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm
    n = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=n)
    table.style = "Table Grid"
    tblpr = table._tbl.tblPr
    tblpr.append(OxmlElement("w:bidiVisual"))  # right-to-left table: the first column on the right
    fr = widths if widths and len(widths) == n else [1 / n] * n
    total = 17.0
    table.autofit = False
    for col, f in zip(table._tbl.tblGrid.findall(qn("w:gridCol")), fr):  # the grid decides widths in most readers
        col.set(qn("w:w"), str(int(total * f * 567)))
    for ri, r in enumerate(rows):
        row = table.rows[ri]
        head = header and ri == 0
        if head:
            trpr = row._tr.get_or_add_trPr()
            el = OxmlElement("w:tblHeader")
            trpr.append(el)
        for ci in range(n):
            cell = row.cells[ci]
            cell.width = Cm(total * fr[ci])
            cell.paragraphs[0]._p.getparent().remove(cell.paragraphs[0]._p)
            _docx_para(cell, r[ci] if ci < len(r) else "", size, head, "FFFFFF" if head else None, space_after=0)
            if head:
                _shade(cell, pal.primary)
            elif not header and ci == 0:
                _shade(cell, pal.soft)
            elif header and ri % 2 == 0:
                _shade(cell, pal.stripe)
    doc.add_paragraph()
    return table


def _docx_setup(doc, ident: branding.Identity, title: str, has_cover: bool):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt
    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = "Amiri"
    normal.font.size = Pt(11.5)
    rpr = normal.element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    for k in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        fonts.set(qn(k), "Amiri")
    lang = OxmlElement("w:lang")
    lang.set(qn("w:val"), "ar-SA")
    lang.set(qn("w:bidi"), "ar-SA")
    rpr.append(lang)
    ppr = normal.element.get_or_add_pPr()
    ppr.append(OxmlElement("w:bidi"))
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2)
    sec.top_margin, sec.bottom_margin = Cm(2.2), Cm(2)
    sec.different_first_page_header_footer = has_cover
    sec._sectPr.append(OxmlElement("w:bidi"))
    head = sec.header.paragraphs[0]
    _docx_rtl(head)
    _docx_run(head, branding.clip(title, 70), 9, color=branding.MUTED)
    if ident.organization or ident.author:
        _docx_run(head, "  •  " + branding.clip(ident.organization or ident.author, 60), 9, color=branding.MUTED)
    foot = sec.footer.paragraphs[0]
    _docx_rtl(foot, center=True)
    _docx_run(foot, "صفحة ", 9, color=branding.MUTED)
    _docx_field(foot, "PAGE")
    _docx_run(foot, " من ", 9, color=branding.MUTED)
    _docx_field(foot, "NUMPAGES")
    props = doc.core_properties
    props.title = ident.title or title
    props.author = ident.author or ident.organization or branding.PLATFORM
    props.subject = title
    props.comments = f"أُنشئ عبر {branding.PLATFORM}"
    props.language = "ar-SA"


def _docx_field(paragraph, code: str):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    run = _docx_run(paragraph, "", 9, color=branding.MUTED)
    for kind, text in (("begin", None), ("instr", f" {code} "), ("separate", None), ("text", "1"), ("end", None)):
        if kind == "instr":
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = text
        elif kind == "text":
            el = OxmlElement("w:t")
            el.text = text
        else:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), kind)
        run._r.append(el)


def _docx_page_break(doc):
    from docx.enum.text import WD_BREAK
    p = doc.add_paragraph()
    _docx_rtl(p)
    p.add_run().add_break(WD_BREAK.PAGE)


def _docx_blocks(doc, sec: Section, pal):
    from docx.shared import Cm
    for b in sec.blocks:
        kind = b[0]
        if kind == "h":
            _, level, text = b
            size = {1: 16, 2: 13.5, 3: 12}[level]
            p = _docx_para(doc, text, size, True, pal.primary if level < 3 else pal.secondary, space_after=6)
            p.paragraph_format.keep_with_next = True
            p.style = doc.styles[f"Heading {level + 1}"] if f"Heading {level + 1}" in doc.styles else p.style
            for r in p.runs:  # the heading style keeps the outline level; the look stays ours
                r.font.name = "Amiri"
        elif kind == "p":
            _docx_para(doc, b[1], 10.5 if b[2] else 11.5, color=branding.MUTED if b[2] else None)
        elif kind == "kv":
            _docx_table(doc, [[k, v] for k, v in b[1]], [0.28, 0.72], pal, header=False, size=10.5)
        elif kind == "table":
            _, header, rows, widths = b
            _docx_table(doc, [header, *rows], widths, pal)
        elif kind == "list":
            _, items, numbered = b
            for n, it in enumerate(items, 1):
                _docx_para(doc, f"{n}. {it}" if numbered else f"• {it}", 11)
        elif kind == "card":
            _, title, lines = b
            t = doc.add_table(rows=1, cols=1)
            t.style = "Table Grid"
            from docx.oxml import OxmlElement
            t._tbl.tblPr.append(OxmlElement("w:bidiVisual"))
            cell = t.rows[0].cells[0]
            cell.width = Cm(17)
            _shade(cell, pal.stripe)
            cell.paragraphs[0]._p.getparent().remove(cell.paragraphs[0]._p)
            _docx_para(cell, title, 11.5, True, pal.dark, space_after=2)
            for x in lines:
                _docx_para(cell, x, 10.5, space_after=1)
            doc.add_paragraph()
        elif kind == "image":
            _, data, caption, max_h = b
            from PIL import Image as PILImage
            with PILImage.open(io.BytesIO(data)) as im:
                w, h = im.size
            width_cm = min(15.5, max_h / 10 * w / h)
            p = doc.add_paragraph()
            _docx_rtl(p, center=True)
            p.add_run().add_picture(io.BytesIO(data), width=Cm(width_cm))
            if caption:
                _docx_para(doc, caption, 9.5, color=branding.MUTED, center=True)


def render_docx(pkg: Package) -> bytes:
    import docx
    from docx.shared import Cm
    d = docx.Document()
    _docx_setup(d, pkg.ident, pkg.title, pkg.cover is not None)
    pal = pkg.ident.palette
    if pkg.cover is not None:
        cover = pkg.cover
        for _ in range(3):
            d.add_paragraph()
        if pkg.ident.logo:
            lb, w, h = branding.logo_image(pkg.ident.logo, 400, 800)
            p = d.add_paragraph()
            _docx_rtl(p, center=True)
            p.add_run().add_picture(lb, height=Cm(min(3.8, 8 * h / w)))
        band = d.add_table(rows=1, cols=1)
        cell = band.rows[0].cells[0]
        _shade(cell, pal.primary)
        cell.paragraphs[0]._p.getparent().remove(cell.paragraphs[0]._p)
        _docx_para(cell, pkg.title, 28, True, "FFFFFF", center=True, space_after=2)
        if cover.get("period"):
            _docx_para(cell, cover["period"], 13, False, "FFFFFF", center=True)
        d.add_paragraph()
        pairs = [("الاسم", cover.get("name")), ("الصفة", cover.get("role")), ("التخصص / المجال", cover.get("field")),
                 ("الجهة", cover.get("organization")), ("الفترة / الفصل", cover.get("period"))]
        rows = [[k, v] for k, v in pairs if v]
        if rows:
            _docx_table(d, rows, [0.3, 0.7], pal, header=False, size=13)
        _docx_para(d, f"تاريخ الإصدار: {arabic_date(date.today())}", 10, color=branding.MUTED, center=True)
        _docx_page_break(d)
    else:
        if pkg.ident.logo:
            lb, w, h = branding.logo_image(pkg.ident.logo, 220, 600)
            p = d.add_paragraph()
            _docx_rtl(p)
            p.add_run().add_picture(lb, height=Cm(min(1.8, 4.6 * h / w)))
        _docx_para(d, pkg.title, 18, True, pal.primary, space_after=2)
        if pkg.ident.line():
            _docx_para(d, pkg.ident.line(), 10.5, color=branding.MUTED)
    multi = len(pkg.sections) > 1 or pkg.cover is not None
    if multi:
        _docx_para(d, "المحتويات", 18, True, pal.primary)
        for n, sec in enumerate(pkg.sections, 1):
            _docx_para(d, f"{n}. {sec.title}", 12.5, space_after=2)
            for b in sec.blocks:
                if b[0] == "h" and b[1] == 1:
                    _docx_para(d, f"      {b[2]}", 11, color=branding.MUTED, space_after=1)
        _docx_page_break(d)
    for n, sec in enumerate(pkg.sections):
        if multi:
            if n:
                _docx_page_break(d)
            p = _docx_para(d, sec.title, 20, True, pal.primary, space_after=8)
            p.style = d.styles["Heading 1"]
            for r in p.runs:
                r.font.name = "Amiri"
        _docx_blocks(d, sec, pal)
        if sec.attachments:
            _docx_para(d, "المرفقات: " + "، ".join(t for t, _ in sec.attachments) +
                       " (مدمجة كاملة في نسخة PDF).", 10, color=branding.MUTED)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- the outputs

def package(key: str, secs: dict, state: dict, ident: branding.Identity) -> Package:
    if key == "all":
        return Package("ملف الإنجاز", ident, _cover(state), list(secs.values()), "all")
    if key == "portfolio":
        return Package("ملف الإنجاز", ident, _cover(state), [secs["portfolio"]], "portfolio")
    return Package(TITLES[key], ident, None, [secs[key]], key)


def human_size(n: int) -> str:
    return f"{n / (1024 * 1024):.1f} MB" if n >= 1024 * 1024 else f"{max(1, round(n / 1024))} KB"


def build(state: dict, owner: ev.Owner, logo: bytes | None, profile: dict | None, wanted: list, formats: list,
          bundles: list) -> tuple[list[dict], dict]:
    """The files asked for: (each wanted output × each format) + the combined PDF / DOCX + a ZIP of the rest.
    Returns ([{key, name, fmt, content, pages, size, size_text, title}], {docx key: PDF twin for its preview})."""
    secs = sections(state, owner)
    if not secs:
        raise ExportError("لا يوجد محتوى للتصدير بعد؛ أكمل خطوة واحدة على الأقل.")
    cover = _cover(state)
    profile = profile or {}
    ident = brand(logo, f"ملف الإنجاز — {cover['name']}" if cover.get("name") else "ملف الإنجاز",
                  cover.get("organization") or profile.get("organization") or "",
                  cover.get("name") or profile.get("full_name") or "")
    keys = [k for k, _ in SECTIONS if k in secs and k in wanted]
    formats = [f for f in ("pdf", "docx") if f in formats]
    out, pdf_pages, twins = [], {}, {}

    def add(key, fmt, content, pages, title):
        name = f"{FILE_NAMES[key]}.{fmt}"
        out.append({"key": f"{key}-{fmt}", "name": name, "fmt": fmt, "content": content, "pages": pages,
                    "size": len(content), "size_text": human_size(len(content)), "title": title})

    for key in keys:
        pkg = package(key, secs, state, ident)
        if "pdf" in formats or "docx" in formats:
            data, pages = render_pdf(pkg)
            pdf_pages[key] = pages
            if "pdf" in formats:
                add(key, "pdf", data, pages, pkg.title)
        if "docx" in formats:
            add(key, "docx", render_docx(pkg), pdf_pages.get(key), pkg.title)
            twins[f"{key}-docx"] = data  # the DOCX is previewed through the PDF with the same content
    if "pdf" in bundles or "docx" in bundles:
        pkg = package("all", secs, state, ident)
        data, pages = render_pdf(pkg)
        if "pdf" in bundles:
            add("all", "pdf", data, pages, "ملف الإنجاز الكامل (PDF واحد)")
        if "docx" in bundles:
            add("all", "docx", render_docx(pkg), pages, "ملف الإنجاز الكامل (DOCX واحد)")
            twins["all-docx"] = data
    if "zip" in bundles:
        singles = [o for o in out if not o["key"].startswith("all-")]
        if not singles:  # a ZIP alone: every output in PDF
            for key in [k for k, _ in SECTIONS if k in secs]:
                data, pages = render_pdf(package(key, secs, state, ident))
                singles.append({"name": f"{FILE_NAMES[key]}.pdf", "content": data})
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for o in singles:
                zf.writestr(o["name"], o["content"])
        content = buf.getvalue()
        out.append({"key": "all-zip", "name": f"{FILE_NAMES['all']}.zip", "fmt": "zip", "content": content,
                    "pages": None, "size": len(content), "size_text": human_size(len(content)),
                    "title": f"مجموعة الملفات ({len(singles)} ملفات في ZIP)"})
    if not out:
        raise ExportError("اختر مخرجًا واحدًا وصيغة واحدة على الأقل.")
    return out, twins
