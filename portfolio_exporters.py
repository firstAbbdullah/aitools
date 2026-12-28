"""The files of «ملف الإنجاز»: every output of the wizard as a PDF (ReportLab, from scratch), one combined PDF
(title page, contents, the teacher's documents right after the contents, one page numbering) and a ZIP.

Each output is first described as a list of neutral blocks (heading, paragraph, table, card...), built from the
data the existing tools return and cleaned with their own sanitizers, then drawn by the PDF writer. The teacher's
own documents (qualification, CV, certificates) are appended whole with PyMuPDF, which also adds the bookmarks
and carries the page numbers on. The colours come from the profile's logo (branding).
"""
from __future__ import annotations

import io
import re
import sys
import zipfile
from dataclasses import dataclass, field
from datetime import date, timedelta

import analyzer
import branding
import class_activities
import curriculum_planner
import lesson_builder
import portfolio
import portfolio_designs
import portfolio_evidence as ev
import tempfiles

DAY_NAMES = curriculum_planner.DAYS
SECTIONS = [  # key, title (in the order of the combined file)
    ("personal", "المؤهل العلمي والسيرة الذاتية والشهادات"),
    ("schedule", "الجدول الدراسي"),
    ("curriculum", "خطة توزيع المنهج"),
    ("lesson", "إعداد الدرس"),
    ("activities", "أنشطة الصف"),
    ("decks", "عروض الدروس والاختبارات"),
    ("remedial", "حالات الضعف وعلاجها"),
]
TITLES = dict(SECTIONS)
FILE_NAMES = {"personal": "المؤهل-والسيرة-والشهادات", "schedule": "الجدول-الدراسي", "curriculum": "توزيع-المنهج", "lesson": "إعداد-الدرس",
              "activities": "أنشطة-الصف", "decks": "عروض-الدروس-والاختبارات", "remedial": "حالات-الضعف-وعلاجها",
              "all": "ملف-الإنجاز-الكامل"}
DECK_GROUP = "عروض الدروس والاختبارات"  # one group: the teacher's own order, presentations and exams mixed
EVIDENCE_GROUP = "شواهد العلاج"
GROUP_ORDER = [*portfolio.CATEGORIES.values(), DECK_GROUP, EVIDENCE_GROUP]  # the order of the drawn-in documents
DIVIDER_LIST = 12  # a part with more documents than this names how many on its divider page, not each one
MEDIA = {"pdf": "application/pdf", "zip": "application/zip",
         "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
IMAGE_MAX_SIDE = 1800          # a certificate photo drawn over an A4 page: ~200 dpi, still a small file
MAX_APPENDIX_PAGES = 300       # all the appended documents of one file


class ExportError(ValueError):
    pass


# ---------------------------------------------------------------- the neutral document

@dataclass
class Section:
    key: str
    title: str
    blocks: list = field(default_factory=list)
    attachments: list = field(default_factory=list)  # (group, title, pdf bytes): merged in whole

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



@dataclass
class Package:
    """What one output holds: the identity, a title page (or a simple heading) and its sections."""
    title: str
    ident: branding.Identity
    cover: dict | None
    sections: list
    key: str
    subtitle: str = ""
    part_pages: list = field(default_factory=list)  # the combined file: the page each part starts on (after render_pdf)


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
    ident.palette = palette(logo)
    return ident


NEUTRAL = branding.Palette("2E2E2E", "6E6E6E", "1C1C1C", "ECECEC", "F6F6F6", True)
# the portfolio's design («النموذج 1»): navy and teal, Tajawal; a logo's or the teacher's colours take their places
DESIGN = branding.Palette("12355B", "1FA3A0", "0A2240", "F2F7FA", "F7FAFC", False)
F, FM, FB, FX = "Tajawal", "Tajawal-Medium", "Tajawal-Bold", "Tajawal-XBold"
D_MUTED, D_LINE, D_FOOT = "4A5D75", "D5E3EC", "6B7C90"
MOTTO = "«التعليم رسالة… والإنجاز أثر يبقى»"
_EASTERN = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def eastern(n) -> str:
    """A number in the digits of the design (١٢٣)."""
    return str(n).translate(_EASTERN)


def table_head(pal) -> str:
    """Table headers in the accent, as in the design, when white text reads on it; else in the primary."""
    return pal.secondary if branding.contrast(pal.secondary, "FFFFFF") >= 3 else pal.primary


def palette(logo: bytes | None) -> branding.Palette:
    """The logo's colours; a logo in black, white or grey gets neutral greys (never the platform's green, which
    would not match it); no logo: the platform's colours."""
    if logo and not getattr(logo, "colors", None) and not branding.logo_colors(logo):
        try:
            branding.logo_image(logo, 10, 10)  # an image that opens: really a colourless logo
            return NEUTRAL
        except Exception:
            return DESIGN
    return branding.logo_palette(logo, DESIGN)


chosen_colors = branding.parse_colors
custom_palette = branding.chosen_palette


def palette_json(logo: bytes | None, colors=None) -> dict:
    picked = chosen_colors(colors)
    pal = custom_palette(*picked) if picked else palette(logo)
    source = ("custom" if picked else "profile" if getattr(logo, "colors", None) else "neutral" if pal is NEUTRAL
              else "logo" if logo and pal.from_logo else "none")
    return {"primary": pal.primary, "secondary": pal.secondary, "soft": pal.soft, "source": source}


# ---------------------------------------------------------------- building the sections from the wizard state

COVER_FIELDS = (("name", "اسم المعلم"), ("specialty", "التخصص"), ("school", "المدرسة"), ("stage", "المرحلة الدراسية"),
                ("office", "إدارة التعليم"))


def _cover(profile: dict | None, state: dict | None = None) -> dict:
    """The title page of the combined file: what the teacher wrote in the export step, else the profile's name and
    organisation."""
    profile = profile or {}
    raw = (state or {}).get("cover")
    raw = raw if isinstance(raw, dict) else {}
    out = {k: branding.clip(_plain(raw.get(k), 200), 90) for k, _ in COVER_FIELDS}
    out["name"] = out["name"] or branding.clip(profile.get("full_name"), 90)
    out["school"] = out["school"] or branding.clip(profile.get("organization"), 90)
    out["organization"] = out["school"]
    out["year"] = branding.clip(_plain(raw.get("year"), 40), 24)
    motto = _plain(raw.get("motto"), 200)
    out["motto"] = branding.clip(motto, 90) if motto else MOTTO
    return out


def _image_for_print(data: bytes) -> bytes:
    """A photo or scan bounded to IMAGE_MAX_SIDE (ratio kept), flattened on white, as JPEG."""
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


def _image_page(title: str, data: bytes) -> bytes:
    """An image document as one A4 page: its title, then the picture as large as fits (ratio kept)."""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, SimpleDocTemplate, Spacer
    from PIL import Image as PILImage
    branding.register_fonts()
    pic = _image_for_print(data)
    with PILImage.open(io.BytesIO(pic)) as im:
        w, h = im.size
    size = landscape(A4) if w > h * 1.15 else A4
    margin = 17 * mm
    width, height = size[0] - 2 * margin, size[1] - 18 * mm - 17 * mm - 16 * mm
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=size, leftMargin=margin, rightMargin=margin, topMargin=18 * mm,
                            bottomMargin=17 * mm, title=title)
    sc = min(width / w, height / h)
    img = Image(io.BytesIO(pic), width=w * sc, height=h * sc)
    img.hAlign = "CENTER"
    doc.build([branding.pdf_paragraph(title, "Amiri-Bold", 13, 2, branding.INK, width), Spacer(1, 4 * mm), img])
    return buf.getvalue()


