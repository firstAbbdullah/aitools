import io
import re
import unicodedata

from pydantic import BaseModel

import llm
import storage
from analyzer import AnalysisError, _is_reversed, _reverse_rtl
from teaching_strategies import BY_ID, catalog_text

MAX_PAGES = 30
MAX_CHARS = 90_000
MIN_TEXT = 200
LEVELS = {"beginner": "مبتدئ", "intermediate": "متوسط", "advanced": "متقدم"}
QUIZ_TIMES = (5, 10, 20, 30, 60, 90, 120, 240)
MSG_UNAVAILABLE = "خدمة إعداد الدروس غير متاحة حاليًا، يرجى المحاولة لاحقًا أو التواصل مع إدارة المنصة."


class Term(BaseModel):
    term: str
    definition: str


class Lesson(BaseModel):
    title: str
    summary: str
    key_terms: list[Term]


class MCQ(BaseModel):
    question: str
    options: list[str]
    answer_index: int
    explanation: str


class TrueFalse(BaseModel):
    statement: str
    answer: bool
    explanation: str


class ShortQ(BaseModel):
    question: str
    answer: str


class Slide(BaseModel):
    title: str
    bullets: list[str]
    notes: str


class QuizItem(BaseModel):
    question: str
    options: list[str]
    correct: int
    time: int


class StrategyPlan(BaseModel):
    lesson_title: str
    strategy_id: str
    reason: str
    duration: str
    tools: list[str]
    steps: list[str]
    closing_task: str


class LessonPack(BaseModel):
    lessons: list[Lesson]
    mcq: list[MCQ]
    true_false: list[TrueFalse]
    short_answer: list[ShortQ]
    slides: list[Slide]
    quiz: list[QuizItem]
    strategies: list[StrategyPlan]


PROMPT = """أنت مساعد تربوي خبير. حوّل المحتوى التعليمي التالي (من صفحات كتاب أو مذكرة باللغة العربية) إلى حزمة إعداد درس.
اكتب كل المخرجات بالعربية الفصحى الواضحة، واعتمد فقط على المحتوى المقدّم دون اختلاق معلومات خارجه.

المطلوب (مستوى الصعوبة: {level}):
1. lessons: حدّد الدروس/الموضوعات الموجودة في المحتوى (من 1 إلى 5)، لكل درس عنوان وملخص في 2-3 جمل و3-8 مصطلحات مع تعريف قصير لكل منها.
2. بنك الأسئلة ({n_questions} سؤالًا إجمالًا تقريبًا): mcq عددها {n_mcq} (4 خيارات، answer_index يبدأ من 0)، true_false عددها {n_tf}، short_answer عددها {n_short}. لكل سؤال شرح مختصر للإجابة.
3. slides: عرض تقديمي من {n_slides} شريحة بالضبط: شريحة افتتاحية للأهداف، ثم شرائح المحتوى، ثم شريحة ملخص. لكل شريحة عنوان قصير و3-5 نقاط مختصرة (أقل من 15 كلمة للنقطة) وملاحظات شرح للمعلم في 2-4 جمل.
4. quiz: {n_quiz} سؤالًا للمسابقات التفاعلية (Kahoot/Quizizz): السؤال أقل من 110 حرفًا، 4 خيارات قصيرة كل منها أقل من 70 حرفًا، correct رقم الخيار الصحيح من 1 إلى 4 (وزّع مواقع الإجابة الصحيحة)، time بالثواني من (10، 20، 30، 60) حسب الصعوبة.
5. strategies: لكل درس اختر استراتيجية أو اثنتين فقط من المكتبة التالية (استخدم strategy_id كما هو) الأنسب لطبيعة المحتوى ولمستوى الصعوبة:
{catalog}
   ولكل استراتيجية مختارة اكتب خطة جاهزة للمعلم:
   - reason: سبب اختيارها لهذا الدرس تحديدًا (مرتبط بطبيعة المحتوى).
   - duration: المدة المقترحة، tools: الأدوات اللازمة.
   - steps: 4-7 خطوات تنفيذ عملية مملوءة بمفاهيم الدرس وأسئلته وأمثلته الفعلية (اذكر المصطلحات والأسئلة نصًا، لا كلامًا عامًا).
   - closing_task: سؤال أو مهمة ختامية محددة للتحقق من الفهم.

المحتوى:
<<<
{text}
>>>"""


