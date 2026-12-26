"""اختبار قصير بالجوال: the teacher picks questions from the question bank, the students open a link (or a QR code on the
class screen) on their phones, type their name and answer without an account. Multiple choice and true/false are marked
at once; the teacher marks the essay answers. Every question is worth one mark (an essay: 0, ½ or 1).

What a student sees after sending is the teacher's choice for each quiz: the mark and the right answers, the mark only,
or nothing. The answers in the bank never reach the student's page; they stay on the server."""
import io
import json
import re
import secrets
from datetime import datetime, timezone

import db
import question_bank

MAX_QUESTIONS = 40
MAX_TITLE = 80
MAX_NAME = 60
MAX_ANSWERS = 200        # submissions in one quiz
MAX_ESSAY = 2000         # characters in one essay answer
MAX_QUIZZES = 60         # kept per grade (the oldest go first)
SHOW = {"full": "الدرجة والإجابات الصحيحة", "score": "الدرجة فقط", "none": "لا شيء (أعلن النتائج بنفسك)"}


class QuizError(ValueError):
    """A refusal worded for the user."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _name(value) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", str(value or ""))).strip()[:MAX_NAME]


def name_key(value: str) -> str:
    """Two spellings of one name count as one: alef forms, taa marbuta/haa, alef maqsura/yaa, tatweel and spaces."""
    s = _name(value)
    s = re.sub("[إأآٱ]", "ا", s).replace("ة", "ه").replace("ى", "ي").replace("ـ", "")
    s = re.sub(r"[\u064b-\u0652]", "", s)  # harakat
    return re.sub(r"\s+", "", s).lower()


def clean_questions(items) -> list[dict]:
    if not isinstance(items, list):
        raise QuizError("اختر أسئلة الاختبار.")
    out, seen = [], set()
    for q in items[:MAX_QUESTIONS * 2]:
        q = question_bank._question(q)
        if not q or q["id"] in seen:
            continue
        if q["kind"] == "mcq" and (q["answer"] is None or len([c for c in q["choices"] if c]) < 2):
            continue
        if q["kind"] == "tf" and q["answer"] is None:
            continue
        seen.add(q["id"])
        out.append(q)
    if not out:
        raise QuizError("اختر سؤالًا واحدًا على الأقل له إجابة محددة في «بنك الأسئلة».")
    if len(out) > MAX_QUESTIONS:
        raise QuizError(f"الحد {MAX_QUESTIONS} سؤالًا في الاختبار القصير.")
    return out


def _quiz(row) -> dict:
    d = dict(row)
    d["questions"] = json.loads(d["questions"])
    d["is_open"] = bool(d["is_open"])
    return d


def create(uid: int, gid: int, title: str, questions, show: str) -> dict:
    title = _name(title)[:MAX_TITLE] or "اختبار قصير"
    qs = clean_questions(questions)
    show = show if show in SHOW else "full"
    with db.connect() as conn:
        cur = conn.execute("INSERT INTO quizzes(user_id, grade_id, token, title, questions, show, created_at) VALUES(?,?,?,?,?,?,?)",
                           (uid, gid, secrets.token_urlsafe(9), title, json.dumps(qs, ensure_ascii=False), show, _now()))
        old = [r["id"] for r in conn.execute("SELECT id FROM quizzes WHERE user_id=? AND grade_id=? ORDER BY id DESC LIMIT -1 OFFSET ?",
                                              (uid, gid, MAX_QUIZZES))]
        for qid in old:
            conn.execute("DELETE FROM quiz_answers WHERE quiz_id=?", (qid,))
            conn.execute("DELETE FROM quizzes WHERE id=?", (qid,))
    return get(uid, gid, cur.lastrowid)


def list_for(uid: int, gid: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("""SELECT q.id, q.token, q.title, q.show, q.is_open, q.created_at, q.questions,
                                      (SELECT COUNT(*) FROM quiz_answers a WHERE a.quiz_id=q.id) AS answers
                               FROM quizzes q WHERE q.user_id=? AND q.grade_id=? ORDER BY q.id DESC""", (uid, gid)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["questions"] = len(json.loads(d["questions"]))
        d["is_open"] = bool(d["is_open"])
        out.append(d)
    return out


def _owned(conn, uid: int, gid: int, qid: int):
    return conn.execute("SELECT * FROM quizzes WHERE id=? AND user_id=? AND grade_id=?", (qid, uid, gid)).fetchone()


def score(quiz: dict, answers: dict, essay: dict) -> dict:
    """Marks of one submission: auto (mcq, tf), essays (given by the teacher), and whether essays still wait."""
    auto, given, waiting, top = 0.0, 0.0, 0, 0
    for q in quiz["questions"]:
        top += 1
        a = answers.get(q["id"])
        if q["kind"] == "essay":
            if q["id"] in essay:
                given += essay[q["id"]]
            elif a:
                waiting += 1
        elif a is not None and a == q["answer"]:
            auto += 1
    return {"auto": auto, "essay": given, "total": auto + given, "max": top, "waiting": waiting}


def get(uid: int, gid: int, qid: int) -> dict | None:
    with db.connect() as conn:
        row = _owned(conn, uid, gid, qid)
        if not row:
            return None
        quiz = _quiz(row)
        subs = [dict(r) for r in conn.execute("SELECT id, name, answers, essay, student_id, created_at FROM quiz_answers WHERE quiz_id=? ORDER BY id", (qid,))]
    for s in subs:
        s["answers"], s["essay"] = json.loads(s["answers"]), json.loads(s["essay"])
        s["score"] = score(quiz, s["answers"], s["essay"])
    quiz["submissions"] = subs
    return quiz


def update(uid: int, gid: int, qid: int, *, is_open=None, show=None, title=None) -> dict:
    with db.connect() as conn:
        if not _owned(conn, uid, gid, qid):
            raise LookupError("quiz not found")
        if is_open is not None:
            conn.execute("UPDATE quizzes SET is_open=? WHERE id=?", (1 if is_open else 0, qid))
        if show in SHOW:
            conn.execute("UPDATE quizzes SET show=? WHERE id=?", (show, qid))
        if title is not None and _name(title):
            conn.execute("UPDATE quizzes SET title=? WHERE id=?", (_name(title)[:MAX_TITLE], qid))
    return get(uid, gid, qid)


def delete(uid: int, gid: int, qid: int) -> bool:
    with db.connect() as conn:
        if not _owned(conn, uid, gid, qid):
            return False
        conn.execute("DELETE FROM quiz_answers WHERE quiz_id=?", (qid,))
        conn.execute("DELETE FROM quizzes WHERE id=?", (qid,))
    return True


def mark_essays(uid: int, gid: int, qid: int, sub_id: int, marks: dict) -> dict:
    """The teacher's marks for the essay answers of one submission: 0, 0.5 or 1 each (missing: not marked yet)."""
    with db.connect() as conn:
        row = _owned(conn, uid, gid, qid)
        if not row:
            raise LookupError("quiz not found")
        essays = {q["id"] for q in json.loads(row["questions"]) if q["kind"] == "essay"}
        kept = {k: float(v) for k, v in (marks or {}).items() if k in essays and v in (0, 0.5, 1, "0", "0.5", "1")}
        if conn.execute("UPDATE quiz_answers SET essay=? WHERE id=? AND quiz_id=?", (json.dumps(kept), sub_id, qid)).rowcount == 0:
            raise LookupError("submission not found")
    return get(uid, gid, qid)


