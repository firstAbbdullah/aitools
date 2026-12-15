import io
from xml.sax.saxutils import escape

import branding
from exporters import _logo_image, _register_fonts, _wrap, ar

NAVY, GOLD, INK, MUTED, SOFT = "1F4E79", "E3A21A", "1D2733", "5B6B7D", "EAF1F9"
# a new PDF takes the colours of the logo it carries; without one it keeps these
PDF_PALETTE = branding.Palette(primary=NAVY, secondary=NAVY, dark="163A5C", soft=SOFT, stripe="F7FAFD")
LETTERS = ["أ", "ب", "ج", "د", "هـ"]
KAHOOT_TIMES = (5, 10, 20, 30, 60, 90, 120, 240)
QUIZIZZ_TIMES = (5, 10, 20, 30, 45, 60, 90, 120, 180, 300, 600, 900)


def _snap(t, allowed) -> int:
    try:
        t = int(t)
    except (TypeError, ValueError):
        t = 20
    return min(allowed, key=lambda x: abs(x - t))


# ---------- PowerPoint ----------

def _pptx_helpers():
    from lxml import etree
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.oxml.ns import qn
    from pptx.util import Pt

    def para(tf, text, size=20, bold=False, color=INK, bullet=None, first=False, align="r", space=6):
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        p.alignment = {"r": PP_ALIGN.RIGHT, "c": PP_ALIGN.CENTER}[align]
        p.space_after = Pt(space)
        pPr = p._p.get_or_add_pPr()
        pPr.set("rtl", "1")
        if bullet:
            pPr.set("marR", str(int(Pt(24))))
            pPr.set("indent", str(-int(Pt(20))))
            bf = etree.SubElement(pPr, qn("a:buFont"))
            bf.set("typeface", "Arial")
            bc = etree.SubElement(pPr, qn("a:buChar"))
            bc.set("char", bullet)
        run = p.add_run()
        run.text = text
        f = run.font
        f.size, f.bold, f.name = Pt(size), bold, "Arial"
        f.color.rgb = RGBColor.from_string(color)
        rPr = run._r.get_or_add_rPr()
        rPr.set("lang", "ar-SA")
        latin = rPr.find(qn("a:latin"))
        cs = etree.Element(qn("a:cs"))
        cs.set("typeface", "Arial")
        latin.addnext(cs)
        return p

    def box(slide, x, y, w, h, fill=None, line=None):
        from pptx.enum.shapes import MSO_SHAPE
        shp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x, y, w, h)
        if fill:
            shp.fill.solid()
            shp.fill.fore_color.rgb = RGBColor.from_string(fill)
        else:
            shp.fill.background()
        if line:
            shp.line.color.rgb = RGBColor.from_string(line)
        else:
            shp.line.fill.background()
        shp.shadow.inherit = False
        return shp

    def textbox(slide, x, y, w, h, anchor="top"):
        tb = slide.shapes.add_textbox(x, y, w, h)
        tf = tb.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE}[anchor]
        return tf

    return para, box, textbox


def _fit(total_chars: int, base: int, floor: int = 12) -> int:
    for limit, size in ((250, base), (450, base - 2), (700, base - 4), (1000, base - 6)):
        if total_chars <= limit:
            return max(size, floor)
    return floor


