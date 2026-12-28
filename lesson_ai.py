"""The lesson builder's smart preparation: the lesson's text alone goes to the admin's Gemini service, which returns
the same pack the local engine makes (lessons, questions with their page, slides, quizzes, strategies). For
subscribers only, ten lessons a day each; a lesson asked again comes from the cache. Off with one switch in the
admin page, and the tool falls back to its local engine whenever the service fails or the day's lessons are used."""
import hashlib
import json
import logging
import random
import re
from datetime import datetime, timezone

from pydantic import BaseModel

import billing
import db
import llm
import storage
from teaching_strategies import STRATEGIES

DAILY = 10            # lessons a day for each subscriber
DAILY_AGAIN = 40      # "another question" a day
CACHE_DAYS = 30
MAX_TEXT = 60_000
log = logging.getLogger("platform.lesson_ai")



FAIL_MSG = "الإعداد الذكي غير متاح الآن؛ جهّزنا لك الدرس بالطريقة العادية. تقدر تعيد المحاولة بعد قليل."
LIMIT_MSG = "استخدمت إعداداتك العشرة لليوم. يتجدد الحد غدًا، والأداة تعمل الآن بالطريقة العادية."
LEVEL_WORDS = {"beginner": "سهلة ومباشرة", "intermediate": "متوسطة", "advanced": "عميقة تقيس الفهم والتطبيق"}


# ---------- the response shape ----------

class Term(BaseModel):
    term: str
    definition: str


class Lesson(BaseModel):
    title: str
    summary: str
    objectives: list[str]
    key_terms: list[Term]


class Mcq(BaseModel):
    question: str
    options: list[str]
    answer_index: int
    explanation: str
    page: int


class TrueFalse(BaseModel):
    statement: str
    answer: bool
    explanation: str
    page: int


class Short(BaseModel):
    question: str
    answer: str
    page: int


class Slide(BaseModel):
    title: str
    bullets: list[str]
    notes: str


class Quiz(BaseModel):
    question: str
    options: list[str]
    correct: int
    time: int


class Strategy(BaseModel):
    lesson_title: str
    strategy_id: str
    reason: str
    steps: list[str]
    closing_task: str


class Pack(BaseModel):
    lessons: list[Lesson]
    mcq: list[Mcq]
    true_false: list[TrueFalse]
    short_answer: list[Short]
    slides: list[Slide]
    quiz: list[Quiz]
    strategies: list[Strategy]


RULES = """أنت معلم سعودي خبير تُعدّ درسًا من نص كتاب مدرسي عربي.
قواعد صارمة:
- اعتمد على نص الدرس المرفق فقط، ولا تضف معلومات من خارجه. إن لم يكفِ النص لعدد ما فأنتج أقل.
- النص مقسّم بعلامات [صفحة N]؛ ضع في page رقم الصفحة التي أُخذ منها كل سؤال.
- عربية فصحى سليمة وواضحة لطلاب المرحلة، بلا حشو.
- الاختيار من متعدد: أربعة خيارات متقاربة الطول، واحد صحيح فقط، وanswer_index يبدأ من 0، وexplanation جملة تعلّل الإجابة.
- صح وخطأ: عبارة واحدة واضحة، نصفها تقريبًا خطأ، مع تعليل قصير.
- الشرائح: عنوان قصير وثلاث إلى ست نقاط مختصرة لكل شريحة، وnotes ملاحظات المعلم للشرح. الشريحة الأولى أهداف الدرس.
- المسابقات (quiz): سؤال لا يزيد عن 110 أحرف، وخيارات لا يزيد كل منها عن 70 حرفًا، وcorrect يبدأ من 1، وtime بالثواني (10 أو 20 أو 30).
- الاستراتيجيات: اختر strategy_id من القائمة المرفقة فقط، واكتب سبب ملاءمتها للدرس وخطواتها مطبقة على محتواه ومهمة ختامية.
- objectives أهداف سلوكية قابلة للقياس تبدأ بفعل (أن يذكر، أن يفسر...)."""


