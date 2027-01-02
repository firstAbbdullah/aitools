"""معد الأسئلة: the teacher uploads the school's own exam form (Word), writes or dictates the questions, and gets
the form back with the questions in it, as Word and as PDF.

The questions go where the form has a line that only says «الأسئلة»; without one they go after the form's content
(its header, the student's name box…). Questions come in parts, as on a school exam: «السؤال الأول: اختر الإجابة
الصحيحة» with its numbered items, then «السؤال الثاني: …». Three kinds: multiple choice (أ ب ج د), true or false
with brackets for the mark, and written answers with lines to write on.

Nothing the teacher sends is trusted: the form is copied without links to outside files (doc_convert._safe_docx),
and every text is cut to its length and written as plain text runs.
"""
import json
import logging
import os
import re
import secrets
from pathlib import Path

import safety
import storage
import tempfiles
from analyzer import AnalysisError

log = logging.getLogger("platform.exam_builder")

MAX_MB = 50
MAX_PARTS = 12             # «السؤال الأول» … «السؤال الثاني عشر»
MAX_ITEMS = 60             # items in one part
MAX_TOTAL_ITEMS = 200
MAX_TEXT = 1200            # one question
MAX_CHOICE = 300
MAX_CHOICES = 6
MAX_LINES = 15             # answer lines under a written question
MAX_TITLE = 120
CACHE_TTL = 3 * 3600
CACHE_MAX_BYTES = 300 * 1024 * 1024
CACHE_DIR = storage.DATA_DIR / "cache" / "exam_builder"
EXPIRED_MSG = "انتهت صلاحية نموذج الاختبار على الخادم؛ ارفعه مرة أخرى."
DOCX_MEDIA = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MARKER = "الأسئلة"
FONT = "Arial"             # a document made without a form
KINDS = {"mcq": "اختيار من متعدد", "tf": "صح أو خطأ", "essay": "أسئلة مقالية"}
INSTRUCTIONS = {"mcq": "اختر الإجابة الصحيحة فيما يلي",
                "tf": "ضع علامة (✓) أمام العبارة الصحيحة وعلامة (✗) أمام العبارة الخاطئة",
                "essay": "أجب عن الأسئلة التالية"}
CLOSING = "انتهت الأسئلة، مع تمنياتي لكم بالتوفيق والنجاح"
# the head of an exam made without a form: what the school's paper would carry
HEADERS = {"official": "رسمي", "box": "مؤطّر بجدول", "short": "مختصر", "none": "بدون رأس (العنوان فقط)"}
HEAD_FIELDS = {"office": 90, "school": 90, "subject": 60, "grade": 60, "time": 30, "term": 60}
ORDINALS = ("الأول", "الثاني", "الثالث", "الرابع", "الخامس", "السادس", "السابع", "الثامن", "التاسع", "العاشر",
            "الحادي عشر", "الثاني عشر")
LETTERS = ("أ", "ب", "ج", "د", "هـ", "و")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")
_EASTERN = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]")


def _cache() -> tempfiles.Cache:
    return tempfiles.register("exam_builder", CACHE_DIR, CACHE_TTL, CACHE_MAX_BYTES, ("json",))


_cache()


def _path(token, suffix: str) -> Path:
    if not isinstance(token, str) or not _TOKEN_RE.match(token):
        raise ValueError(EXPIRED_MSG)
    path = safety.contained(CACHE_DIR, CACHE_DIR / f"{token}.{suffix}")
    if path is None:
        raise ValueError(EXPIRED_MSG)
    return path


def _meta(token) -> dict:
    path = _path(token, "json")
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(EXPIRED_MSG)
    for p in CACHE_DIR.glob(f"{token}.*"):
        p.touch()
    return meta


def _save_meta(token: str, meta: dict) -> None:
    tempfiles.write_atomic(_path(token, "json"), json.dumps(meta, ensure_ascii=False))


def stem(name: str) -> str:
    s = Path(str(name)).stem.strip() or "اختبار"
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s)[:80]


def eastern(value) -> str:
    return str(value).translate(_EASTERN)