def to_pptx(pack: dict, logo: bytes | None = None, title: str = "") -> bytes:
    from pptx import Presentation
    from pptx.util import Emu, Inches, Pt

    para, box, textbox = _pptx_helpers()
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    W, H = prs.slide_width, prs.slide_height
    blank = prs.slide_layouts[6]
    meta = pack.get("meta") or {}
    deck_title = title or (pack.get("lessons") or [{}])[0].get("title") or "عرض الدرس"
    counter = {"n": 0}

    def add_logo(slide, x, y, max_h):
        if not logo:
            return
        buf, w, h = _logo_image(logo, 300, 900)
        scale = max_h / h
        slide.shapes.add_picture(buf, x, y, int(w * scale), int(max_h))

    def notes(slide, text):
        if text:
            tf = slide.notes_slide.notes_text_frame
            tf.text = ""
            for i, line in enumerate(str(text).split("\n")):
                para(tf, line, size=14, first=i == 0)

    def content_slide(heading: str, section: str = ""):
        counter["n"] += 1
        s = prs.slides.add_slide(blank)
        box(s, 0, 0, W, Inches(1.15), fill=NAVY)
        box(s, 0, Inches(1.15), W, Emu(int(Inches(0.06))), fill=GOLD)
        tf = textbox(s, Inches(2.3), Inches(0.12), W - Inches(2.75), Inches(0.95), anchor="middle")
        para(tf, heading, size=28 if len(heading) < 45 else 22, bold=True, color="FFFFFF", first=True)
        if logo:
            box(s, Inches(0.3), Inches(0.15), Inches(1.8), Inches(0.85), fill="FFFFFF")
            add_logo(s, Inches(0.4), Inches(0.22), Inches(0.7))
        ft = textbox(s, Inches(0.4), H - Inches(0.5), W - Inches(0.8), Inches(0.4))
        para(ft, f"{section}    {counter['n']}".strip(), size=11, color=MUTED, first=True)
        return s

    s = prs.slides.add_slide(blank)
    box(s, 0, 0, W, H, fill=NAVY)
    box(s, 0, Inches(5.2), W, Emu(int(Inches(0.08))), fill=GOLD)
    if logo:
        box(s, W / 2 - Inches(1.4), Inches(0.6), Inches(2.8), Inches(1.4), fill="FFFFFF")
        buf, w, h = _logo_image(logo, 300, 900)
        scale = min(Inches(1.1) / h, Inches(2.5) / w)
        s.shapes.add_picture(buf, int(W / 2 - w * scale / 2), int(Inches(0.75)), int(w * scale), int(h * scale))
    tf = textbox(s, Inches(1), Inches(2.3), W - Inches(2), Inches(2.6), anchor="middle")
    para(tf, deck_title, size=40, bold=True, color="FFFFFF", first=True, align="c")
    sub = " — ".join(x for x in (meta.get("organization") or "", f"إعداد: {meta['author']}" if meta.get("author") else "",
                                 f"المستوى: {meta.get('level_label')}" if meta.get("level_label") else "",
                                 f"الصفحات {meta['pages'][0]} - {meta['pages'][1]}" if meta.get("pages") else "") if x)
    if sub:
        para(tf, sub, size=18, color="DCE6F1", align="c")

    for sl in pack.get("slides") or []:
        s = content_slide(sl.get("title", ""), deck_title)
        bullets = sl.get("bullets") or []
        size = _fit(sum(len(b) for b in bullets), 26, 14)
        tf = textbox(s, Inches(0.8), Inches(1.6), W - Inches(1.6), H - Inches(2.3))
        for i, b in enumerate(bullets):
            para(tf, b, size=size, bullet="•", first=i == 0, space=12)
        notes(s, sl.get("notes"))

    plans = pack.get("strategies") or []
    if plans:
        s = prs.slides.add_slide(blank)
        box(s, 0, 0, W, H, fill=NAVY)
        tf = textbox(s, Inches(1), Inches(2.5), W - Inches(2), Inches(2.5), anchor="middle")
        para(tf, "استراتيجيات التدريس المقترحة", size=40, bold=True, color="FFFFFF", first=True, align="c")
        para(tf, "خطط تنفيذ جاهزة للمعلم مبنية على محتوى الدرس", size=20, color="DCE6F1", align="c")
        for p in plans:
            s = content_slide(f"{p.get('name', '')} — {p.get('lesson_title', '')}".strip(" —"), "استراتيجيات التدريس")
            steps = p.get("steps") or []
            size = _fit(sum(len(x) for x in steps), 20, 12)
            tf = textbox(s, Inches(5.1), Inches(1.45), W - Inches(5.5), H - Inches(2.1))
            para(tf, "خطوات التنفيذ", size=size + 2, bold=True, color=NAVY, first=True)
            for i, st in enumerate(steps, 1):
                para(tf, f"{i}. {st}", size=size, space=8)
            box(s, Inches(0.4), Inches(1.45), Inches(4.5), H - Inches(2.1), fill=SOFT)
            side = [("لماذا هذه الاستراتيجية؟", p.get("reason", "")),
                    ("المدة", p.get("duration", "")),
                    ("الأدوات", "، ".join(p.get("tools") or [])),
                    ("المهمة الختامية", p.get("closing_task", ""))]
            sz = _fit(sum(len(v) for _, v in side), 15, 10)
            tf = textbox(s, Inches(0.55), Inches(1.55), Inches(4.2), H - Inches(2.3))
            first = True
            for label, val in side:
                if val:
                    para(tf, label, size=sz + 1, bold=True, color=NAVY, first=first, space=2)
                    para(tf, val, size=sz, space=10)
                    first = False
            notes(s, "\n".join([f"سبب الاختيار: {p.get('reason', '')}", f"المدة: {p.get('duration', '')}",
                                f"الأدوات: {'، '.join(p.get('tools') or [])}"] +
                               [f"{i}. {x}" for i, x in enumerate(steps, 1)] + [f"المهمة الختامية: {p.get('closing_task', '')}"]))

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ---------- Quiz platforms ----------