def _strategy_list() -> str:
    return "\n".join(f"{s['id']}: {s['name']}" for s in STRATEGIES)


def _prompt(opts: dict) -> str:
    n = opts["questions"]
    n_mcq, n_tf = max(2, round(n * 0.5)), max(1, round(n * 0.3))
    n_short = max(1, n - n_mcq - n_tf)
    return (f"{RULES}\n\nالمطلوب: مستوى الأسئلة {LEVEL_WORDS[opts['level']]}؛ {n_mcq} سؤال اختيار من متعدد، "
            f"{n_tf} صح وخطأ، {n_short} سؤال قصير بإجابته النموذجية، {opts['slides']} شريحة، "
            f"{min(15, max(5, n_mcq))} سؤال مسابقة، واستراتيجيتان لكل درس.\n\nالاستراتيجيات المتاحة:\n{_strategy_list()}")


# ---------- the store: daily uses and the cache ----------

def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _uses(uid: int) -> dict:
    with db.connect() as conn:
        row = conn.execute("SELECT lessons, again FROM lesson_ai_uses WHERE user_id=? AND day=?", (uid, _today())).fetchone()
    return {"lessons": row[0], "again": row[1]} if row else {"lessons": 0, "again": 0}


def _count(uid: int, col: str) -> None:
    with db.connect() as conn:
        conn.execute(f"INSERT INTO lesson_ai_uses(user_id, day, {col}) VALUES(?,?,1) "
                     f"ON CONFLICT(user_id, day) DO UPDATE SET {col} = {col} + 1", (uid, _today()))


def switched_on() -> bool:
    return bool(storage.load_settings().get("lesson_ai", True))


def status(user: dict | None) -> dict:
    """What the page shows: whether the button is there, whether it can be used, and what is left today."""
    if not (switched_on() and llm.available()):
        return {"on": False}
    uid = (user or {}).get("id")
    if not uid:
        return {"on": True, "allowed": False, "reason": "guest", "daily": DAILY}
    if not billing.can_use(uid, "teacher"):
        return {"on": True, "allowed": False, "reason": "plan", "daily": DAILY}
    used = _uses(uid)
    return {"on": True, "allowed": True, "daily": DAILY, "left": max(0, DAILY - used["lessons"]),
            "again_left": max(0, DAILY_AGAIN - used["again"])}


def _ref(text: str, opts: dict) -> str:
    key = json.dumps([text, opts["level"], opts["questions"], opts["slides"]], ensure_ascii=False)
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


