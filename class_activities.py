import logging
import random
import re

import lesson_local
import pdf_text
import storage
from analyzer import AnalysisError, norm

log = logging.getLogger("platform.class_activities")

MAX_PAGES = 30
MAX_CHARS = 60_000
MIN_LETTERS = 60
MAX_CARDS = 24
MAX_TF = 10
MAX_MATCH = 8
MODES = {"groups": "مجموعات صغيرة", "pairs": "ثنائيات", "whole": "نشاط صفي شامل"}
TEAM_WORD = {"groups": "المجموعة", "pairs": "الفريق", "whole": "الفريق"}
ORD = ["الأولى", "الثانية", "الثالثة", "الرابعة", "الخامسة", "السادسة", "السابعة", "الثامنة", "التاسعة", "العاشرة"]
LETTERS = ["أ", "ب", "ج", "د", "هـ", "و", "ز", "ح", "ط", "ي"]
CARD_KINDS = ("مفهوم", "سؤال", "أكمل", "تطبيق")

_Q_PREFIX = re.compile(r"^(?:س|سؤال|السؤال)\s*\d*\s*[:：\-–)/.]\s*")
_A_PREFIX = re.compile(r"^(?:ج|جواب|الجواب|إجابة|الإجابة|الاجابة|اجابة)\s*\d*\s*[:：\-–)/.]\s*")
_INLINE_QA = re.compile(r"^(.{6,200}?[؟?])\s*(?:[-–—:：=]|الإجابة\s*[:：])\s*(.{1,300})$")


def _s(v, limit=600) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:limit]


def _clamp(value, lo, hi, default) -> int:
    try:
        return max(lo, min(hi, int(float(value))))
    except (TypeError, ValueError):
        return default


def options_from(raw: dict) -> dict:
    mode = raw.get("mode") if raw.get("mode") in MODES else "groups"
    return {"title": _s(raw.get("title"), 150), "stage": _s(raw.get("stage"), 150), "mode": mode,
            "teacher": _s(raw.get("teacher"), 80), "organization": _s(raw.get("organization"), 120),
            "duration": _clamp(raw.get("duration"), 10, 120, 40), "groups": _clamp(raw.get("groups"), 2, 10, 4)}


def team_names(mode: str, n: int) -> list[str]:
    word = TEAM_WORD.get(mode, "المجموعة")
    return [f"{word} {ORD[i]}" if word == "المجموعة" else f"{word} {i + 1}" for i in range(n)]


def parse_qa(text: str) -> tuple[list[dict], str]:
    """Pull explicit question/answer pairs typed by the teacher; return them and the remaining text."""
    pairs, rest = [], []
    lines = [l.strip() for l in text.split("\n")]
    i = 0
    while i < len(lines):
        line = lines[i]
        nxt = next((j for j in range(i + 1, len(lines)) if lines[j]), None)
        m = _INLINE_QA.match(line)
        if _Q_PREFIX.match(line) or (line.endswith(("؟", "?")) and len(line) <= 220):
            q = _Q_PREFIX.sub("", line).strip()
            after = lines[nxt] if nxt is not None else ""
            # the next line is the answer when it says so (ج:), or when the teacher wrote the question as «س:» and
            # the answer under it; a line that merely ends with «؟» in a book is followed by anything (a page
            # number, the next paragraph), which must never be shown as its answer
            plain = (_Q_PREFIX.match(line) and not after.endswith(("؟", "?")) and not _Q_PREFIX.match(after)
                     and len(after) <= 300 and pdf_text.letters(after) >= 3 and not lesson_local.FOOTER_LINE.search(after)
                     and not lesson_local._meta_line(after))
            if nxt is not None and (_A_PREFIX.match(after) or plain):
                if pdf_text.letters(q) >= 4:
                    pairs.append({"question": _s(q), "answer": _s(_A_PREFIX.sub("", lines[nxt]))})
                i = nxt + 1
                continue
            if pdf_text.letters(q) >= 4:
                pairs.append({"question": _s(q), "answer": ""})
            i += 1
            continue
        if m and pdf_text.letters(m.group(1)) >= 4:
            pairs.append({"question": _s(m.group(1)), "answer": _s(m.group(2))})
        else:
            rest.append(line)
        i += 1
    return pairs, "\n".join(rest)