def _clean(value, limit: int) -> str:
    """Plain text of one line or a few: control characters out, spaces tidied, cut to `limit`."""
    if not isinstance(value, str):
        value = "" if value is None or isinstance(value, (dict, list, bool)) else str(value)
    value = _CONTROL.sub("", value).replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in value.split("\n")]
    return "\n".join(ln for ln in lines if ln)[:limit].strip()


def _norm(text: str) -> str:
    """A line's text as compared with the marker: no tatweel, punctuation or hamza differences."""
    t = re.sub(r"[\u0640\s:：«»\"'{}\[\]()<>\-_.…]+", "", text or "")
    return t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")


_MARKER_N = _norm(MARKER)


def marks_text(value) -> str:
    """«درجة واحدة», «درجتان», «٥ درجات», «١٥ درجة», «٢٫٥ درجة» (empty for none)."""
    if value is None or value == "" or isinstance(value, bool):
        return ""
    try:
        x = float(value)
    except (TypeError, ValueError):
        return ""
    if not 0 < x <= 1000:
        return ""
    if x == int(x):
        n = int(x)
        if n == 1:
            return "درجة واحدة"
        if n == 2:
            return "درجتان"
        return f"{eastern(n)} درجات" if 3 <= n <= 10 else f"{eastern(n)} درجة"
    return f"{eastern(f'{x:g}').replace('.', '٫')} درجة"


# ---------------------------------------------------------------- the questions sent by the page

def parse(payload: dict) -> dict:
    """The exam from the page: {"title", "closing", "digits", "parts": [{"type", "title", "marks", "items": [...]}]},
    checked and cut to the limits. Empty items and parts are left out."""
    payload = payload if isinstance(payload, dict) else {}
    parts_in = payload.get("parts")
    if not isinstance(parts_in, list) or not parts_in:
        raise AnalysisError("أضف سؤالًا واحدًا على الأقل.")
    if len(parts_in) > MAX_PARTS:
        raise AnalysisError(f"الحد {MAX_PARTS} سؤالًا رئيسيًا في الاختبار.")
    parts, total = [], 0
    for part in parts_in:
        if not isinstance(part, dict):
            continue
        kind = part.get("type") if part.get("type") in KINDS else "essay"
        items_in = part.get("items") if isinstance(part.get("items"), list) else []
        if len(items_in) > MAX_ITEMS:
            raise AnalysisError(f"الحد {MAX_ITEMS} فقرة في السؤال الواحد.")
        items = []
        for it in items_in:
            if not isinstance(it, dict):
                continue
            text = _clean(it.get("text"), MAX_TEXT)
            if not text:
                continue
            item = {"text": text}
            if kind == "mcq":
                raw = it.get("choices") if isinstance(it.get("choices"), list) else []
                kept = [(k, c) for k, c in enumerate(_clean(c, MAX_CHOICE).replace("\n", " ") for c in raw[:MAX_CHOICES]) if c]
                if len(kept) < 2:
                    raise AnalysisError(f"السؤال «{text[:40]}» يحتاج خيارين على الأقل.")
                item["choices"] = [c for _, c in kept]
                a = it.get("answer")  # the teacher's correct choice, counted among those kept (for the answer key)
                ok = isinstance(a, int) and not isinstance(a, bool)
                item["answer"] = next((i for i, (k, _) in enumerate(kept) if ok and k == a), None)
            elif kind == "tf":
                item["answer"] = it.get("answer") if isinstance(it.get("answer"), bool) else None
            elif kind == "essay":
                lines = it.get("lines")
                item["lines"] = lines if isinstance(lines, int) and not isinstance(lines, bool) and 0 <= lines <= MAX_LINES else 3
            items.append(item)
        if not items:
            continue
        total += len(items)
        if total > MAX_TOTAL_ITEMS:
            raise AnalysisError(f"الحد {MAX_TOTAL_ITEMS} فقرة في الاختبار كله.")
        parts.append({"type": kind, "title": _clean(part.get("title"), 300).replace("\n", " ") or INSTRUCTIONS[kind],
                      "marks": marks_text(part.get("marks")), "marks_value": _marks_value(part.get("marks")),
                      "items": items})
    if not parts:
        raise AnalysisError("اكتب نص سؤال واحد على الأقل.")
    closing = payload.get("closing")
    raw_head = payload.get("header") if isinstance(payload.get("header"), dict) else {}
    header = {k: _clean(raw_head.get(k), n).replace("\n", " ") for k, n in HEAD_FIELDS.items()}
    header["kind"] = raw_head.get("kind") if raw_head.get("kind") in HEADERS else "none"
    header["marks"] = raw_head.get("marks") is not False
    return {"header": header,
            "title": _clean(payload.get("title"), MAX_TITLE).replace("\n", " "),
            "closing": CLOSING if closing is None else _clean(closing, 200).replace("\n", " "),
            "digits": "latin" if payload.get("digits") == "latin" else "eastern",
            "parts": parts}


