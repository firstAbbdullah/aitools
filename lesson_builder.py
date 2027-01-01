import logging
import re

import lesson_local
import pdf_text
import storage
from analyzer import AnalysisError
from teaching_strategies import BY_ID

MAX_PAGES = 30
MAX_CHARS = 90_000
MIN_TEXT = 200
LEVELS = {"beginner": "مبتدئ", "intermediate": "متوسط", "advanced": "متقدم"}
QUIZ_TIMES = (5, 10, 20, 30, 60, 90, 120, 240)
MSG_NO_TEXT = ("تعذر استخراج نص واضح من الصفحات المحددة. تأكد من وضوح الصفحات وجودة المسح، "
               "أو جرّب نطاق صفحات آخر أو نسخة PDF نصية من الكتاب.")
log = logging.getLogger("platform.lesson_builder")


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
        "ai_uid": raw.get("ai_uid") if isinstance(raw.get("ai_uid"), int) else None,
    }


def _snap_time(t) -> int:
    t = _clamp(t, 5, 240, 20)
    return min(QUIZ_TIMES, key=lambda x: abs(x - t))


def _s(v, limit=2000) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:limit]


def _page(v) -> int | None:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if 0 < n < 10000 else None


def _with_page(item: dict, src: dict) -> dict:
    page = _page(src.get("page"))
    if page:
        item["page"] = page
    return item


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
            out["mcq"].append(_with_page({"question": _s(q["question"], 600), "options": opts, "answer_index": idx,
                                          "explanation": _s(q.get("explanation"), 600)}, q))
    for q in pack.get("true_false") or []:
        if _s(q.get("statement")):
            out["true_false"].append(_with_page({"statement": _s(q["statement"], 600), "answer": bool(q.get("answer")),
                                                 "explanation": _s(q.get("explanation"), 600)}, q))
    for q in pack.get("short_answer") or []:
        if _s(q.get("question")):
            out["short_answer"].append(_with_page({"question": _s(q["question"], 600), "answer": _s(q.get("answer"), 1000)}, q))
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


def _generate_local(text: str, opts: dict) -> dict:
    return normalize(lesson_local.generate(text, opts["level"], opts["questions"], opts["slides"]))


def _usable(pack: dict | None) -> bool:
    return bool(pack and (pack.get("mcq") or pack.get("slides")))


def build(files: list[tuple[str, bytes]], raw_options: dict) -> dict:
    if len(files) != 1 or not files[0][0].lower().endswith(".pdf"):
        raise AnalysisError("يرجى رفع ملف PDF واحد للكتاب أو المذكرة.")
    opts = options_from(raw_options)
    name, data = files[0]
    log.info("start file=%s level=%s questions=%d slides=%d range=%s-%s",
             name, opts["level"], opts["questions"], opts["slides"], opts["start"] or "", opts["end"] or "")
    try:
        ext = pdf_text.extract(data, opts["start"], opts["end"], max_pages=MAX_PAGES)
    except AnalysisError:
        raise
    except Exception as exc:  # damaged/encrypted PDF or a reader failure: log the real cause, tell the user plainly
        storage.log_error("lesson_builder.extract", exc, {"file": name, "range": f"{opts['start']}-{opts['end']}"})
        raise AnalysisError("تعذّر قراءة ملف PDF؛ قد يكون تالفًا أو محميًا بكلمة مرور. جرّب حفظه من جديد أو رفع نسخة أخرى.")
    text, s, e, warnings = ext["text"][:MAX_CHARS], ext["start"], ext["end"], ext["warnings"]
    if pdf_text.letters(text) < MIN_TEXT:
        log.warning("no usable text file=%s pages=%s-%s letters=%d ocr_available=%s",
                    name, s, e, pdf_text.letters(text), ext["ocr_available"])
        raise AnalysisError(pdf_text.no_text_message(ext, MSG_NO_TEXT))
    text = lesson_local.drop_contents(text, warnings)
    smart, note = None, ""
    if opts.get("ai_uid"):
        import lesson_ai  # the smart preparation, only when the teacher chose it
        smart, note = lesson_ai.generate(text, opts, opts["ai_uid"])
        if note:
            warnings.insert(0, note)
    try:
        pack = normalize(smart) if smart else _generate_local(text, opts)
    except Exception as exc:
        storage.log_error("lesson_builder.generate", exc, {"file": name, "pages": f"{s}-{e}", "chars": len(text)})
        raise AnalysisError("حدث خلل أثناء إعداد المحتوى من هذا الملف، يرجى المحاولة مرة أخرى أو تجربة نطاق صفحات آخر.")
    if not _usable(pack):
        log.warning("empty result file=%s pages=%s-%s", name, s, e)
        raise AnalysisError("لم يتم العثور على محتوى تعليمي كافٍ في الصفحات المحددة، جرّب نطاق صفحات آخر.")
    if len(pack["mcq"]) + len(pack["true_false"]) + len(pack["short_answer"]) < opts["questions"]:
        warnings.append("عدد الأسئلة الناتجة أقل من المطلوب لقلة المحتوى في الصفحات المحددة، "
                        "يمكنك إضافة أسئلة يدويًا أو توسيع نطاق الصفحات.")
    ocr_pages = sum(1 for p in ext["pages"] if p["method"].startswith("ocr"))
    log.info("done file=%s pages=%s-%s ocr_pages=%d mcq=%d tf=%d short=%d slides=%d quiz=%d strategies=%d",
             name, s, e, ocr_pages, len(pack["mcq"]), len(pack["true_false"]), len(pack["short_answer"]),
             len(pack["slides"]), len(pack["quiz"]), len(pack["strategies"]))
    storage.track("lesson_ai_pack" if smart else "lesson_local")
    if ocr_pages:
        storage.track("lesson_ocr_pages", n=ocr_pages)
    pack.update({"meta": {"file": name, "pages": [s, e], "level": opts["level"], "level_label": LEVELS[opts["level"]],
                          "ocr_pages": ocr_pages, "ai": bool(smart), "ai_ref": (smart or {}).get("ai_ref", "")},
                 "warnings": warnings})
    return pack