def _pages(data: bytes) -> int:
    import pymupdf
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            return doc.page_count
    finally:
        tempfiles.release_mupdf()


def section_personal(state: dict, owner: ev.Owner | None) -> Section:
    """Step 1: a list of the teacher's documents; the documents themselves follow whole, as appendices."""
    sec = Section("personal", TITLES["personal"])
    if owner is None:
        return sec
    rows = []
    for d in portfolio.personal(state.get("personal"), owner):
        got = ev.read(owner, d["id"])
        if not got:
            continue
        meta, data = got
        try:
            pdf = data if meta["ext"] == "pdf" else _image_page(d["title"], data)
            pages = _pages(pdf)
        except Exception:  # a file that cannot be drawn is listed, never fatal
            sec.p(f"تعذّر إرفاق «{d['title']}».", True)
            continue
        group = portfolio.CATEGORIES[d["category"]]
        sec.attachments.append((group, d["title"], pdf))
        rows.append((d["category"], [group, d["title"], str(pages)]))
    order = list(portfolio.CATEGORIES)
    rows.sort(key=lambda r: order.index(r[0]))
    sec.attachments.sort(key=lambda a: list(portfolio.CATEGORIES.values()).index(a[0]))
    if rows:
        sec.p("تجد هذه الملفات كاملة في ملاحق آخر الملف، بالترتيب نفسه.")
        sec.table(["النوع", "العنوان", "الصفحات"], [r for _, r in rows], [0.25, 0.6, 0.15])
    return sec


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
    return sec  # no conflicts note in the portfolio (the schedule tool on its own still shows it)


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


def section_decks(state: dict, owner: ev.Owner | None) -> Section:
    """Step 6: the first page of each lesson's presentation and the exam papers (whole), in the teacher's order."""
    sec = Section("decks", TITLES["decks"])
    if owner is None:
        return sec
    rows = []
    for d in portfolio.decks(state.get("decks"), owner):
        got = ev.read(owner, d["id"])
        if not got:
            continue
        try:
            pages = _pages(got[1])
        except Exception:  # a file that cannot be read is listed, never fatal
            sec.p(f"تعذّر إرفاق «{d['title']}».", True)
            continue
        sec.attachments.append((DECK_GROUP, d["title"], got[1]))
        kind = "عرض درس (الصفحة الأولى)" if d["kind"] == "deck" else portfolio.EXAM_KINDS[d["kind"]]
        rows.append([str(len(rows) + 1), d["title"], kind, str(pages)])
    if rows:
        sec.p("بالترتيب نفسه في الصفحات التالية.")
        sec.table(["م", "العنوان", "النوع", "الصفحات"], rows, [0.07, 0.55, 0.26, 0.12])
    return sec


def section_remedial(state: dict, owner: ev.Owner | None) -> Section:
    """Step 7: the students followed up for a weakness (a table), a count of the results, then the evidence."""
    sec = Section("remedial", TITLES["remedial"])
    rem = portfolio.remedial(state.get("remedial"), owner)
    cases = rem["cases"]
    if cases:
        counts = [(r, sum(1 for c in cases if c["result"] == r)) for r in portfolio.RESULTS]
        sec.kv([("عدد الحالات", str(len(cases))), *[(r, str(n)) for r, n in counts if n]])
        rows = []
        for i, c in enumerate(cases, 1):
            remedies = "\n".join(f"• {r}" for r in [*c["remedies"], *([c["other"]] if c["other"] else [])])
            rows.append([str(i), "\n".join(filter(None, [c["student"], c["grade"]])),
                         "\n".join(filter(None, [c["subject"], c["weakness"]])), c["cause"], remedies, c["period"], c["result"]])
        sec.table(["م", "الطالب والصف", "المادة وموطن الضعف", "السبب", "الإجراءات العلاجية", "المدة", "النتيجة"], rows,
                  [0.05, 0.15, 0.19, 0.16, 0.25, 0.09, 0.11])
    if owner is not None:
        for d in rem["evidence"]:
            got = ev.read(owner, d["id"])
            if not got:
                continue
            meta, data = got
            try:
                pdf = data if meta["ext"] == "pdf" else _image_page(d["title"], data)
                _pages(pdf)
            except Exception:  # a file that cannot be drawn is listed, never fatal
                sec.p(f"تعذّر إرفاق «{d['title']}».", True)
                continue
            sec.attachments.append((EVIDENCE_GROUP, d["title"], pdf))
        if sec.attachments and not cases:
            sec.p("شواهد العلاج في الصفحات التالية.")
    return sec