def _marks_value(value) -> float:
    return float(value) if marks_text(value) else 0.0


# ---------------------------------------------------------------- the form

def start(files: list, options: dict) -> dict:
    """Keep the uploaded form under a new token; say whether it has the «الأسئلة» line."""
    if len(files) != 1:
        raise AnalysisError("ارفع نموذج الاختبار: ملف Word واحد.")
    name, src = files[0]
    suffix = Path(str(name)).suffix.lower()
    if suffix == ".doc":
        raise AnalysisError("النموذج بصيغة Word القديمة (doc)؛ افتحه في Word واحفظه بصيغة docx ثم ارفعه.")
    if suffix != ".docx":
        raise AnalysisError("نموذج الاختبار يكون ملف Word بصيغة docx.")
    import doc_convert
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tempfiles.sweep(_cache())
    token = secrets.token_urlsafe(24)
    work = CACHE_DIR / f".in-{secrets.token_hex(8)}.part"
    try:
        if isinstance(src, Path):
            os.replace(src, work)
        else:
            tempfiles.write_atomic(work, bytes(src))
        form = _path(token, "form.docx")
        doc_convert._safe_docx(work, form)
        try:
            doc = _open(form)
        except AnalysisError:
            form.unlink(missing_ok=True)
            raise
    finally:
        work.unlink(missing_ok=True)
    marker = _find_marker(doc) is not None
    lines = [t for t in (p.text.strip() for p in _all_paragraphs(doc)) if t][:8]
    meta = {"name": Path(str(name)).name[:200], "stem": stem(name), "marker": marker, "out": None}
    _save_meta(token, meta)
    log.info("form uploaded marker=%s", marker)
    return {"token": token, "name": meta["name"], "marker": marker, "lines": [ln[:120] for ln in lines]}


def _open(path: Path):
    import docx
    try:
        return docx.Document(str(path))
    except Exception:
        raise AnalysisError("تعذّر فتح نموذج Word؛ قد يكون تالفًا أو محميًا بكلمة مرور. احفظه من جديد ثم ارفعه.")


def _all_paragraphs(doc):
    from docx.oxml.ns import qn
    from docx.text.paragraph import Paragraph
    return [Paragraph(p, doc._body) for p in doc.element.body.iter(qn("w:p"))]


def _find_marker(doc):
    for p in _all_paragraphs(doc):
        if _norm(p.text) == _MARKER_N:
            return p
    return None


# ---------------------------------------------------------------- writing the questions

FIRST_GAP = 26       # points between the form's head and the first question
SIDE_GAP = 425       # twips (0.75 cm) on each side of a line on the page
SIDE_GAP_CELL = 170  # inside a table cell of the form, which has its own margins