def _clean_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def page_range(total: int, start, end) -> tuple[int, int, list[str]]:
    warnings = []
    try:
        s = int(start) if str(start or "").strip() else 1
        e = int(end) if str(end or "").strip() else total
    except ValueError:
        raise AnalysisError("رقم صفحة البداية أو النهاية غير صحيح.")
    if s < 1 or e < 1 or s > total:
        raise AnalysisError(f"أرقام الصفحات يجب أن تكون بين 1 و{total}.")
    e = min(e, total)
    if e < s:
        raise AnalysisError("صفحة النهاية يجب أن تكون بعد صفحة البداية.")
    if e - s + 1 > MAX_PAGES:
        if str(end or "").strip():
            raise AnalysisError(f"الحد الأقصى {MAX_PAGES} صفحة في الطلب الواحد، يرجى تضييق نطاق الصفحات.")
        e = s + MAX_PAGES - 1
        warnings.append(f"تمت معالجة الصفحات من {s} إلى {e} فقط (الحد الأقصى {MAX_PAGES} صفحة). حدّد نطاقًا آخر لبقية الكتاب.")
    return s, e, warnings


def extract_pages(data: bytes, start=None, end=None) -> tuple[str, bytes, int, int, list[str]]:
    from pypdf import PdfReader, PdfWriter
    try:
        reader = PdfReader(io.BytesIO(data))
        total = len(reader.pages)
    except Exception:
        raise AnalysisError("تعذر فتح ملف PDF، تأكد من أنه سليم وغير محمي بكلمة مرور.")
    if total == 0:
        raise AnalysisError("ملف PDF لا يحتوي على صفحات.")
    s, e, warnings = page_range(total, start, end)
    texts = []
    for i in range(s - 1, e):
        try:
            texts.append(reader.pages[i].extract_text() or "")
        except Exception:
            texts.append("")
    if len("".join(texts).strip()) < MIN_TEXT:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            texts = [(pdf.pages[i].extract_text() or "") for i in range(s - 1, e)]
    text = "\n\n".join(f"[صفحة {s + k}]\n{t}" for k, t in enumerate(texts) if t.strip())
    if text and _is_reversed(text):
        text = _reverse_rtl(text)
    text = _clean_text(text)
    writer = PdfWriter()
    for i in range(s - 1, e):
        writer.add_page(reader.pages[i])
    buf = io.BytesIO()
    writer.write(buf)
    return text[:MAX_CHARS], buf.getvalue(), s, e, warnings


def _clamp(value, lo, hi, default) -> int:
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def options_from(raw: dict) -> dict:
    n_q = _clamp(raw.get("questions"), 5, 40, 15)
    return {
        "level": raw.get("level") if raw.get("level") in LEVELS else "intermediate",
        "questions": n_q,
        "slides": _clamp(raw.get("slides"), 3, 30, 10),
        "start": raw.get("start_page"),
        "end": raw.get("end_page"),
    }


def _snap_time(t) -> int:
    t = _clamp(t, 5, 240, 20)
    return min(QUIZ_TIMES, key=lambda x: abs(x - t))


def _s(v, limit=2000) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:limit]