def _split_minutes(total: int) -> dict:
    cards = max(5, round(total * 0.3))
    quick = max(5, round(total * 0.25))
    return {"cards": cards, "challenge": max(5, total - cards - quick), "quick": quick}


def _activities(opts: dict, teams: list[str], counts: dict) -> list[dict]:
    mode, n = opts["mode"], len(teams)
    mins = _split_minutes(opts["duration"])
    unit = {"groups": "كل مجموعة", "pairs": "كل ثنائي", "whole": "كل طالب"}[mode]
    card_steps = {
        "groups": [f"وزّع الطلاب على {n} مجموعات، وسلّم كل مجموعة رزمة من البطاقات المقصوصة مقلوبة.",
                   "يسحب أحد أفراد المجموعة بطاقة ويقرأ الوجه الأمامي، ويجيب زميله الذي على يمينه.",
                   "يقلب القارئ البطاقة للتحقق من الإجابة؛ الإجابة الصحيحة تبقى مع المجيب، والخاطئة تعود أسفل الرزمة.",
                   "تتبادل الأدوار في كل دورة حتى تنتهي البطاقات أو الوقت.",
                   "اختم بطلب ذكر أصعب بطاقة من كل مجموعة ومناقشتها مع الصف."],
        "pairs": ["قسّم الطلاب إلى ثنائيات، وأعطِ كل ثنائي مجموعة من البطاقات.",
                  "يسأل الطالب الأول زميله من الوجه الأمامي ويتحقق من الإجابة في الوجه الخلفي، ثم يتبادلان الأدوار.",
                  "يضع كل ثنائي البطاقات التي أخطأ فيها جانبًا لمراجعتها في الجولة الثانية.",
                  "بعد انتهاء الجولة الثانية يشارك بعض الثنائيات بطاقة واحدة أمام الصف ويشرحانها."],
        "whole": ["اعرض بطاقة على الصف (أو اقرأها بصوت مرتفع) واطلب من الطلاب التفكير لمدة 10 ثوانٍ.",
                  "اختر طالبًا عشوائيًا للإجابة، ثم اطلب من الصف الموافقة أو الاعتراض برفع اليد.",
                  "اقلب البطاقة واقرأ الإجابة، وعلّق على الأخطاء الشائعة.",
                  "كرر مع تنويع أنواع البطاقات (مفهوم، سؤال، أكمل، تطبيق)."],
    }[mode]
    challenge_steps = [
        f"اقسم الصف إلى {n} فرق وسجّل أسماءها في جدول النقاط على السبورة أو في الورقة المطبوعة.",
        "اقرأ قواعد اللعب سريعًا قبل البدء، وحدد قائد كل فريق للإجابة.",
        f"نفّذ الجولات بالترتيب؛ في كل جولة يُطرح سؤال مخصص لكل فريق ({'تتشاور المجموعة' if mode == 'groups' else 'يتشاور أفراد الفريق'} لمدة محددة).",
        "إذا أخطأ الفريق ينتقل السؤال للفريق التالي ليحصل على نصف النقاط.",
        "سجّل النقاط بعد كل جولة، وأعلن الترتيب قبل الجولة الأخيرة لزيادة الحماس.",
        "اختم بتكريم الفريق الفائز ومراجعة سؤال لم يُجب عنه أحد."]
    quick_steps = [
        f"اقرأ العبارة بصوت مرتفع، ويرفع {unit} بطاقة (صح) أو (خطأ) خلال 5 ثوانٍ.",
        "عند الاختلاف اطلب من طالبين من الرأيين تبرير الإجابة قبل إعلانها.",
        "صحّح العبارة الخاطئة شفهيًا مع الصف بالرجوع إلى الدرس.",
        f"في نشاط الربط: يصل {unit} كل مفهوم برقمه بالتعريف المناسب بحرفه، ثم تُراجع الإجابات من مفتاح الحل."]
    return [
        {"id": "cards", "name": "بطاقات المراجعة والتحدي",
         "objective": "أن يسترجع الطالب المفاهيم الأساسية ويجيب عن أسئلة الدرس ويطبقها بأمثلة من واقعه.",
         "duration": f"{mins['cards']} دقيقة",
         "materials": [f"بطاقات مطبوعة ومقصوصة ({counts['cards']} بطاقة)", "مقص", "ظرف أو مشبك لكل رزمة"],
         "steps": card_steps},
        {"id": "challenge", "name": "تحدي المجموعات (سباق النقاط)",
         "objective": "أن يتعاون الطلاب في الإجابة عن أسئلة متدرجة الصعوبة ويتنافسوا بروح إيجابية لتثبيت المفاهيم.",
         "duration": f"{mins['challenge']} دقيقة",
         "materials": ["ورقة جدول النقاط", "سبورة أو جهاز عرض", "مؤقت", "ورقة أسئلة المعلم"],
         "steps": challenge_steps},
        {"id": "quick", "name": "صح أم خطأ السريع وربط المفاهيم",
         "objective": "أن يتحقق المعلم سريعًا من فهم الطلاب ويصحح التصورات الخاطئة من خلال النقاش.",
         "duration": f"{mins['quick']} دقيقة",
         "materials": ["بطاقتا (صح) و(خطأ) لكل طالب أو مجموعة", "ورقة نشاط الربط"],
         "steps": quick_steps},
    ]