BUILDERS = {"schedule": section_schedule, "curriculum": section_curriculum, "lesson": section_lesson,
            "activities": section_activities}
WITH_FILES = {"personal": section_personal, "decks": section_decks, "remedial": section_remedial}


def _edition(state: dict | None):
    """The order, titles and file names of the parts: the institutes' steps, or the schools' eleven elements."""
    import portfolio_school as ps
    if ps.is_school(state):
        order = [("personal", TITLES["personal"]), *[(k, t) for k, t, _a, _h in ps.STANDARDS]]
        return order, {**TITLES, **ps.TITLES}, {**FILE_NAMES, **ps.FILE_NAMES}
    return SECTIONS, TITLES, FILE_NAMES


def sections(state: dict, owner: ev.Owner | None = None) -> dict:
    """Every output that has content, by key."""
    import portfolio_school as ps
    if ps.is_school(state):
        return ps.sections(state, owner)
    out = {}
    for key, _title in SECTIONS:
        sec = WITH_FILES[key](state, owner) if key in WITH_FILES else BUILDERS[key](state)
        if sec.blocks:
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
            cells.append(branding.pdf_paragraph(text, FB if head else F, font_size, 2,
                                                "FFFFFF" if head else branding.INK, col_w[ci] - 8))
        data.append(cells[::-1])  # right-to-left: the first column on the right
    t = Table(data, colWidths=col_w[::-1], repeatRows=1 if header else 0)
    style = [("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#" + D_LINE)),
             ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (0, 0), (-1, -1), 4),
             ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + table_head(pal))))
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
    from reportlab.platypus import CondPageBreak, KeepTogether, Spacer, Table, TableStyle
    out = []
    for i, b in enumerate(sec.blocks):
        kind = b[0]
        if kind == "h":
            _, level, text = b
            size = {1: 15, 2: 13, 3: 11.5}[level]
            color = pal.primary if level < 3 else pal.secondary
            para = branding.pdf_paragraph(text, FB, size, 2, color, width - 8)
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
                out.append(branding.pdf_paragraph(chunk, F, 10.5 if muted else 11.5, 2,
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
                out.append(branding.pdf_paragraph(f"{n}. {it}" if numbered else f"• {it}", F, 11, 2, branding.INK, width - 6 * mm))
            out.append(Spacer(1, 2 * mm))
        elif kind == "card":
            _, title, lines = b
            inner = [branding.pdf_paragraph(title, FB, 11.5, 2, pal.dark, width - 10 * mm)]
            inner += [branding.pdf_paragraph(x, F, 10.5, 2, branding.INK, width - 10 * mm) for x in lines]
            card = Table([[inner]], colWidths=[width])
            card.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#" + branding.GRID)),
                                      ("LINEAFTER", (0, 0), (-1, -1), 3, colors.HexColor("#" + pal.secondary)),
                                      ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#" + pal.stripe)),
                                      ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                                      ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
            out += [card if len(lines) > 25 else KeepTogether([card]), Spacer(1, 2.5 * mm)]
    return out


def _px(w: float):
    """The design is drawn on a 794 px wide A4 page: px -> points on this page."""
    return w / 794


def _quad(path, x0, y0, cx, cy, x1, y1):
    """A quadratic curve (as in the design's SVG) as the cubic one ReportLab draws."""
    path.curveTo(x0 + 2 / 3 * (cx - x0), y0 + 2 / 3 * (cy - y0), x1 + 2 / 3 * (cx - x1), y1 + 2 / 3 * (cy - y1), x1, y1)


def _fit(canv, text: str, font: str, size: float, width: float) -> float:
    """The largest size up to `size` at which the shaped text fits `width`."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    shaped = branding.ar(text)
    while size > 6 and stringWidth(shaped, font, size) > width:
        size -= 0.5
    return size


def _clear_around(logo: bytes) -> bool:
    """True for a logo whose corners are transparent: one uploaded «بدون خلفية»."""
    import io
    from PIL import Image
    try:
        with Image.open(io.BytesIO(logo)) as img:
            if "A" not in img.getbands():
                return False
            a = img.getchannel("A")
            w, h = a.size
            return max(a.getpixel(p) for p in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))) < 16
    except Exception:
        return False


def _logo_box(canv, logo_mark, x: float, top: float, w: float, h: float, radius: float, fill="FFFFFF"):
    """The logo inside a white rounded box (the design's logo slot), whole and centred."""
    from reportlab.lib import colors
    img, iw, ih = logo_mark[:3]
    canv.setFillColor(colors.HexColor("#" + fill))
    canv.roundRect(x, top - h, w, h, radius, stroke=0, fill=1)
    # a logo without its background (transparent around it) fills the box; one with its own background
    # keeps a margin, so its background's edge does not touch the box's rounded corners
    pad = min(w, h) * (0.04 if len(logo_mark) > 3 and logo_mark[3] else 0.1)
    sc = min((w - 2 * pad) / iw, (h - 2 * pad) / ih)
    canv.drawImage(img, x + (w - iw * sc) / 2, top - h + (h - ih * sc) / 2, width=iw * sc, height=ih * sc, mask="auto")


def _draw_cover(canv, w: float, h: float, pal, cover: dict, logo_mark):
    """The title page of «النموذج 1»: the navy wave with its teal edge, the logo, the year, the title, the
    teacher's details in a light box, and the motto in a band at the foot."""
    from reportlab.lib import colors
    k = _px(w)
    X, Y = (lambda v: v * k), (lambda v: h - v * k)
    canv.saveState()
    p = canv.beginPath()
    p.moveTo(X(0), Y(0)); p.lineTo(X(794), Y(0)); p.lineTo(X(794), Y(190))
    _quad(p, X(794), Y(190), X(600), Y(300), X(397), Y(230)); _quad(p, X(397), Y(230), X(190), Y(160), X(0), Y(250))
    p.close()
    canv.setFillColor(colors.HexColor("#" + pal.primary)); canv.drawPath(p, stroke=0, fill=1)
    p = canv.beginPath()
    p.moveTo(X(0), Y(250))
    _quad(p, X(0), Y(250), X(190), Y(160), X(397), Y(230)); _quad(p, X(397), Y(230), X(600), Y(300), X(794), Y(190))
    p.lineTo(X(794), Y(214))
    _quad(p, X(794), Y(214), X(600), Y(322), X(397), Y(252)); _quad(p, X(397), Y(252), X(190), Y(182), X(0), Y(272))
    p.close()
    canv.setFillColor(colors.HexColor("#" + pal.secondary)); canv.drawPath(p, stroke=0, fill=1)
    if logo_mark:  # the school's slot, on the left
        _logo_box(canv, logo_mark, X(60), Y(44), 150 * k, 96 * k, 14 * k)
    cx = w / 2
    if cover.get("year"):
        canv.setFont(FB, 26 * k); canv.setFillColor(colors.HexColor("#" + pal.secondary))
        canv.drawCentredString(cx, Y(338), branding.ar(f"العام الدراسي {cover['year']}"))
    canv.setFillColor(colors.HexColor("#" + pal.primary))
    canv.setFont(FX, 104 * k); canv.drawCentredString(cx, Y(452), branding.ar("ملف الإنجاز"))
    canv.setFont(FM, 24 * k); canv.setFillColor(colors.HexColor("#" + D_MUTED))
    canv.drawCentredString(cx, Y(504), branding.ar(SUBTITLE))
    rows = [(label, cover.get(key)) for key, label in COVER_FIELDS if cover.get(key)]
    if rows:
        top, row_h, gap = 552, 26, 32
        box_h = 60 + len(rows) * row_h + (len(rows) - 1) * gap
        canv.setFillColor(colors.HexColor("#" + pal.soft))
        canv.roundRect(X(90), Y(top + box_h), 614 * k, box_h * k, 24 * k, stroke=0, fill=1)
        y = top + 30
        for i, (label, value) in enumerate(rows):
            canv.setFont(FB, 22 * k); canv.setFillColor(colors.HexColor("#" + pal.primary))
            canv.drawRightString(X(664), Y(y + 20), branding.ar(label))
            size = _fit(canv, value, F, 22 * k, 330 * k)
            canv.setFont(F, size); canv.setFillColor(colors.HexColor("#" + D_MUTED))
            canv.drawString(X(130), Y(y + 20), branding.ar(value))
            if i < len(rows) - 1:
                canv.setStrokeColor(colors.HexColor("#" + D_LINE)); canv.setLineWidth(0.75)
                canv.line(X(130), Y(y + row_h + 14), X(664), Y(y + row_h + 14))
            y += row_h + gap
    canv.setFillColor(colors.HexColor("#" + pal.primary))
    canv.rect(0, 0, w, 72 * k, stroke=0, fill=1)
    motto = cover.get("motto") or MOTTO
    canv.setFont(FM, _fit(canv, motto, FM, 20 * k, w - 120 * k)); canv.setFillColor(colors.white)
    canv.drawCentredString(cx, 29 * k, branding.ar(motto))
    canv.restoreState()


def _canvas(ident: branding.Identity, margin: float, has_cover: bool, cover: dict | None = None):
    """The design's page furniture. The title page (combined file) is drawn whole here. A part's first page carries
    its band (drawn by the _Band flowable); every other page a slim header (title on the right, the logo on the
    left) and the footer: «ملف الإنجاز – name» on the right and the page number on the left."""
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas
    pal = ident.palette
    design = getattr(ident, "design", "waves")
    mark = None
    if ident.logo:
        try:
            lb, lw, lh = branding.logo_image(ident.logo, 240, 600)
            mark = (ImageReader(lb), lw, lh, _clear_around(ident.logo))
        except Exception:
            mark = None

    class PortfolioCanvas(Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved = []
            self.band = False
            self.logo_mark = mark
            self.design = design

        def showPage(self):
            self._saved.append(dict(self.__dict__))
            self.band = False
            self._startPage()

        def save(self):
            total = len(self._saved)
            for state in self._saved:
                self.__dict__.update(state)
                if has_cover and self._pageNumber == 1:
                    if design == "waves":
                        _draw_cover(self, *self._pagesize, pal, cover or {}, mark)
                    else:
                        portfolio_designs.cover(design, self, *self._pagesize, pal, cover or {}, mark)
                else:
                    self._decorate(total)
                super().showPage()
            self._saved = []
            super().save()

        def _decorate(self, total: int):
            w, h = self._pagesize
            self.saveState()
            if not self.band and design != "waves":
                portfolio_designs.header(design, self, sys.modules[__name__], w, h, margin, pal, ident.title, mark)
            elif not self.band:
                self.setFillColor(colors.HexColor("#" + pal.primary))
                self.rect(0, h - 3 * mm, w, 3 * mm, stroke=0, fill=1)
                self.setFillColor(colors.HexColor("#" + pal.secondary))
                self.rect(0, h - 3.9 * mm, w, 0.9 * mm, stroke=0, fill=1)
                self.setFont(FB, 9.5)
                self.setFillColor(colors.HexColor("#" + pal.primary))
                self.drawRightString(w - margin, h - 10.5 * mm, branding.ar(branding.clip(ident.title, 70)))
                if mark:
                    img, iw, ih = mark[:3]
                    sc = min(7 * mm / ih, 30 * mm / iw)
                    self.drawImage(img, margin, h - 12 * mm, width=iw * sc, height=ih * sc, mask="auto")
            self.setStrokeColor(colors.HexColor("#" + D_LINE))
            self.setLineWidth(0.6)
            self.line(margin, 12 * mm, w - margin, 12 * mm)
            self.setFont(F, 9)
            self.setFillColor(colors.HexColor("#" + D_FOOT))
            self.drawRightString(w - margin, 7 * mm, branding.ar(branding.clip(ident.title.replace(" — ", " – "), 70)
                                                                 or "ملف الإنجاز"))
            self.setFont(FB, 11)
            self.setFillColor(colors.HexColor("#" + pal.primary))
            self.drawString(margin, 7 * mm, eastern(self._pageNumber))
            self.restoreState()

    return PortfolioCanvas


ORDINALS = ("الأول", "الثاني", "الثالث", "الرابع", "الخامس", "السادس", "السابع", "الثامن", "التاسع", "العاشر",
            "الحادي عشر", "الثاني عشر", "الثالث عشر", "الرابع عشر", "الخامس عشر")


class _Band:
    """The navy band that opens a part (and the contents), across the top of the page as in the design: the
    part's number in a teal circle, «القسم الأول» above its title, a teal edge below, the logo at the left."""

    @staticmethod
    def make(title: str, label: str, number: int | None, pal, margin: float, top_margin: float):
        from reportlab.lib import colors
        from reportlab.platypus import Flowable

        class Band(Flowable):
            def wrap(self, aw, ah):
                self.aw = aw
                self.k = _px(aw + 2 * margin)
                self.full = 146 * self.k  # 34 + 76 + 30 + the 6 px edge
                # the band starts at the page's top edge, above the frame (its top margin and 6 pt padding)
                return aw, max(0.0, self.full - top_margin - 6) + 18 * self.k

            def draw(self):
                c, k = self.canv, self.k
                c.band = True
                ax, ay = c.absolutePosition(0, 0)  # where this flowable sits on the page
                w = c._pagesize[0]
                x0 = -ax
                y_top = c._pagesize[1] - ay  # the page's top edge, in this flowable's coordinates
                design = getattr(c, "design", "waves")
                if design != "waves":
                    portfolio_designs.band(design, c, sys.modules[__name__], k, x0, y_top, w, self.full, pal,
                                           number, label, title)
                    return
                c.saveState()
                c.setFillColor(colors.HexColor("#" + pal.secondary))
                c.rect(x0, y_top - self.full, w, self.full, stroke=0, fill=1)
                c.setFillColor(colors.HexColor("#" + pal.primary))
                c.rect(x0, y_top - self.full + 6 * k, w, self.full - 6 * k, stroke=0, fill=1)
                right = x0 + w - 56 * k
                mid = y_top - (34 + 38) * k
                text_right = right
                if number is not None:
                    r = 38 * k
                    c.setFillColor(colors.HexColor("#" + pal.secondary))
                    c.circle(right - r, mid, r, stroke=0, fill=1)
                    c.setFillColor(colors.white)
                    c.setFont(FX, 38 * k)
                    c.drawCentredString(right - r, mid - 13 * k, eastern(number))
                    text_right = right - 2 * r - 22 * k
                logo = getattr(c, "logo_mark", None)
                left = x0 + 56 * k
                if logo:
                    _logo_box(c, logo, left, mid + 34 * k, 104 * k, 68 * k, 12 * k)
                    left += 120 * k
                c.setFillColor(colors.HexColor("#" + _soft_on(pal)))
                c.setFont(FM, 18 * k)
                c.drawRightString(text_right, mid + 14 * k, branding.ar(label))
                size = _fit(c, title, FX, 40 * k, text_right - left)
                c.setFillColor(colors.white)
                c.setFont(FX, size)
                c.drawRightString(text_right, mid - 26 * k, branding.ar(title))
                c.restoreState()

        return Band()


def _soft_on(pal) -> str:
    """The light teal of the band's small label: the accent mixed with white, as «A9D8D6» in the design."""
    return branding._mix(pal.secondary, "FFFFFF", 0.62)


SUBTITLE = "ملف الأداء الوظيفي للمعلم"
ABOUT = {  # the line under each part's title, on its divider page and in the contents
    "qualification": "صورة المؤهل الدراسي وما يعادله.",
    "cv": "البيانات الشخصية والمؤهلات والخبرات العملية والمهارات.",
    "certificate": "شهادات الدورات التدريبية وشهادات الشكر والتقدير.",
    "schedule": "جدول الحصص الأسبوعي للمعلم.",
    "curriculum": "توزيع دروس المقرر على أسابيع الفصل الدراسي.",
    "lesson": "تحضير الدرس: الأهداف والاستراتيجيات والتقويم.",
    "activities": "الأنشطة الصفية وأوراق العمل.",
    "decks": "الصفحة الأولى من عرض كل درس، ونسخ أسئلة الاختبارات.",
    "remedial": "الطلاب ذوو الضعف، وأسبابه، والإجراءات العلاجية ونتائجها، وشواهدها.",
}


@dataclass
class Part:
    """One numbered part of the combined file: a divider page, then a tool's pages or the teacher's documents."""
    key: str
    title: str
    about: str
    section: Section | None = None
    documents: list = field(default_factory=list)  # (group, title, pdf bytes)


def _SCHOOL_ABOUT() -> dict:
    import portfolio_school as ps
    return ps.ABOUT


def part_label(n: int, part: Part, school: bool) -> tuple:
    """The number and the line over a part's title: «القسم الثالث» in order, but in the schools' edition an element
    keeps its own number in the performance evaluation («العنصر الثالث») and the teacher's documents have none."""
    if school:
        if part.key in _SCHOOL_ABOUT():
            k = int(part.key[1:])
            return k, f"العنصر {ORDINALS[k - 1]}" if k <= len(ORDINALS) else f"العنصر {eastern(k)}"
        return None, "الملفات الشخصية"
    return n, (f"القسم {ORDINALS[n - 1]}" if n <= len(ORDINALS) else f"القسم {eastern(n)}")


def parts(pkg: Package) -> list[Part]:
    """The parts in the order of the file: each kind of the teacher's documents (qualification, CV, certificates),
    then the tools' sections."""
    out = []
    for sec in pkg.sections:
        if sec.key == "personal":
            for cat, group in portfolio.CATEGORIES.items():
                docs = [a for a in sec.attachments if a[0] == group]
                if docs:
                    out.append(Part(cat, group, ABOUT[cat], None, docs))
        elif sec.key in _SCHOOL_ABOUT():  # an element of the performance evaluation, then its evidence
            out.append(Part(sec.key, sec.title, _SCHOOL_ABOUT()[sec.key], sec, sec.attachments))
        elif sec.key == "decks":  # the pages themselves; the divider names the lessons
            out.append(Part(sec.key, sec.title, ABOUT[sec.key], None, sec.attachments))
        else:  # a tool's content; the remedial work is followed by its evidence
            out.append(Part(sec.key, sec.title, ABOUT.get(sec.key, ""), sec, sec.attachments))
    return out


class _Slot:
    """A page kept for one page of a teacher's document (drawn into it afterwards, under the header and footer)."""

    @staticmethod
    def make(doc_index: int, page: int, toc=None):
        from reportlab.platypus import Spacer
        f = Spacer(1, 1)
        f._slot = (doc_index, page)
        if toc:
            f._toc = toc
        return f


MARGIN = 17 * 72 / 25.4   # the page's side margin, points
TOP_MARGIN = 18 * 72 / 25.4


def _cover_flowables(pkg: Package, width: float, height: float) -> list:
    """The title page is drawn by the page canvas (the design's wave and boxes); the flow only keeps its page."""
    from reportlab.platypus import PageBreak, Spacer
    return [Spacer(1, 1), PageBreak()]


def _contents(items: list, width: float, pal) -> list:
    """The contents page: the band, then the numbered parts, each with its line and the page it starts on."""
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Spacer, Table, TableStyle
    out = [_Band.make("المحتويات", "ترتيب صفحات الملف", None, pal, MARGIN, TOP_MARGIN), Spacer(1, 4 * mm)]
    num_w, page_w = 16 * mm, 18 * mm
    text_w = width - num_w - page_w
    rows, style = [], [("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 7),
                       ("BOTTOMPADDING", (0, 0), (-1, -1), 9), ("LEFTPADDING", (0, 0), (-1, -1), 6),
                       ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                       ("LINEBELOW", (0, 0), (-1, -1), 0.6, colors.HexColor("#" + D_LINE)),
                       ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#" + pal.primary))]
    for i, (title, about, page, num) in enumerate(items):
        rows.append([branding.pdf_paragraph(eastern(page) if page else "", FB, 14, 1, pal.secondary, page_w - 12),
                     [branding.pdf_paragraph(title, FB, 13.5, 2, pal.primary, text_w - 14),
                      branding.pdf_paragraph(about, F, 9.5, 2, D_MUTED, text_w - 14)],
                     branding.pdf_paragraph(eastern(num) if num else "", FX, 15, 1, "FFFFFF", num_w - 12)])
        if i % 2 == 0:
            style.append(("BACKGROUND", (0, i), (1, i), colors.HexColor("#" + pal.soft)))
    if rows:
        t = Table(rows, colWidths=[page_w, text_w, num_w])
        t.setStyle(TableStyle(style))
        out.append(t)
    out.append(PageBreak())
    return out


def _divider(n: int, part: Part, width: float, pal, school: bool = False) -> list:
    """The top of a part's first page: its band (number, «القسم …», title), its line, and its documents; the
    part's own content follows on the same page."""
    from reportlab.lib.units import mm
    from reportlab.platypus import Spacer
    num, label = part_label(n, part, school)
    out = [_Heading.mark(_Band.make(part.title, label, num, pal, MARGIN, TOP_MARGIN), part.title, 0, f"p{n}"),
           Spacer(1, 3 * mm), branding.pdf_paragraph(part.about, F, 13, 2, D_MUTED, width)]
    if part.documents:
        out.append(Spacer(1, 4 * mm))
        for line in divider_lines(part):
            out.append(branding.pdf_paragraph(line, F, 12, 2, branding.INK, width - 6 * mm))
    out.append(Spacer(1, 5 * mm))
    return out


def divider_lines(part: Part) -> list[str]:
    """What the divider page lists under the title: each document, or how many when there are many."""
    docs = part.documents
    if part.section is not None:  # the evidence after a table: named once, not one by one
        if not docs:
            return []
        group = "الشواهد" if part.key in _SCHOOL_ABOUT() else EVIDENCE_GROUP
        return [f"يليها: {group} ({branding.pages_text(sum(_pages(pdf) for _g, _t, pdf in docs))})"]
    if len(docs) > DIVIDER_LIST:
        return [f"{len(docs)} ملفًا ({branding.pages_text(sum(_pages(pdf) for _g, _t, pdf in docs))})."]
    if part.key == "decks":  # a lesson's presentation is one page: its name is enough
        return [f"• {t}" if _pages(pdf) == 1 else f"• {t} ({branding.pages_text(_pages(pdf))})" for _g, t, pdf in docs]
    return [f"• {t} ({branding.pages_text(_pages(pdf))})" for _g, t, pdf in docs]


def _slots(documents: list, first_index: int, level: int) -> list:
    """Pages kept for the documents, one per page, each document a contents entry at `level`."""
    from reportlab.platypus import PageBreak
    out = []
    for k, (_g, title, pdf) in enumerate(documents):
        for j in range(_pages(pdf)):
            out += [PageBreak(), _Slot.make(first_index + k, j, (title, level, f"d{first_index + k}") if j == 0 else None)]
    return out


def _story(pkg: Package, width: float, height: float, pages: list | None) -> list:
    """The pages before the documents are drawn in: `pages` are the parts' first pages (None: not known yet)."""
    from reportlab.platypus import PageBreak
    story = []
    if pkg.cover is not None:  # the combined file: title page, contents, then each part after its divider page
        found = parts(pkg)
        school = any(p.key in _SCHOOL_ABOUT() for p in found)
        story += _cover_flowables(pkg, width, height)
        story += _contents([(p.title, p.about, pages[i] if pages else 0, part_label(i + 1, p, school)[0]) for i, p in enumerate(found)],
                           width, pkg.ident.palette)
        index = 0
        for n, part in enumerate(found, 1):
            if n > 1:
                story.append(PageBreak())
            story += _divider(n, part, width, pkg.ident.palette, school)
            if part.section is not None:  # on the same page, under the band
                story += _pdf_blocks(part.section, width, pkg.ident.palette, f"s{n}")
            if part.documents:
                story += _slots(part.documents, index, 1)
                index += len(part.documents)
        return story
    # a single output: its letterhead and its content; the teacher's documents (step 1 alone) at the end
    story += branding.pdf_letterhead(pkg.ident, width, pkg.title)
    for sec in pkg.sections:
        story += _pdf_blocks(sec, width, pkg.ident.palette, sec.key)
    atts = _attachments(pkg)
    if atts:
        from reportlab.platypus import Spacer
        head = Spacer(1, 1)
        head._toc = ("الملاحق", 0, "appendix")
        index = 0
        import portfolio_school as ps
        for group in GROUP_ORDER + ps.GROUPS:
            docs = [a for a in atts if a[0] == group]
            if docs:  # each kind starts on the page of its first document: [break, (appendix), kind, slot, ...]
                slots = _slots(docs, index, 2)
                marks = ([head] if index == 0 and pkg.key == "personal" else []) + \
                    [_Heading.mark(Spacer(1, 1), group, 1, f"g{index}")]
                story += slots[:1] + marks + slots[1:]
                index += len(docs)
    return story


def _attachments(pkg: Package) -> list:
    """The documents drawn into the file, in its order (by kind, in the order of GROUP_ORDER)."""
    import portfolio_school as ps
    order = GROUP_ORDER + ps.GROUPS
    return sorted([a for sec in pkg.sections for a in sec.attachments], key=lambda a: order.index(a[0]) if a[0] in order else len(order))


def render_pdf(pkg: Package) -> tuple[bytes, int]:
    """The package as a PDF with its bookmarks. The teacher's documents get pages of their own in the flow (so
    the contents and the page numbers count them), and are drawn into those pages at the end, under the same
    header and footer. Returns (bytes, page count)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate
    branding.register_fonts()
    margin = 17 * mm
    width, height = A4[0] - 2 * margin, A4[1]
    attachments = _attachments(pkg)
    if sum(_pages(pdf) for _g, _t, pdf in attachments) > MAX_APPENDIX_PAGES:
        raise ExportError(f"الملفات المرفقة أطول من {MAX_APPENDIX_PAGES} صفحة؛ احذف بعضها أو ارفع نسخًا أقصر.")

    class Doc(SimpleDocTemplate):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.found, self.slots = [], []
            self.depth = -1

        def afterFlowable(self, flowable):
            slot = getattr(flowable, "_slot", None)
            if slot:
                self.slots.append((slot, self.page))
            mark = getattr(flowable, "_toc", None)
            if mark:
                text, level, key = mark
                level = min(level, self.depth + 1)  # an outline never skips a level
                self.depth = level
                self.found.append((text, level, self.page))

    def build(pages):
        buf = io.BytesIO()
        doc = Doc(buf, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=18 * mm, bottomMargin=17 * mm,
                  title=pkg.ident.title or pkg.title, author=pkg.ident.author or pkg.ident.organization or branding.PLATFORM,
                  subject=pkg.title, creator=branding.PLATFORM, producer=branding.PLATFORM, lang="ar")
        doc.build(_story(pkg, width, height, pages), canvasmaker=_canvas(pkg.ident, margin, pkg.cover is not None, pkg.cover))
        return buf.getvalue(), doc

    data, doc = build(None)
    if pkg.cover is not None:  # again, with the parts' real pages in the contents (one contents page: same pages)
        firsts = [p for _t, lvl, p in doc.found if lvl == 0]
        data, doc = build(firsts)
        pkg.part_pages = firsts
    data, pages = finish_pdf(data, doc.found, pkg)
    if attachments:
        data = place_documents(data, attachments, doc.slots, pkg)
    return data, pages


def finish_pdf(data: bytes, found: list, pkg: Package) -> tuple[bytes, int]:
    """PyMuPDF: the bookmarks (outline) from the headings' pages."""
    import pymupdf
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            doc.set_toc([[lvl + 1, text, page] for text, lvl, page in found])
            return doc.tobytes(garbage=3, deflate=True), doc.page_count
    finally:
        tempfiles.release_mupdf()


# ---------------------------------------------------------------- the outputs

def place_documents(data: bytes, attachments: list, slots: list, pkg: Package) -> bytes:
    """The teacher's documents drawn into the pages kept for them (PyMuPDF), each page whole and as large as fits
    between the header and the footer, which stay on top: the identity runs through every page."""
    import pymupdf
    from reportlab.lib.units import mm
    try:
        with pymupdf.open(stream=data, filetype="pdf") as out:
            sources = [pymupdf.open(stream=pdf, filetype="pdf") for _g, _t, pdf in attachments]
            try:
                for (k, j), page_no in slots:
                    page = out[page_no - 1]
                    w, h = page.rect.width, page.rect.height
                    box = pymupdf.Rect(12 * mm, 14 * mm, w - 12 * mm, h - 13 * mm)
                    page.show_pdf_page(box, sources[k], j, keep_proportion=True, overlay=False)
            finally:
                for s in sources:
                    s.close()
            branding.mupdf_metadata(out, pkg.ident.title or pkg.title, pkg.ident.author, pkg.title)
            return out.tobytes(garbage=3, deflate=True)
    finally:
        tempfiles.release_mupdf()


def package(key: str, secs: dict, profile: dict | None, ident: branding.Identity, state: dict | None = None) -> Package:
    import portfolio_school as ps
    if key == "all":
        sub = "عناصر تقييم الأداء الوظيفي" if ps.is_school(state) else " · ".join(sec.title for sec in secs.values())
        return Package("ملف الإنجاز", ident, _cover(profile, state), list(secs.values()), "all", sub)
    return Package(_edition(state)[1][key], ident, None, [secs[key]], key)


def human_size(n: int) -> str:
    return f"{n / (1024 * 1024):.1f} MB" if n >= 1024 * 1024 else f"{max(1, round(n / 1024))} KB"


def build(state: dict, logo: bytes | None, profile: dict | None, wanted: list, bundles: list,
          owner: ev.Owner | None = None) -> list[dict]:
    """The files asked for: each wanted output as a PDF, the combined PDF, and a ZIP of the single files.
    Returns [{key, name, fmt, content, pages, size, size_text, title}]."""
    secs = sections(state, owner)
    if not secs:
        raise ExportError("لا يوجد محتوى للتصدير بعد؛ أكمل خطوة واحدة على الأقل.")
    profile = profile or {}
    ident = brand(logo, f"ملف الإنجاز — {profile['full_name']}" if profile.get("full_name") else "ملف الإنجاز",
                  profile.get("organization") or "", profile.get("full_name") or "")
    picked = chosen_colors(state.get("colors"))
    if picked:  # colours the teacher picked from the logo win over the ones read from it
        ident.palette = custom_palette(*picked)
    ident.design = portfolio_designs.pick(state.get("design"))
    ident.palette = portfolio_designs.palette_for(ident.design, ident.palette, bool(picked) or bool(logo))
    order, titles, names = _edition(state)
    keys = [k for k, _ in order if k in secs and k in wanted]
    out = []

    def add(key, fmt, content, pages, title):
        out.append({"key": f"{key}-{fmt}", "name": f"{names[key]}.{fmt}", "fmt": fmt, "content": content,
                    "pages": pages, "size": len(content), "size_text": human_size(len(content)), "title": title})

    for key in keys:
        data, pages = render_pdf(package(key, secs, profile, ident, state))
        add(key, "pdf", data, pages, titles[key])
    whole = package("all", secs, profile, ident, state) if {"pdf", "docx"} & set(bundles) else None
    if "pdf" in bundles:
        data, pages = render_pdf(whole)
        add("all", "pdf", data, pages, "ملف الإنجاز الكامل (PDF واحد)")
    if "docx" in bundles:
        import portfolio_word
        if not whole.part_pages:
            render_pdf(whole)  # the parts' pages, shown in the contents until Word counts its own
        data = portfolio_word.render_docx(whole, whole.part_pages)
        add("all", "docx", data, None, "ملف الإنجاز الكامل (Word قابل للتعديل)")
    if "zip" in bundles:
        singles = [o for o in out if o["fmt"] == "pdf" and o["key"] != "all-pdf"]
        if not singles:  # a ZIP alone: every output
            for key in [k for k, _ in order if k in secs]:
                data, _pages = render_pdf(package(key, secs, profile, ident, state))
                singles.append({"name": f"{names[key]}.pdf", "content": data})
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for o in singles:
                zf.writestr(o["name"], o["content"])
        content = buf.getvalue()
        out.append({"key": "all-zip", "name": f"{FILE_NAMES['all']}.zip", "fmt": "zip", "content": content,
                    "pages": None, "size": len(content), "size_text": human_size(len(content)),
                    "title": f"مجموعة الملفات ({len(singles)} ملفات في ZIP)"})
    if not out:
        raise ExportError("اختر ملفًا واحدًا على الأقل للتصدير.")
    return out