def link_student(uid: int, gid: int, qid: int, sub_id: int, student_id: str | None) -> dict:
    with db.connect() as conn:
        if not _owned(conn, uid, gid, qid):
            raise LookupError("quiz not found")
        conn.execute("UPDATE quiz_answers SET student_id=? WHERE id=? AND quiz_id=?", ((student_id or None) and str(student_id)[:24], sub_id, qid))
    return get(uid, gid, qid)


def drop_submission(uid: int, gid: int, qid: int, sub_id: int) -> dict:
    """A student who sent by mistake (or under a wrong name) can send again once the teacher removes it."""
    with db.connect() as conn:
        if not _owned(conn, uid, gid, qid):
            raise LookupError("quiz not found")
        conn.execute("DELETE FROM quiz_answers WHERE id=? AND quiz_id=?", (sub_id, qid))
    return get(uid, gid, qid)


def matches(quiz: dict, roster: list[dict]) -> dict:
    """The roster student each submission is for: the one the teacher picked, else the same name spelled alike."""
    by_key = {}
    for s in roster:
        by_key.setdefault(name_key(s["name"]), []).append(s["id"])
    ids = {s["id"] for s in roster}
    out = {}
    for sub in quiz["submissions"]:
        if sub["student_id"] in ids:
            out[sub["id"]] = sub["student_id"]
        else:
            found = by_key.get(name_key(sub["name"]), [])
            out[sub["id"]] = found[0] if len(found) == 1 else None
    return out