def _rules(points: list[int]) -> list[str]:
    return [f"لكل جولة قيمة نقاط: {'، '.join(f'الجولة {i + 1} = {p}' for i, p in enumerate(points))}.",
            "يجيب قائد الفريق فقط بعد التشاور، وتُحتسب الإجابة الأولى.",
            "مدة التفكير 30 ثانية للجولة الأولى و45 ثانية لبقية الجولات.",
            "الإجابة الخاطئة تنقل السؤال للفريق التالي بنصف النقاط.",
            "تُخصم نقطة عند الإزعاج أو الإجابة دون إذن، وتُمنح نقطة إضافية للتعاون الواضح.",
            "يفوز الفريق صاحب أعلى مجموع، وعند التعادل يُطرح سؤال فاصل."]


def _deal(pool: list[dict], n: int, per_team: int) -> list[dict]:
    items = []
    for k in range(min(len(pool), n * per_team)):
        items.append(dict(pool[k], team=k % n))
    return items


def generate(text: str, raw_options: dict, seed: int = 11) -> dict:
    opts = options_from(raw_options)
    rng = random.Random(seed)
    qa, rest = parse_qa(text)
    lessons = lesson_local.analyze_lessons(rest)
    if not lessons and not qa:
        raise AnalysisError("لم يتم العثور على محتوى كافٍ لبناء الأنشطة. أضف فقرات الدرس أو مفاهيمه وأسئلته.")
    if lessons:
        mcq, tf, short, _ = lesson_local._questions(lessons, "intermediate", 30, 20, 30, rng)
    else:
        mcq, tf, short = [], [], []
    concepts, seen = [], set()
    for l in lessons:
        for d in l["key_terms"]:
            if norm(d["term"]) not in seen and d["definition"]:
                seen.add(norm(d["term"]))
                concepts.append({"term": _s(d["term"], 120), "definition": _s(d["definition"], 400)})
    defined = {norm(t) for l in lessons for t, _, _ in l["defs"]}
    if len(defined) >= 3:
        concepts = [c for c in concepts if norm(c["term"]) in defined]
    concepts.sort(key=lambda c: norm(c["term"]) not in defined)
    true_defs, seen_defs = [], set()
    for c in concepts:
        if norm(c["term"]) in defined and norm(c["definition"]) not in seen_defs:
            seen_defs.add(norm(c["definition"]))
            true_defs.append(c)
    is_def_cloze = lambda q: re.match(r"^أكمل العبارة: \.+\s+(?:هو|هي|هما|هم)\s", q["question"]) is not None
    short = [q for q in short if not is_def_cloze(q)] + [q for q in short if is_def_cloze(q)]

    cards = []
    for c in true_defs[:8]:
        cards.append({"kind": "مفهوم", "front": f"ما المقصود بـ«{c['term']}»؟", "back": c["definition"]})
    for p in qa:
        cards.append({"kind": "سؤال", "front": p["question"], "back": p["answer"] or "(يُكمل المعلم الإجابة)"})
    for q in [q for q in short if q.get("smart")][:8]:  # «اذكر …»، «ما استخدام …؟»، «لماذا …؟»: what the lesson says
        cards.append({"kind": "سؤال", "front": q["question"], "back": _s(q["answer"], 400)})
    for q in [q for q in short if q["question"].startswith("أكمل العبارة") and not is_def_cloze(q)][:6]:
        cards.append({"kind": "أكمل", "front": q["question"].replace("أكمل العبارة: ", "أكمل: "), "back": q["answer"]})
    for q in short:
        if q["question"].startswith("ماذا تعرف") and len(cards) < MAX_CARDS - 3:
            cards.append({"kind": "سؤال", "front": q["question"], "back": _s(q["answer"], 400)})
    for c in true_defs[:4]:
        cards.append({"kind": "تطبيق", "front": f"اذكر مثالًا تطبيقيًا من حياتك اليومية على «{c['term']}».",
                      "back": f"تُقبل الأمثلة الصحيحة التي تتفق مع المعنى: {c['definition']}"})
    order = {k: i for i, k in enumerate(CARD_KINDS)}
    cards = lesson_local._round_robin([[c for c in cards if c["kind"] == k] for k in CARD_KINDS])[:MAX_CARDS]
    cards.sort(key=lambda c: order[c["kind"]])

    n = opts["groups"]
    teams = team_names(opts["mode"], n)
    per_team = 2 if opts["duration"] >= 45 else 1
    warm = [{"question": p["question"], "options": [], "answer": p["answer"]} for p in qa if p["answer"]]
    warm += [{"question": q["question"], "options": [], "answer": _s(q["answer"], 300)} for q in short
             if q["question"].startswith("أكمل العبارة") and not is_def_cloze(q)]
    warm += [{"question": q["question"], "options": [], "answer": _s(q["answer"], 300)} for q in short
             if q["question"].startswith("عرّف")]
    choice = [{"question": q["question"], "options": q["options"],
               "answer": f"({LETTERS[q['answer_index']]}) {q['options'][q['answer_index']]}"} for q in mcq]
    big = [{"question": f"اشرح «{c['term']}» بأسلوبك واذكر مثالًا عليه.", "options": [], "answer": c["definition"]}
           for c in true_defs]
    big += [{"question": q["question"], "options": [], "answer": _s(q["answer"], 300)} for q in short
            if q["question"].startswith("ماذا تعرف")]
    rounds = []
    for title, pts, pool in (("الجولة الأولى: الإحماء السريع", 1, warm), ("الجولة الثانية: اختر الإجابة", 2, choice),
                             ("الجولة الثالثة: التحدي الكبير", 3, big)):
        if pool:
            rounds.append({"title": title, "points": pts, "items": _deal(pool, n, per_team)})
    tf_items = [{"statement": _s(q["statement"]), "answer": bool(q["answer"]), "explanation": _s(q.get("explanation"))}
                for q in tf][:MAX_TF]
    matching = [{"term": c["term"], "definition": _s(c["definition"], 200)} for c in true_defs[:MAX_MATCH]]

    warnings = []
    if len(cards) < 6:
        warnings.append("المحتوى قصير فظهر عدد قليل من البطاقات؛ يمكنك إضافة بطاقات يدويًا أو إضافة نص أطول.")
    if any(len(r["items"]) < n for r in rounds) or len(rounds) < 3:
        warnings.append("لم تكفِ الأسئلة لكل الفرق في جميع الجولات؛ أكمل الأسئلة الناقصة يدويًا قبل التصدير.")
    if len(matching) < 3:
        warnings.append("عدد المفاهيم المعرّفة قليل لنشاط الربط؛ أضف مفاهيم وتعريفاتها يدويًا.")
    counts = {"cards": len(cards)}
    title = opts["title"] or (lessons[0]["title"] if lessons else "")
    pack = {"header": {"title": title, "stage": opts["stage"], "teacher": opts["teacher"],
                       "organization": opts["organization"], "mode": opts["mode"], "mode_label": MODES[opts["mode"]],
                       "duration": opts["duration"], "groups": n, "teams": teams},
            "concepts": concepts[:12], "activities": _activities(opts, teams, counts), "cards": cards,
            "rules": _rules([r["points"] for r in rounds] or [1, 2, 3]), "rounds": rounds,
            "true_false": tf_items, "matching": matching, "warnings": warnings}
    log.info("generated mode=%s teams=%d qa=%d concepts=%d cards=%d rounds=%s tf=%d match=%d", opts["mode"], n, len(qa),
             len(concepts), len(cards), [len(r["items"]) for r in rounds], len(tf_items), len(matching))
    return pack