class _Writer:
    """Paragraphs and tables written at the end of the body, moved to their place once all are written."""

    def __init__(self, doc, font: str | None, size: float, in_cell: bool, width_emu: int, digits: str):
        self.doc, self.font, self.size, self.in_cell, self.width = doc, font, size, in_cell, width_emu
        self.digits = digits
        self.made = []
        # room on both sides of every line, so a question never starts or ends on the form's frame or border
        self.gap = SIDE_GAP_CELL if in_cell else SIDE_GAP

    def num(self, n) -> str:
        return eastern(n) if self.digits == "eastern" else str(n)

    def _el(self, tag, **attrs):
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        e = OxmlElement(tag)
        for k, v in attrs.items():
            e.set(qn(f"w:{k}"), str(v))
        return e

    def run(self, p, text: str, bold=False, size=None, color: str | None = None, box: str | None = None):
        r = p.add_run()
        rpr = r._r.get_or_add_rPr()
        if self.font:
            rpr.append(self._el("w:rFonts", ascii=self.font, hAnsi=self.font, cs=self.font))
        if bold:
            rpr.append(self._el("w:b"))
            rpr.append(self._el("w:bCs"))
        if color:
            rpr.append(self._el("w:color", val=color))
        if box:  # a frame around the words (the answer key's correct choice)
            rpr.append(self._el("w:bdr", val="single", sz=12, space=1, color=box))
        half = int(round((size or self.size) * 2))
        rpr.append(self._el("w:sz", val=half))
        rpr.append(self._el("w:szCs", val=half))
        rpr.append(self._el("w:rtl"))
        lines = text.split("\n")
        for i, ln in enumerate(lines):
            if i:
                r.add_break()
            for k, piece in enumerate(ln.split("\t")):
                if k:
                    r.add_tab()
                if piece:
                    r.add_text(piece)
        return r

    def rich(self, p, text: str, bold=False, size=None, color: str | None = None, box: str | None = None):
        """Text whose «$…$» parts are equations (mathtext.py): runs and m:oMath side by side in the paragraph."""
        import mathtext
        for kind, piece in mathtext.split(text):
            if kind == "text":
                self.run(p, piece, bold=bold, size=size, color=color, box=box)
            else:
                p._p.append(mathtext.omml(piece, self.font, size or self.size, bold))

    def para(self, container=None, align=None, before=0.0, after=4.0, keep_next=False, indent=0.0,
             tab: str | None = None, line: float | None = None):
        p = (container or self.doc).add_paragraph()
        if container is None:
            self.made.append(p._p)
        ppr = p._p.get_or_add_pPr()
        for child in list(ppr):
            ppr.remove(child)
        if keep_next:
            ppr.append(self._el("w:keepNext"))
        if tab:  # one stop at the line's far end (the left of a right-to-left line), "dot" for a writing line
            tabs = self._el("w:tabs")
            room = 40 if tab == "dot" else 1100  # the brackets after the stop need their own width
            pos = int(self.width / 635) - self.gap - room  # inside the line's end, which the gap moved in
            tabs.append(self._el("w:tab", val="left", leader=tab, pos=max(pos, 1000)))
            ppr.append(tabs)
        ppr.append(self._el("w:bidi"))
        sp = {"before": int(before * 20), "after": int(after * 20)}
        if line:
            sp |= {"line": int(line * 20), "lineRule": "exact"}
        ppr.append(self._el("w:spacing", **sp))
        ppr.append(self._el("w:ind", left=self.gap + int(indent * 20), right=self.gap))
        if align:
            ppr.append(self._el("w:jc", val=align))
        return p

    def table(self, rows: list[list[str]], widths: list[float], borders=True, shade: set | None = None,
              bold: set | None = None, align="center", size=None, gap=True):
        """A table across the line (first column on the right): rows of cell texts (\\n for lines), widths as
        parts of the line, `shade` and `bold` sets of (row, col), with -1 for a whole row or column."""
        from docx.oxml.ns import qn
        tw = int(self.width / 635) - (2 * self.gap if gap else 0)
        t = self.doc.add_table(rows=len(rows), cols=len(widths))
        self.made.append(t._tbl)
        tblpr = t._tbl.tblPr
        for child in list(tblpr):
            tblpr.remove(child)
        tblpr.append(self._el("w:bidiVisual"))
        tblpr.append(self._el("w:tblW", w=tw, type="dxa"))
        if gap:
            tblpr.append(self._el("w:tblInd", w=self.gap, type="dxa"))
        b = self._el("w:tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            b.append(self._el(f"w:{side}", val="single" if borders else "nil", sz=8, space=0, color="000000"))
        tblpr.append(b)
        tblpr.append(self._el("w:tblLayout", type="fixed"))
        total = sum(widths)
        cols = [int(tw * x / total) for x in widths]
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        for gc, wd in zip(t._tbl.tblGrid.findall(f"{ns}gridCol"), cols):
            gc.set(f"{ns}w", str(wd))
        shade, bold = shade or set(), bold or set()
        for r, row in enumerate(rows):
            t.rows[r]._tr.get_or_add_trPr().append(self._el("w:cantSplit"))
            for c, text in enumerate(row):
                cell = t.cell(r, c)
                tcpr = cell._tc.get_or_add_tcPr()
                tcpr.append(self._el("w:tcW", w=cols[c], type="dxa"))
                if (r, c) in shade or (-1, c) in shade or (r, -1) in shade:
                    tcpr.append(self._el("w:shd", val="clear", color="auto", fill="E7E7E7"))
                tcpr.append(self._el("w:vAlign", val="center"))
                first = cell.paragraphs[0]
                for k, ln in enumerate(str(text).split("\n")):
                    p = self.para(cell, align=align, after=1, before=1)
                    p._p.get_or_add_pPr().find(qn("w:ind")).set(qn("w:left"), "40")
                    p._p.get_or_add_pPr().find(qn("w:ind")).set(qn("w:right"), "40")
                    first._p.addprevious(p._p)
                    if ln:
                        self.rich(p, ln, bold=(r, c) in bold or (-1, c) in bold or (r, -1) in bold, size=size)
                first._p.getparent().remove(first._p)
        return t

    def choices_table(self, choices: list[str], right: int | None = None):
        """Short choices side by side in one borderless row (أ on the right)."""
        n = len(choices)
        t = self.doc.add_table(rows=1, cols=n)
        self.made.append(t._tbl)
        tblpr = t._tbl.tblPr
        for child in list(tblpr):
            tblpr.remove(child)
        tw = int(self.width / 635) - 2 * self.gap
        tblpr.append(self._el("w:bidiVisual"))
        tblpr.append(self._el("w:tblW", w=tw, type="dxa"))
        tblpr.append(self._el("w:tblInd", w=self.gap, type="dxa"))
        borders = self._el("w:tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            borders.append(self._el(f"w:{side}", val="nil"))
        tblpr.append(borders)
        tblpr.append(self._el("w:tblLayout", type="fixed"))
        for gc in t._tbl.tblGrid.findall("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}gridCol"):
            gc.set("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}w", str(tw // n))
        trpr = t.rows[0]._tr.get_or_add_trPr()
        trpr.append(self._el("w:cantSplit"))
        for i, c in enumerate(choices):
            cell = t.cell(0, i)
            tcpr = cell._tc.get_or_add_tcPr()
            tcpr.append(self._el("w:tcW", w=tw // n, type="dxa"))
            mark = KEY_INK if i == right else None
            if mark:  # the whole cell framed, so a choice on two lines keeps one frame
                bd = self._el("w:tcBorders")
                for side in ("top", "left", "bottom", "right"):
                    bd.append(self._el(f"w:{side}", val="single", sz=12, space=0, color=mark))
                tcpr.append(bd)
            first = cell.paragraphs[0]
            p = self.para(cell, after=2)
            first._p.addprevious(p._p)
            first._p.getparent().remove(first._p)
            self.run(p, f"{LETTERS[i]}) ", bold=True, color=mark)
            self.rich(p, c, bold=mark is not None, color=mark)


KEY_INK = "1C7349"   # the correct answer in the answer key
KEY_NOTE = "8A8177"  # the key's notes: no answer set, marked by the teacher
KEY_STAMP = "B02A22"


def _key_stamp(w) -> None:
    """«نموذج الإجابة» in a red frame at the top, so the key is never handed out as the paper."""
    p = w.para(align="left", after=4)
    w.run(p, "  نموذج الإجابة  ", bold=True, size=w.size + 2, color=KEY_STAMP, box=KEY_STAMP)


def _width(doc) -> int:
    s = doc.sections[-1]
    try:
        return int(s.page_width - s.left_margin - s.right_margin)
    except TypeError:
        return 6 * 914400


def _marker_style(marker):
    """The font and size of the form's «الأسئلة» line, kept for the questions."""
    font, size = None, None
    for r in marker.runs:
        rpr = r._r.rPr
        if rpr is None:
            continue
        fonts = rpr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}rFonts")
        if fonts is not None and font is None:
            ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            font = fonts.get(ns + "cs") or fonts.get(ns + "ascii")
        for tag in ("szCs", "sz"):
            e = rpr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}" + tag)
            if e is not None and size is None:
                try:
                    size = int(e.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val")) / 2
                except (TypeError, ValueError):
                    pass
    return font, size


def _is_empty(p_el) -> bool:
    from docx.oxml.ns import qn
    if p_el.tag != qn("w:p"):
        return False
    if "".join(t.text or "" for t in p_el.iter(qn("w:t"))).strip():
        return False
    for tag in ("w:drawing", "w:pict", "w:object", "w:sectPr", "w:br"):
        if next(p_el.iter(qn(tag)), None) is not None:
            return False
    return True


def _marks_cell(x: float, w) -> str:
    if not x:
        return ""
    return w.num(int(x)) if x == int(x) else w.num(f"{x:g}").replace(".", "٫")


def _office(name: str) -> str:
    if not name:
        return ""
    return name if name.startswith("إدارة") else f"إدارة التعليم {name}"


def _head(w, exam: dict, size: float) -> None:
    """The head of an exam made without a form (HEADERS): who it is from, the subject, the student's line and
    the table of marks."""
    h, kind = exam["header"], exam["header"]["kind"]
    title = exam["title"] or (f"اختبار مادة {h['subject']}" if h["subject"] else "اختبار")
    total = sum(p["marks_value"] for p in exam["parts"])
    if kind == "short":
        w.run(w.para(align="center", after=6), title, bold=True, size=size + 4)
        rows = [["اسم الطالب:", "", "الصف:", h["grade"]],
                ["المادة:", h["subject"], "الدرجة:", f"/ {_marks_cell(total, w)}" if total else ""]]
        w.table(rows, [1.1, 3, 0.8, 1.6], shade={(-1, 0), (-1, 2)}, bold={(-1, 0), (-1, 2)}, size=size)
    else:
        boxed = kind == "box"
        ministry = "\n".join(x for x in ("المملكة العربية السعودية", "وزارة التعليم", _office(h["office"]),
                                          h["school"]) if x)
        facts = "\n".join(f"{label}: {h[k]}" for k, label in (("subject", "المادة"), ("grade", "الصف"),
                                                                ("time", "الزمن")) if h[k])
        middle = title + (f"\n{h['term']}" if h["term"] else "")
        w.table([[ministry, middle, facts]], [1.3, 1.6, 1.3], borders=boxed, shade={(0, 1)} if boxed else set(),
                bold={(0, 0), (0, 1)}, size=size - 1)
        if not boxed:  # a double rule under the head
            p = w.para(after=6)
            bdr = w._el("w:pBdr")
            bdr.append(w._el("w:bottom", val="double", sz=6, space=1, color="000000"))
            p._p.get_or_add_pPr().insert(0, bdr)
        else:
            w.para(after=0)
        w.table([["اسم الطالب: ..............................................................",
                  "رقم الجلوس: ................"]], [3, 1.3], borders=boxed, align="right", size=size)
        if h["marks"] and exam["parts"]:
            w.para(after=0)
            names = [f"السؤال {ORDINALS[i]}" for i in range(len(exam["parts"]))]
            rows = [["", *names, "المجموع"], ["الدرجة", *[""] * len(names), ""],
                    ["من", *[_marks_cell(p["marks_value"], w) for p in exam["parts"]], _marks_cell(total, w)]]
            w.table(rows, [1.2, *[1] * len(names), 1.2], shade={(0, -1), (-1, 0)}, bold={(0, -1), (-1, 0)},
                    size=size - 2)
    w.para(after=6)


def write(exam: dict, form: Path | None, dest: Path, key: bool = False) -> dict:
    """The exam written into the form (or a plain document), saved to `dest`. Returns facts for the summary.
    `key`: the answer key, the same paper with the correct answers marked."""
    import docx
    import mathtext
    from docx.oxml.ns import qn
    doc = _open(form) if form is not None else docx.Document()
    marker = _find_marker(doc) if form is not None else None
    font, size = (_marker_style(marker) if marker is not None else (None, None))
    if form is None:
        font = FONT
        sect = doc.sections[0]
        from docx.shared import Mm
        sect.page_width, sect.page_height = Mm(210), Mm(297)
        sect.left_margin = sect.right_margin = Mm(18)
        sect.top_margin = sect.bottom_margin = Mm(16)
        bidi = sect._sectPr.makeelement(qn("w:bidi"), {})
        grid = sect._sectPr.find(qn("w:docGrid"))
        (grid.addprevious if grid is not None else sect._sectPr.append)(bidi)
    size = min(max(size or 13, 10), 20)
    in_cell = marker is not None and any(a.tag == qn("w:tc") for a in marker._p.iterancestors())
    w = _Writer(doc, font, size, in_cell, _width(doc), exam["digits"])
    if key:
        _key_stamp(w)

    if form is None and exam["header"]["kind"] != "none":
        _head(w, exam, size)
    elif form is None and exam["title"]:
        w.run(w.para(align="center", after=10), exam["title"], bold=True, size=size + 5)
    elif marker is None:
        w.para(after=6)  # a little room under the form's content
    items = 0
    for n, part in enumerate(exam["parts"]):
        head = w.para(before=8 if n else FIRST_GAP, after=4, keep_next=True)
        w.run(head, f"السؤال {ORDINALS[n]}: ", bold=True, size=size + 1)
        w.run(head, part["title"], bold=True, size=size + 1)
        if part["marks"]:
            w.run(head, f"  ({part['marks']})", bold=True, size=size)
        if key and part["type"] == "essay":
            w.run(head, "  (يصححه المعلم)", size=size - 2, color=KEY_NOTE)
        for i, item in enumerate(part["items"], 1):
            items += 1
            label = f"{w.num(i)}- "
            if part["type"] == "tf":
                p = w.para(after=3, indent=6, tab="none")
                w.run(p, label, bold=True)
                w.rich(p, item["text"])
                a = item.get("answer") if key else None
                if key and a is None:
                    w.run(p, "  (بدون جواب محدد)", size=size - 3, color=KEY_NOTE)
                w.run(p, "\t")
                if a is None:
                    w.run(p, "(        )", bold=True)
                else:
                    w.run(p, "(   ", bold=True)
                    w.run(p, "✓" if a else "✗", bold=True, color=KEY_INK)
                    w.run(p, "   )", bold=True)
                continue
            q = w.para(after=2, indent=6, keep_next=True)
            w.run(q, label, bold=True)
            w.rich(q, item["text"])
            if part["type"] == "mcq":
                right = item.get("answer") if key else None
                if key and right is None:
                    w.run(q, "  (بدون جواب محدد)", size=size - 3, color=KEY_NOTE)
                short = all(len(mathtext.plain(c)) <= 24 for c in item["choices"]) and len(item["choices"]) <= 4
                if short and not in_cell:
                    w.choices_table(item["choices"], right)
                else:
                    for k, c in enumerate(item["choices"]):
                        p = w.para(after=1, indent=22, keep_next=k < len(item["choices"]) - 1)
                        mark = KEY_INK if k == right else None
                        w.run(p, f"{LETTERS[k]}) ", bold=True, color=mark)
                        w.rich(p, c, bold=mark is not None, color=mark)
                        if mark:
                            w.run(p, "  ✓", bold=True, color=mark)
                w.para(after=2, line=6)
            else:
                for k in range(item["lines"]):
                    p = w.para(after=0, indent=22, tab="dot", line=size * 2.2, keep_next=k < item["lines"] - 1)
                    w.run(p, "\t")
                w.para(after=2, line=6)
    if exam["closing"]:
        end = w.para(align="center", before=14, after=0 if in_cell else 12)
        if not in_cell:  # at the foot of the last page, however far down the last question ends
            ppr = end._p.get_or_add_pPr()
            frame = w._el("w:framePr", w=int(w.width / 635), hAnchor="margin", vAnchor="margin",
                          xAlign="center", yAlign="bottom", wrap="around")
            ppr.insert(0, frame)
        w.run(end, exam["closing"], bold=True)

    body = doc.element.body
    if marker is not None:
        for el in w.made:
            body.remove(el)
            marker._p.addprevious(el)
        marker._p.getparent().remove(marker._p)
    else:
        # the questions follow the form's last content, not its trailing empty lines
        first = w.made[0]
        prev = first.getprevious()
        while prev is not None and _is_empty(prev) and prev.getprevious() is not None:
            gone, prev = prev, prev.getprevious()
            body.remove(gone)
        # a section break or sectPr is kept at the very end
        sect = body.find(qn("w:sectPr"))
        if sect is not None:
            body.remove(sect)
            body.append(sect)
    tmp = dest.with_name(f".{dest.name}.{secrets.token_hex(4)}.part")
    doc.save(str(tmp))
    os.replace(tmp, dest)
    total = sum(p["marks_value"] for p in exam["parts"])
    return {"parts": len(exam["parts"]), "items": items, "total": total, "marker": marker is not None}


# ---------------------------------------------------------------- build, preview and download

def build(payload: dict) -> dict:
    """Write the exam (into the uploaded form when there is one); returns the token of the files to download."""
    payload = payload if isinstance(payload, dict) else {}
    exam = parse(payload)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    token = payload.get("token")
    if token:
        meta = _meta(token)
        form = _path(token, "form.docx")
        if not form.is_file():
            raise ValueError(EXPIRED_MSG)
    else:
        tempfiles.sweep(_cache())
        token, form = secrets.token_urlsafe(24), None
        meta = {"name": "", "stem": "", "marker": False, "out": None}
    name = stem(exam["title"]) if exam["title"] else (meta["stem"] or "اختبار")
    facts = write(exam, form, _path(token, "out.docx"))
    write(exam, form, _path(token, "key.docx"), key=True)
    _path(token, "out.pdf").unlink(missing_ok=True)
    _path(token, "key.pdf").unlink(missing_ok=True)
    meta["out"] = {"name": name, **facts}
    _save_meta(token, meta)
    log.info("exam built parts=%d items=%d form=%s", facts["parts"], facts["items"], form is not None)
    return {"token": token, **_facts(meta)}


def _facts(meta: dict) -> dict:
    out = meta["out"]
    facts = [["الأسئلة الرئيسية", str(out["parts"])], ["الفقرات", str(out["items"])]]
    if out["total"]:
        facts.append(["مجموع الدرجات", f"{out['total']:g}"])
    warnings = []
    if meta["name"] and not out["marker"]:
        warnings.append("لم نجد في النموذج سطرًا مكتوبًا فيه «الأسئلة»، فوُضعت الأسئلة بعد محتوى النموذج.")
    return {"name": out["name"], "facts": facts, "warnings": warnings}


def _built(payload) -> tuple[str, dict]:
    payload = payload if isinstance(payload, dict) else {}
    token = payload.get("token")
    meta = _meta(token)
    if not meta.get("out") or not _path(token, "out.docx").is_file():
        raise ValueError("جهّز الاختبار أولًا.")
    return token, meta


def pdf(token: str, which: str = "out") -> Path:
    """The Word file laid out as PDF by LibreOffice (once per build); `which`: "out" the paper, "key" its answer key."""
    import doc_convert
    out = _path(token, f"{which}.pdf")
    if not out.is_file():
        if not doc_convert.word_available():
            raise ValueError("تحويل الملف إلى PDF غير متاح الآن؛ نزّله بصيغة Word.")
        doc_convert.docx_preview(_path(token, f"{which}.docx"), out)
    return out


def output(payload: dict, fmt: str) -> tuple[Path, str, str, dict]:
    token, meta = _built(payload)
    info = _facts(meta)
    summary = {"facts": info["facts"], "warnings": info["warnings"]}
    if fmt == "docx":
        return _path(token, "out.docx"), f"{info['name']}.docx", DOCX_MEDIA, summary
    if fmt == "pdf":
        return pdf(token), f"{info['name']}.pdf", "application/pdf", summary
    if fmt in ("key-docx", "key-pdf"):  # the answer key, written with the paper at each build
        if not _path(token, "key.docx").is_file():
            raise ValueError("جهّز الاختبار مرة ثانية لتنزيل نموذج الإجابة.")
        name = f"{info['name']} - نموذج الإجابة"
        if fmt == "key-docx":
            return _path(token, "key.docx"), f"{name}.docx", DOCX_MEDIA, summary
        return pdf(token, "key"), f"{name}.pdf", "application/pdf", summary
    raise ValueError("صيغة غير مدعومة؛ التنزيل بصيغة Word أو PDF.")