# ---------- the student's side ----------

def by_token(token: str) -> dict | None:
    if not token or len(token) > 32:
        return None
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM quizzes WHERE token=?", (token,)).fetchone()
    return _quiz(row) if row else None


def public(quiz: dict) -> dict:
    """What the student's page may know: the questions without their answers."""
    qs = []
    for q in quiz["questions"]:
        item = {"id": q["id"], "kind": q["kind"], "text": q["text"]}
        if q["kind"] == "mcq":
            item["choices"] = [(i, c) for i, c in enumerate(q["choices"]) if c]
        qs.append(item)
    return {"title": quiz["title"], "questions": qs, "is_open": quiz["is_open"]}


def submit(token: str, name: str, answers) -> dict:
    quiz = by_token(token)
    if not quiz:
        raise QuizError("رابط الاختبار غير صحيح.")
    if not quiz["is_open"]:
        raise QuizError("أُغلق هذا الاختبار؛ لم يعد يستقبل إجابات.")
    name = _name(name)
    if len(name) < 2:
        raise QuizError("اكتب اسمك.")
    answers = answers if isinstance(answers, dict) else {}
    kept = {}
    for q in quiz["questions"]:
        a = answers.get(q["id"])
        if q["kind"] == "mcq" and isinstance(a, int) and not isinstance(a, bool) and 0 <= a < len(q["choices"]):
            kept[q["id"]] = a
        elif q["kind"] == "tf" and isinstance(a, bool):
            kept[q["id"]] = a
        elif q["kind"] == "essay" and isinstance(a, str) and a.strip():
            kept[q["id"]] = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", a).strip()[:MAX_ESSAY]
    with db.connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM quiz_answers WHERE quiz_id=?", (quiz["id"],)).fetchone()[0]
        if n >= MAX_ANSWERS:
            raise QuizError("اكتمل عدد الإجابات في هذا الاختبار.")
        if conn.execute("SELECT 1 FROM quiz_answers WHERE quiz_id=? AND name_key=?", (quiz["id"], name_key(name))).fetchone():
            raise QuizError("أُرسلت إجابة بهذا الاسم من قبل؛ إن كان خطأ فاطلب من معلمك حذفها.")
        conn.execute("INSERT INTO quiz_answers(quiz_id, name, name_key, answers, created_at) VALUES(?,?,?,?,?)",
                     (quiz["id"], name, name_key(name), json.dumps(kept, ensure_ascii=False), _now()))
    result = {"ok": True, "show": quiz["show"]}
    if quiz["show"] in ("full", "score"):
        sc = score(quiz, kept, {})
        result["score"] = {k: sc[k] for k in ("auto", "max", "waiting")}
    if quiz["show"] == "full":
        result["review"] = [{"id": q["id"], "kind": q["kind"], "text": q["text"], "mine": kept.get(q["id"]),
                             "right": q["choices"][q["answer"]] if q["kind"] == "mcq" else q["answer"] if q["kind"] == "tf" else None,
                             "ok": None if q["kind"] == "essay" else kept.get(q["id"]) == q["answer"],
                             "mine_text": q["choices"][kept[q["id"]]] if q["kind"] == "mcq" and q["id"] in kept else None}
                            for q in quiz["questions"]]
    return result


def qr_svg(url: str) -> str:
    import segno
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=8, border=2, dark="#111", light="#fff", xmldecl=False, svgns=True)
    return buf.getvalue().decode()