# ---------- the smart preparation (lesson_ai): the service writes the items, the dealing and the guide stay here ----------

def _card(c: dict) -> dict:
    kind = c.get("kind") if c.get("kind") in CARD_KINDS else "سؤال"
    return {"kind": kind, "front": _s(c.get("front"), 400), "back": _s(c.get("back"), 500)}


def _open(q: dict) -> dict:
    return {"question": _s(q.get("question")), "options": [], "answer": _s(q.get("answer"), 300)}


def _choice(q: dict) -> dict:
    opts = [_s(o, 200) for o in q.get("options") or [] if _s(o)][:4]
    idx = _clamp(q.get("answer_index"), 0, max(0, len(opts) - 1), 0)
    return {"question": _s(q.get("question")), "options": opts,
            "answer": f"({LETTERS[idx]}) {opts[idx]}" if opts else ""}


def _tf(q: dict) -> dict:
    return {"statement": _s(q.get("statement")), "answer": q.get("answer") in (True, "true", 1, "1"),
            "explanation": _s(q.get("explanation"))}


def _match(m: dict) -> dict:
    return {"term": _s(m.get("term"), 120), "definition": _s(m.get("definition"), 200)}


SMART_ITEM = {"card": _card, "warm": _open, "choice": _choice, "big": _open, "act_tf": _tf, "match": _match}