def to_kahoot(pack: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws["B2"] = "Quiz template"
    ws["B2"].font = Font(bold=True, size=16)
    ws["B3"] = "Add questions, at least two answer alternatives, time limit and choose correct answers (at least one). Have fun creating your awesome quiz!"
    ws["B4"] = "Remember: questions have a limit of 120 characters and answers can have 75 characters max. Text will turn red in Excel or Google Docs if you exceed this limit. If several answers are correct, separate them with a comma."
    ws["B5"] = "See an example question below (don't forget to overwrite this with your first question!)"
    ws["B6"] = "And remember,  if you're not using Excel you need to export to .xlsx format before you upload to Kahoot!"
    headers = ["Question - max 120 characters", "Answer 1 - max 75 characters", "Answer 2 - max 75 characters",
               "Answer 3 - max 75 characters", "Answer 4 - max 75 characters",
               "Time limit (sec) – 5, 10, 20, 30, 60, 90, 120, or 240 secs", "Correct answer(s) - choose at least one"]
    fill = PatternFill("solid", fgColor="46178F")
    for j, h in enumerate(headers, 2):
        c = ws.cell(8, j, h)
        c.font, c.fill = Font(bold=True, color="FFFFFF"), fill
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for i, q in enumerate(pack.get("quiz") or [], 1):
        opts = (q.get("options") or [])[:4]
        row = [q.get("question", "")[:120]] + [o[:75] for o in opts] + [""] * (4 - len(opts))
        row += [_snap(q.get("time"), KAHOOT_TIMES), int(q.get("correct", 1))]
        ws.cell(8 + i, 1, i)
        for j, v in enumerate(row, 2):
            c = ws.cell(8 + i, j, v)
            c.alignment = Alignment(wrap_text=True, horizontal="right" if j < 7 else "center", readingOrder=2)
    ws.column_dimensions["A"].width = 5
    for col, w in zip("BCDEFGH", (50, 30, 30, 30, 30, 16, 16)):
        ws.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_quizizz(pack: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    headers = ["Question Text", "Question Type", "Option 1", "Option 2", "Option 3", "Option 4", "Option 5",
               "Correct Answer", "Time in seconds", "Image Link", "Answer explanation"]
    for j, h in enumerate(headers, 1):
        c = ws.cell(1, j, h)
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="8854C0")
    explain = {m["question"][:120]: m.get("explanation", "") for m in pack.get("mcq") or []}
    for i, q in enumerate(pack.get("quiz") or [], 2):
        opts = (q.get("options") or [])[:5]
        row = [q.get("question", ""), "Multiple Choice"] + opts + [""] * (5 - len(opts))
        row += [q.get("correct", 1), _snap(q.get("time"), QUIZIZZ_TIMES), "", explain.get(q.get("question", ""), "")]
        for j, v in enumerate(row, 1):
            ws.cell(i, j, v).alignment = Alignment(wrap_text=True, readingOrder=2)
    for col, w in zip("ABCDEFGHIJK", (50, 16, 28, 28, 28, 28, 12, 14, 14, 12, 40)):
        ws.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_wordwall(pack: dict) -> bytes:
    lines = ["ملف محتوى Wordwall — انسخ كل قسم والصقه في محرر القالب المناسب", ""]
    lines += ["=" * 50, "1) قالب «اختبار / Quiz» و«عرض الألعاب / Gameshow quiz»",
              "السطر الأول السؤال، ثم الخيارات، والإجابة الصحيحة مسبوقة بعلامة *", "=" * 50]
    for i, q in enumerate(pack.get("quiz") or [], 1):
        lines.append(f"{i}. {q.get('question', '')}")
        for k, o in enumerate(q.get("options") or [], 1):
            lines.append(f"   {'*' if k == q.get('correct') else '-'} {o}")
        lines.append("")
    terms = [t for l in pack.get("lessons") or [] for t in l.get("key_terms") or []]
    if terms:
        lines += ["=" * 50, "2) قالب «مطابقة / Match up» و«أزواج متطابقة / Matching pairs»",
                  "كل سطر: المصطلح ثم علامة جدولة (Tab) ثم التعريف — يمكن لصقه مباشرة", "=" * 50]
        lines += [f"{t['term']}\t{t['definition']}" for t in terms] + [""]
    tf = pack.get("true_false") or []
    if tf:
        lines += ["=" * 50, "3) قالب «صواب أم خطأ / True or false»", "كل سطر: العبارة ثم Tab ثم (صح/خطأ)", "=" * 50]
        lines += [f"{q['statement']}\t{'صح' if q.get('answer') else 'خطأ'}" for q in tf] + [""]
    if terms:
        lines += ["=" * 50, "4) قالب «فتح الصندوق / Open the box» و«البطاقات / Flash cards»",
                  "كل سطر: الوجه الأمامي ثم Tab ثم الوجه الخلفي", "=" * 50]
        lines += [f"ما المقصود بـ «{t['term']}»؟\t{t['definition']}" for t in terms]
    return ("﻿" + "\r\n".join(lines)).encode("utf-8")


# ---------- PDF ----------

def to_pdf(pack: dict, logo: bytes | None = None, title: str = "") -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    _register_fonts()
    pal = branding.logo_palette(logo, PDF_PALETTE)
    NAVY, SOFT = pal.primary, pal.soft  # headings and section fills follow the logo
    margin = 16 * mm
    page_w, _ = A4
    width = page_w - 2 * margin
    buf = io.BytesIO()
    meta = pack.get("meta") or {}
    doc_title = title or (pack.get("lessons") or [{}])[0].get("title") or "بنك الأسئلة"
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=doc_title)

    def style(name, size, font="Amiri", color=INK, lead=1.55, after=4, align=2):
        return ParagraphStyle(name, fontName=font, fontSize=size, leading=size * lead, alignment=align,
                              textColor=colors.HexColor("#" + color), spaceAfter=after)

    S = {"h1": style("h1", 20, "Amiri-Bold", NAVY, align=1, after=2), "sub": style("sub", 11, color=MUTED, align=1, after=10),
         "h2": style("h2", 15, "Amiri-Bold", NAVY, after=6), "h3": style("h3", 12.5, "Amiri-Bold", INK, after=2),
         "p": style("p", 11.5), "opt": style("opt", 11), "muted": style("muted", 10.5, color=MUTED)}

    def P(text, key="p", indent=0):
        st = S[key]
        lines = _wrap(str(text or ""), st.fontName, st.fontSize, width - indent - 16).split("\n")  # frame padding is 6pt a side
        if indent:
            st = ParagraphStyle(f"{key}-i{indent}", parent=st, rightIndent=indent)
        return Paragraph("<br/>".join(escape(l) for l in lines), st)

    def section(label):
        t = Table([[P(label, "h2")]], colWidths=[width])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#" + SOFT)),
                               ("LINEAFTER", (0, 0), (0, -1), 3, colors.HexColor("#" + pal.secondary)),
                               ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        return [Spacer(1, 4 * mm), t, Spacer(1, 3 * mm)]

    story = []
    if logo:
        lb, w, h = _logo_image(logo, 200, 600)
        sc = min(20 * mm / h, 60 * mm / w)
        story.append(Image(lb, width=w * sc, height=h * sc))
        story.append(Spacer(1, 3 * mm))
    story.append(P(doc_title, "h1"))
    info = [x for x in (meta.get("organization") or "", f"إعداد: {meta['author']}" if meta.get("author") else "",
                        f"المستوى: {meta.get('level_label')}" if meta.get("level_label") else "",
                        f"الصفحات {meta['pages'][0]} - {meta['pages'][1]}" if meta.get("pages") else "") if x]
    if info:
        story.append(P(" — ".join(info), "sub"))

    mcq, tf, short = pack.get("mcq") or [], pack.get("true_false") or [], pack.get("short_answer") or []
    n = 0
    if mcq:
        story += section("أولًا: أسئلة الاختيار من متعدد")
        for q in mcq:
            n += 1
            block = [P(f"{n}. {q['question']}", "h3")]
            block += [P(f"({LETTERS[k]}) {o}", "opt", indent=14) for k, o in enumerate(q["options"])]
            story.append(KeepTogether(block + [Spacer(1, 2 * mm)]))
    if tf:
        story += section("ثانيًا: اكتب (صح) أمام العبارة الصحيحة و(خطأ) أمام العبارة الخاطئة")
        for q in tf:
            n += 1
            story.append(P(f"{n}. {q['statement']}   (      )", "p"))
    if short:
        story += section("ثالثًا: أجب عن الأسئلة التالية بإيجاز")
        for q in short:
            n += 1
            line = HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#9AA8B8"), dash=(1, 2), spaceBefore=14)
            story.append(KeepTogether([P(f"{n}. {q['question']}", "h3"), line, HRFlowable(width="100%", thickness=0.6,
                                       color=colors.HexColor("#9AA8B8"), dash=(1, 2), spaceBefore=14, spaceAfter=6)]))

    story.append(PageBreak())
    story.append(P("الإجابات", "h1"))
    story.append(Spacer(1, 3 * mm))
    n = 0
    if mcq:
        story += section("الاختيار من متعدد")
        for q in mcq:
            n += 1
            k = q["answer_index"]
            story.append(P(f"{n}. ({LETTERS[k]}) {q['options'][k]}", "h3"))
            if q.get("explanation"):
                story.append(P(q["explanation"], "muted", indent=14))
    if tf:
        story += section("صواب أم خطأ")
        for q in tf:
            n += 1
            story.append(P(f"{n}. {'صح' if q['answer'] else 'خطأ'}", "h3"))
            if q.get("explanation"):
                story.append(P(q["explanation"], "muted", indent=14))
    if short:
        story += section("الأسئلة القصيرة")
        for q in short:
            n += 1
            story.append(P(f"{n}. {q['question']}", "h3"))
            story.append(P(q.get("answer", ""), "p", indent=14))

    plans = pack.get("strategies") or []
    if plans:
        story.append(PageBreak())
        story.append(P("استراتيجيات التدريس المقترحة", "h1"))
        story.append(P("خطط تنفيذ جاهزة للمعلم مبنية على محتوى الدرس", "sub"))
        for p in plans:
            story += section(f"{p['name']} — {p.get('lesson_title', '')}".strip(" —"))
            if p.get("category"):
                story.append(P(f"الفئة: {p['category']}", "muted"))
            story.append(P("سبب الاختيار:", "h3"))
            story.append(P(p.get("reason", ""), "p", indent=10))
            story.append(P(f"المدة المقترحة: {p.get('duration', '')}", "h3"))
            story.append(P("الأدوات اللازمة: " + "، ".join(p.get("tools") or []), "h3"))
            story.append(P("خطوات التنفيذ:", "h3"))
            for i, st in enumerate(p.get("steps") or [], 1):
                story.append(P(f"{i}. {st}", "p", indent=10))
            if p.get("closing_task"):
                story.append(P("المهمة الختامية للتحقق من الفهم:", "h3"))
                story.append(P(p["closing_task"], "p", indent=10))
    doc.build(story)
    return buf.getvalue()