def _cached(ref: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT pack FROM lesson_ai_cache WHERE ref=?", (ref,)).fetchone()
    return json.loads(row[0]) if row else None


def _keep(ref: str, text: str, pack: dict) -> None:
    now = datetime.now(timezone.utc)
    with db.connect() as conn:
        conn.execute("INSERT OR REPLACE INTO lesson_ai_cache(ref, text, pack, created_at) VALUES(?,?,?,?)",
                     (ref, text, json.dumps(pack, ensure_ascii=False), now.isoformat()))
        old = now.timestamp() - CACHE_DAYS * 86400
        conn.execute("DELETE FROM lesson_ai_cache WHERE created_at < ?",
                     (datetime.fromtimestamp(old, timezone.utc).isoformat(),))


def _text_of(ref: str) -> str:
    with db.connect() as conn:
        row = conn.execute("SELECT text FROM lesson_ai_cache WHERE ref=?", (ref or "",)).fetchone()
    return row[0] if row else ""


# ---------- generation ----------

def _shuffle_mcq(pack: dict, seed: str) -> None:
    """The service tends to put the right answer first; the options are mixed once, the answer followed."""
    rng = random.Random(seed)
    for q in pack.get("mcq") or []:
        opts = list(q.get("options") or [])
        if len(opts) < 2 or not 0 <= int(q.get("answer_index", 0)) < len(opts):
            continue
        right = opts[int(q["answer_index"])]
        rng.shuffle(opts)
        q["options"], q["answer_index"] = opts, opts.index(right)
    for q in pack.get("quiz") or []:
        opts = list(q.get("options") or [])
        if len(opts) < 2 or not 1 <= int(q.get("correct", 1)) <= len(opts):
            continue
        right = opts[int(q["correct"]) - 1]
        rng.shuffle(opts)
        q["options"], q["correct"] = opts, opts.index(right) + 1


def generate(text: str, opts: dict, uid: int) -> tuple[dict | None, str]:
    """A pack from the service, or None and the sentence telling why the tool used its local engine."""
    st = status({"id": uid})
    if not st.get("allowed"):
        return None, ""
    text = text[:MAX_TEXT]
    ref = _ref(text, opts)
    hit = _cached(ref)
    if hit:
        return dict(hit, ai_ref=ref), ""
    if st["left"] <= 0:
        return None, LIMIT_MSG
    try:
        pack = llm.generate_json([_prompt(opts), "نص الدرس:\n" + text], Pack, temperature=0.4)
    except Exception as exc:
        storage.log_error("lesson_ai.generate", exc, {"chars": len(text)})
        return None, FAIL_MSG
    if not isinstance(pack, dict) or not (pack.get("mcq") or pack.get("slides")):
        storage.log_error("lesson_ai.generate", "the service returned no questions or slides", {"chars": len(text)})
        return None, FAIL_MSG
    _shuffle_mcq(pack, ref)
    for l in pack.get("lessons") or []:  # the objectives open the summary: the pack's shape has no field for them
        goals = [g.strip() for g in l.pop("objectives", None) or [] if str(g).strip()]
        if goals:
            l["summary"] = (l.get("summary") or "").strip() + "\nالأهداف: " + "؛ ".join(goals)
    _keep(ref, text, pack)
    _count(uid, "lessons")
    storage.track("lesson_ai")
    return dict(pack, ai_ref=ref), ""


# ---------- معدّ أنشطة الصف: cards, the groups' challenge, true or false and matching, from the same daily lessons ----------

class Card(BaseModel):
    kind: str
    front: str
    back: str


class Open(BaseModel):
    question: str
    answer: str


class Choice(BaseModel):
    question: str
    options: list[str]
    answer_index: int


class ActTF(BaseModel):
    statement: str
    answer: bool
    explanation: str


class Activities(BaseModel):
    title: str
    concepts: list[Term]
    cards: list[Card]
    warm: list[Open]
    choice: list[Choice]
    big: list[Open]
    true_false: list[ActTF]


ACT_RULES = """أنت معلم سعودي خبير تُعدّ أنشطة صفية تفاعلية من نص درس عربي.
قواعد صارمة:
- اعتمد على نص الدرس المرفق فقط، ولا تضف معلومات من خارجه. إن لم يكفِ النص لعدد ما فأنتج أقل.
- عربية فصحى سليمة وواضحة لطلاب المرحلة، بلا حشو، وجمل قصيرة تُقرأ بصوت مرتفع.
- concepts: المفاهيم الأساسية بتعريف مختصر (حتى 20 كلمة) لنشاط الربط.
- cards: بطاقات مراجعة، kind واحد من: مفهوم، سؤال، أكمل، تطبيق. front ما يُقرأ للطالب، back الإجابة أو المثال.
  «مفهوم»: ما المقصود بكذا؟ «أكمل»: عبارة من الدرس فيها فراغ ..... «تطبيق»: موقف من حياة الطالب يطبق المفهوم.
- warm: أسئلة إحماء سريعة جوابها كلمة أو جملة قصيرة.
- choice: اختيار من متعدد بأربعة خيارات، واحد صحيح، answer_index يبدأ من 0.
- big: أسئلة تحدٍّ تحتاج تفكيرًا وتشاورًا (لماذا، قارن، فسّر، ماذا يحدث لو) مع إجابة نموذجية مختصرة.
- true_false: عبارات واضحة، نصفها تقريبًا خطأ، وexplanation يصحح العبارة الخاطئة أو يؤكد الصحيحة.
- title: عنوان الدرس كما في النص."""


def _act_prompt(opts: dict) -> str:
    teams = opts["groups"]
    per = 2 if opts["duration"] >= 45 else 1
    stage = f" لطلاب {opts['stage']}" if opts.get("stage") else ""
    return (f"{ACT_RULES}\n\nالمطلوب{stage}: حتى 8 مفاهيم، 16 بطاقة متنوعة الأنواع، و{teams * per} سؤال إحماء، "
            f"و{teams * per} سؤال اختيار، و{teams * per} سؤال تحدٍّ، و10 عبارات صح وخطأ.")


def activities(text: str, opts: dict, uid: int) -> tuple[dict | None, str]:
    """What the class activities builder deals into its cards, rounds, true or false and matching, or None and why not."""
    st = status({"id": uid})
    if not st.get("allowed"):
        return None, ""
    text = text[:MAX_TEXT]
    per = 2 if opts["duration"] >= 45 else 1
    key = json.dumps(["activities", text, opts["groups"] * per, opts.get("stage", "")], ensure_ascii=False)
    ref = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
    hit = _cached(ref)
    if hit:
        return dict(hit, ai_ref=ref), ""
    if st["left"] <= 0:
        return None, LIMIT_MSG
    try:
        data = llm.generate_json([_act_prompt(opts), "نص الدرس:\n" + text], Activities, temperature=0.5)
    except Exception as exc:
        storage.log_error("lesson_ai.activities", exc, {"chars": len(text)})
        return None, FAIL_MSG
    if not isinstance(data, dict) or not (data.get("cards") or data.get("choice") or data.get("true_false")):
        storage.log_error("lesson_ai.activities", "the service returned no activities", {"chars": len(text)})
        return None, FAIL_MSG
    _shuffle_mcq({"mcq": data.get("choice") or []}, ref)
    _keep(ref, text, data)
    _count(uid, "lessons")
    storage.track("activities_ai")
    return dict(data, ai_ref=ref), ""


ONE = {"mcq": Mcq, "true_false": TrueFalse, "short_answer": Short, "quiz": Quiz,
       "card": Card, "warm": Open, "choice": Choice, "big": Open, "act_tf": ActTF, "match": Term}
KIND_WORDS = {"mcq": "سؤال اختيار من متعدد واحد", "true_false": "عبارة صح وخطأ واحدة",
              "short_answer": "سؤال قصير واحد بإجابته النموذجية", "quiz": "سؤال مسابقة واحد",
              "card": "بطاقة مراجعة واحدة", "warm": "سؤال إحماء سريع واحد", "choice": "سؤال اختيار من متعدد واحد",
              "big": "سؤال تحدٍّ واحد", "act_tf": "عبارة صح وخطأ واحدة", "match": "مفهوم واحد وتعريفه المختصر"}


class AgainError(Exception):
    pass


def another(uid: int, ref: str, kind: str, avoid: list[str]) -> dict:
    """One new question of a kind for a lesson already prepared, unlike the ones the teacher has."""
    if kind not in ONE:
        raise AgainError("نوع السؤال غير معروف.")
    st = status({"id": uid})
    if not st.get("allowed"):
        raise AgainError("هذه الميزة للمشتركين.")
    if st["again_left"] <= 0:
        raise AgainError("وصلت حد الأسئلة الإضافية لليوم؛ يتجدد غدًا.")
    text = _text_of(ref)
    if not text:
        raise AgainError("انتهت صلاحية هذا الدرس؛ أعد إعداده ثم اطلب سؤالًا آخر.")
    have = "\n".join("- " + re.sub(r"\s+", " ", str(a))[:200] for a in avoid[:60] if str(a).strip())
    rules = ACT_RULES if kind in ("card", "warm", "choice", "big", "act_tf", "match") else RULES
    prompt = f"{rules}\n\nالمطلوب: {KIND_WORDS[kind]} فقط، مختلف عن هذه الأسئلة الموجودة:\n{have or '- لا يوجد'}"
    try:
        item = llm.generate_json([prompt, "نص الدرس:\n" + text], ONE[kind], temperature=0.8)
    except Exception as exc:
        storage.log_error("lesson_ai.another", exc, {"kind": kind})
        raise AgainError("تعذّر إعداد سؤال آخر الآن؛ حاول بعد قليل.") from exc
    if not isinstance(item, dict):
        raise AgainError("تعذّر إعداد سؤال آخر الآن؛ حاول بعد قليل.")
    wrap = {"mcq" if kind == "choice" else kind: [item]}
    _shuffle_mcq(wrap, ref + str(len(avoid)))
    _count(uid, "again")
    return item


# ---------- «بنك منجزي»: the admin's textbook pages → units, lessons and their questions (reviewed before publishing) ----------

class BankQ(BaseModel):
    kind: str
    text: str
    choices: list[str]
    answer_index: int
    answer_true: bool
    model_answer: str
    level: str


class BankLesson(BaseModel):
    name: str
    questions: list[BankQ]


class BankUnit(BaseModel):
    name: str
    lessons: list[BankLesson]


BANK_RULES = """أنت معلم سعودي خبير تبني بنك أسئلة من صفحات كتاب مدرسي عربي.
قواعد صارمة:
- اعتمد على نص الصفحات المرفقة فقط، ولا تضف معلومات من خارجها.
- رتّب الناتج كما في الكتاب: الوحدات بأسمائها، وفي كل وحدة دروسها بأسمائها كما وردت في العناوين (بلا أرقام الصفحات).
- إن لم يظهر اسم الوحدة فاجعله اسم أول درس.
- لكل درس أسئلة متنوعة: kind واحد من mcq (اختيار من متعدد) أو tf (صح وخطأ) أو essay (سؤال قصير أو مقالي).
- mcq: أربعة خيارات في choices، واحد صحيح، answer_index يبدأ من 0. tf: answer_true. essay: model_answer إجابة نموذجية مختصرة.
- level واحد من easy أو medium أو hard، ونوّع بينها.
- عربية فصحى سليمة لطلاب المرحلة، وأسئلة تقيس الفهم لا الحفظ الحرفي فقط. لا تكرر سؤالًا."""


def bank_from_text(text: str, per_lesson: int, stage: str = "") -> list[dict]:
    """Units → lessons → questions in the teacher's bank format. Raises on a failed call; the admin sees why."""
    prompt = (f"{BANK_RULES}\n\nالمطلوب{(' لطلاب ' + stage) if stage else ''}: نحو {per_lesson} سؤالًا لكل درس "
              "(نصفها اختيار من متعدد، وربعها صح وخطأ، والباقي أسئلة قصيرة).")
    units = llm.generate_json([prompt, "نص الصفحات:\n" + text[:MAX_TEXT]], list[BankUnit], temperature=0.4) or []
    storage.track("bank_ai")
    rng = random.Random(len(text))
    out = []
    for u in units if isinstance(units, list) else []:
        lessons = []
        for le in u.get("lessons") or []:
            qs = []
            for q in le.get("questions") or []:
                kind = q.get("kind") if q.get("kind") in ("mcq", "tf", "essay") else "essay"
                item = {"kind": kind, "text": str(q.get("text") or "").strip(),
                        "level": q.get("level") if q.get("level") in ("easy", "medium", "hard") else ""}
                if kind == "mcq":
                    choices = [str(c).strip() for c in q.get("choices") or [] if str(c).strip()][:6]
                    idx = int(q.get("answer_index") or 0)
                    if len(choices) < 2 or not 0 <= idx < len(choices):
                        continue
                    right = choices[idx]
                    rng.shuffle(choices)
                    item.update(choices=choices, answer=choices.index(right))
                elif kind == "tf":
                    item["answer"] = bool(q.get("answer_true"))
                else:
                    item.update(answer=str(q.get("model_answer") or "").strip(), lines=3)
                if item["text"]:
                    qs.append(item)
            if qs:
                lessons.append({"name": str(le.get("name") or "").strip(), "questions": qs})
        if lessons:
            out.append({"name": str(u.get("name") or "").strip(), "lessons": lessons})
    return out