def smart_item(kind: str, raw: dict, team: int = 0) -> dict:
    item = SMART_ITEM[kind](raw if isinstance(raw, dict) else {})
    if kind in ("warm", "choice", "big"):
        item["team"] = team
    return item


def smart_pack(data: dict, raw_options: dict) -> dict:
    opts = options_from(raw_options)
    n = opts["groups"]
    teams = team_names(opts["mode"], n)
    per_team = 2 if opts["duration"] >= 45 else 1
    keep = lambda items, key: [x for x in items if x[key]]
    cards = keep([_card(c) for c in data.get("cards") or [] if isinstance(c, dict)], "front")[:MAX_CARDS]
    order = {k: i for i, k in enumerate(CARD_KINDS)}
    cards.sort(key=lambda c: order[c["kind"]])
    pools = (("الجولة الأولى: الإحماء السريع", 1, keep([_open(q) for q in data.get("warm") or [] if isinstance(q, dict)], "question")),
             ("الجولة الثانية: اختر الإجابة", 2, [q for q in (_choice(q) for q in data.get("choice") or [] if isinstance(q, dict))
                                                if q["question"] and len(q["options"]) >= 2]),
             ("الجولة الثالثة: التحدي الكبير", 3, keep([_open(q) for q in data.get("big") or [] if isinstance(q, dict)], "question")))
    rounds = [{"title": t, "points": pts, "items": _deal(pool, n, per_team)} for t, pts, pool in pools if pool]
    tf_items = keep([_tf(q) for q in data.get("true_false") or [] if isinstance(q, dict)], "statement")[:MAX_TF]
    concepts = [m for m in (_match(m) for m in data.get("concepts") or [] if isinstance(m, dict)) if m["term"] and m["definition"]]
    warnings = []
    if any(len(r["items"]) < n for r in rounds) or len(rounds) < 3:
        warnings.append("لم تكفِ الأسئلة لكل الفرق في جميع الجولات؛ أكمل الأسئلة الناقصة يدويًا قبل التصدير.")
    title = opts["title"] or _s(data.get("title"), 150)
    return {"header": {"title": title, "stage": opts["stage"], "teacher": opts["teacher"],
                       "organization": opts["organization"], "mode": opts["mode"], "mode_label": MODES[opts["mode"]],
                       "duration": opts["duration"], "groups": n, "teams": teams},
            "concepts": concepts[:12], "activities": _activities(opts, teams, {"cards": len(cards)}), "cards": cards,
            "rules": _rules([r["points"] for r in rounds] or [1, 2, 3]), "rounds": rounds,
            "true_false": tf_items, "matching": concepts[:MAX_MATCH], "warnings": warnings}