def normalize(pack: dict) -> dict:
    pack = pack or {}
    out = {"lessons": [], "mcq": [], "true_false": [], "short_answer": [], "slides": [], "quiz": [], "strategies": []}
    for l in pack.get("lessons") or []:
        out["lessons"].append({"title": _s(l.get("title"), 200), "summary": _s(l.get("summary")),
                               "key_terms": [{"term": _s(t.get("term"), 120), "definition": _s(t.get("definition"), 400)}
                                             for t in l.get("key_terms") or [] if _s(t.get("term"))]})
    for q in pack.get("mcq") or []:
        opts = [_s(o, 300) for o in (q.get("options") or []) if _s(o)][:4]
        if _s(q.get("question")) and len(opts) >= 2:
            idx = _clamp(q.get("answer_index"), 0, len(opts) - 1, 0)
            out["mcq"].append({"question": _s(q["question"], 600), "options": opts, "answer_index": idx,
                               "explanation": _s(q.get("explanation"), 600)})
    for q in pack.get("true_false") or []:
        if _s(q.get("statement")):
            out["true_false"].append({"statement": _s(q["statement"], 600), "answer": bool(q.get("answer")),
                                      "explanation": _s(q.get("explanation"), 600)})
    for q in pack.get("short_answer") or []:
        if _s(q.get("question")):
            out["short_answer"].append({"question": _s(q["question"], 600), "answer": _s(q.get("answer"), 1000)})
    for sl in pack.get("slides") or []:
        if _s(sl.get("title")):
            out["slides"].append({"title": _s(sl["title"], 150), "bullets": [_s(b, 300) for b in sl.get("bullets") or [] if _s(b)][:7],
                                  "notes": str(sl.get("notes") or "").strip()[:3000]})
    for q in pack.get("quiz") or []:
        opts = [_s(o, 75) for o in (q.get("options") or []) if _s(o)][:4]
        if _s(q.get("question")) and len(opts) >= 2:
            out["quiz"].append({"question": _s(q["question"], 120), "options": opts,
                                "correct": _clamp(q.get("correct"), 1, len(opts), 1), "time": _snap_time(q.get("time"))})
    for p in pack.get("strategies") or []:
        ref = BY_ID.get(_s(p.get("strategy_id")))
        if not ref:
            continue
        out["strategies"].append({
            "lesson_title": _s(p.get("lesson_title"), 200),
            "strategy_id": ref["id"], "name": ref["name"], "category": ref["category"],
            "reason": _s(p.get("reason"), 1500),
            "duration": _s(p.get("duration"), 100) or ref["duration"],
            "tools": [_s(t, 200) for t in p.get("tools") or [] if _s(t)] or list(ref["tools"]),
            "steps": [_s(t, 800) for t in p.get("steps") or [] if _s(t)] or list(ref["steps"]),
            "closing_task": _s(p.get("closing_task"), 800),
        })
    return out


def build(files: list[tuple[str, bytes]], raw_options: dict) -> dict:
    if len(files) != 1 or not files[0][0].lower().endswith(".pdf"):
        raise AnalysisError("يرجى رفع ملف PDF واحد للكتاب أو المذكرة.")
    if not llm.available():
        raise AnalysisError(MSG_UNAVAILABLE)
    opts = options_from(raw_options)
    name, data = files[0]
    text, sub_pdf, s, e, warnings = extract_pages(data, opts["start"], opts["end"])
    n = opts["questions"]
    n_mcq, n_tf = max(2, round(n * 0.5)), max(1, round(n * 0.25))
    prompt = PROMPT.format(level=LEVELS[opts["level"]], n_questions=n, n_mcq=n_mcq, n_tf=n_tf,
                           n_short=max(1, n - n_mcq - n_tf), n_slides=opts["slides"], n_quiz=min(n, 30),
                           catalog=catalog_text(), text=text if len(text) >= MIN_TEXT else "(المحتوى مرفق كملف PDF)")
    try:
        if len(text) >= MIN_TEXT:
            contents = [prompt]
        else:
            from google.genai import types
            contents = [types.Part.from_bytes(data=sub_pdf, mime_type="application/pdf"), prompt]
        pack = normalize(llm.generate_json(contents, LessonPack, temperature=0.4))
    except AnalysisError:
        raise
    except Exception as exc:
        storage.log_error("lesson_builder.generate", exc, {"file": name, "pages": f"{s}-{e}"})
        raise AnalysisError("تعذر إعداد المحتوى من هذا الملف حاليًا، يرجى المحاولة مرة أخرى بعد قليل.")
    if not (pack["mcq"] or pack["slides"]):
        raise AnalysisError("لم يتم العثور على محتوى تعليمي كافٍ في الصفحات المحددة، جرّب نطاق صفحات آخر.")
    pack.update({"meta": {"file": name, "pages": [s, e], "level": opts["level"], "level_label": LEVELS[opts["level"]]},
                 "warnings": warnings})
    return pack