def _prepare(text: str, options: dict) -> tuple[dict, dict]:
    """The pack, by the service when the teacher chose it and may, else by the local engine; and its meta."""
    uid = options.get("ai_uid") if isinstance(options.get("ai_uid"), int) else None
    data, note = (None, "")
    if uid:
        import lesson_ai
        data, note = lesson_ai.activities(text, options_from(options), uid)
    pack = smart_pack(data, options) if data else generate(text, options)
    if note:
        pack["warnings"].insert(0, note)
    return pack, {"ai": bool(data), "ai_ref": (data or {}).get("ai_ref", "")}


def from_text(payload: dict) -> dict:
    text = str(payload.get("text") or "")[:MAX_CHARS]
    if pdf_text.letters(text) < MIN_LETTERS:
        raise AnalysisError("النص قصير جدًا. الصق فقرات الدرس أو مفاهيمه وأسئلته (سطرين على الأقل).")
    pack, smart = _prepare(text, payload)
    pack["meta"] = {"source": "text", "chars": len(text), **smart}
    storage.track("activities_text")
    return pack


def build(files, options: dict) -> dict:
    if len(files) != 1 or not files[0][0].lower().endswith(".pdf"):
        raise AnalysisError("يرجى رفع ملف PDF واحد للدرس.")
    name, data = files[0]
    log.info("start file=%s range=%s-%s", name, options.get("start_page") or "", options.get("end_page") or "")
    ext = pdf_text.extract(data, options.get("start_page"), options.get("end_page"), max_pages=MAX_PAGES)
    text = ext["text"][:MAX_CHARS]
    if pdf_text.letters(text) < MIN_LETTERS * 2:
        raise AnalysisError(pdf_text.no_text_message(
            ext, "تعذر استخراج نص واضح من الصفحات المحددة. جرّب نطاق صفحات آخر أو نسخة أوضح من الملف."))
    text = lesson_local.drop_contents(text, ext["warnings"])
    try:
        pack, smart = _prepare(text, options)
    except AnalysisError:
        raise
    except Exception as exc:
        storage.log_error("class_activities.generate", exc, {"file": name, "chars": len(text)})
        raise AnalysisError("حدث خلل أثناء إعداد الأنشطة من هذا الملف، جرّب نطاق صفحات آخر.")
    ocr_pages = sum(1 for p in ext["pages"] if p["method"].startswith("ocr"))
    pack["warnings"] = ext["warnings"] + pack["warnings"]
    pack["meta"] = {"source": "pdf", "file": name, "pages": [ext["start"], ext["end"]], "ocr_pages": ocr_pages, **smart}
    log.info("done file=%s pages=%s-%s ocr_pages=%d", name, ext["start"], ext["end"], ocr_pages)
    return pack


def normalize(pack: dict) -> dict:
    pack = pack if isinstance(pack, dict) else {}
    h = pack.get("header") or {}
    opts = options_from(h)
    n = opts["groups"]
    names = [_s(t, 60) for t in (h.get("teams") or [])][:n]
    defaults = team_names(opts["mode"], n)
    teams = [names[i] if i < len(names) and names[i] else defaults[i] for i in range(n)]
    lst = lambda v, lim=60: [_s(x, 400) for x in (v if isinstance(v, list) else []) if _s(x)][:lim]
    out = {"header": {"title": opts["title"], "stage": opts["stage"], "teacher": opts["teacher"],
                      "organization": opts["organization"], "mode": opts["mode"], "mode_label": MODES[opts["mode"]],
                      "duration": opts["duration"], "groups": n, "teams": teams},
           "activities": [], "cards": [], "rules": lst(pack.get("rules"), 20), "rounds": [], "true_false": [], "matching": []}
    for a in (pack.get("activities") or [])[:6]:
        if isinstance(a, dict) and _s(a.get("name")):
            out["activities"].append({"id": _s(a.get("id"), 20), "name": _s(a["name"], 120), "objective": _s(a.get("objective")),
                                      "duration": _s(a.get("duration"), 40), "materials": lst(a.get("materials"), 15),
                                      "steps": lst(a.get("steps"), 20)})
    for c in (pack.get("cards") or [])[:80]:
        if isinstance(c, dict) and (_s(c.get("front")) or _s(c.get("back"))):
            kind = c.get("kind") if c.get("kind") in CARD_KINDS else "سؤال"
            out["cards"].append({"kind": kind, "front": _s(c.get("front"), 400), "back": _s(c.get("back"), 500)})
    for r in (pack.get("rounds") or [])[:6]:
        if not isinstance(r, dict):
            continue
        items = []
        for it in (r.get("items") or [])[:60]:
            if isinstance(it, dict) and _s(it.get("question")):
                items.append({"team": _clamp(it.get("team"), 0, n - 1, 0), "question": _s(it["question"]),
                              "options": lst(it.get("options"), 4), "answer": _s(it.get("answer"), 400)})
        out["rounds"].append({"title": _s(r.get("title"), 120) or "جولة", "points": _clamp(r.get("points"), 1, 10, 1), "items": items})
    for q in (pack.get("true_false") or [])[:40]:
        if isinstance(q, dict) and _s(q.get("statement")):
            out["true_false"].append({"statement": _s(q["statement"]), "answer": q.get("answer") in (True, "true", 1, "1"),
                                      "explanation": _s(q.get("explanation"))})
    for m in (pack.get("matching") or [])[:len(LETTERS)]:
        if isinstance(m, dict) and _s(m.get("term")) and _s(m.get("definition")):
            out["matching"].append({"term": _s(m["term"], 120), "definition": _s(m["definition"], 300)})
    return out


def matching_layout(matching: list[dict], seed: int = 5) -> tuple[list[str], list[str]]:
    """Shuffled definitions and the answer key (letter for each numbered term)."""
    idx = list(range(len(matching)))
    rng = random.Random(seed + len(idx))
    if len(idx) > 1:
        while True:
            rng.shuffle(idx)
            if any(i != k for k, i in enumerate(idx)):
                break
    defs = [matching[i]["definition"] for i in idx]
    key = [LETTERS[idx.index(k)] for k in range(len(matching))]
    return defs, key
