"""الاختبارات القصيرة: the teacher picks questions from the question bank and makes one of two kinds.

- «فصلي بالجوال» (class): the students open a link or a QR code on the class screen, type their name and answer at once.
- «إلكتروني» (online): a link sent to the student or the parent, solved from home. The teacher may ask for an entry
  code, open it for a window of time (a day, a week, or from-to), give it a timer that starts when the student starts,
  allow more than one attempt, shuffle the questions and the choices, show them one at a time, and give a certificate
  above a mark. What is typed is saved as it goes, so a cut connection loses nothing; leaving the page is counted for
  the teacher to see (it stops nothing).

Multiple choice and true/false are marked at once; the teacher marks the essays. Each question is worth one mark
unless the teacher gives it more. What a student sees after sending is the teacher's choice: the mark and the right
answers, the mark only, or nothing, and for an online quiz it may wait until the quiz closes. The answers in the bank
never reach the student's page; they stay on the server. The marks go to the grade book only when the teacher says."""
import io
import json
import random
import re
import secrets
from datetime import datetime, timedelta, timezone

import db
import question_bank

MAX_QUESTIONS = 40
MAX_TITLE = 80
MAX_NAME = 60
MAX_ANSWERS = 200        # students in one quiz
MAX_ESSAY = 2000         # characters in one essay answer
MAX_QUIZZES = 60         # kept per grade (the oldest go first)
MAX_MINUTES = 300
MAX_ATTEMPTS = 5
MAX_MARK = 100           # one question
MAX_DAYS = 90            # the longest an online quiz stays open
GRACE = 30               # seconds after the timer in which a late send still counts (a slow connection)
MODES = {"class": "فصلي بالجوال", "online": "إلكتروني"}
SHOW = {"full": "الدرجة والإجابات الصحيحة", "score": "الدرجة فقط", "none": "لا شيء (أعلن النتائج بنفسك)"}
WRONG_CODE = "رمز الدخول غير صحيح."
KEEP = {"best": "أعلى درجة", "last": "آخر محاولة"}


class QuizError(ValueError):
    """A refusal worded for the user."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _at(value) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        d = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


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
    for raw in items[:MAX_QUESTIONS * 2]:
        q = question_bank._question(raw)
        if not q or q["id"] in seen:
            continue
        if q["kind"] == "mcq" and (q["answer"] is None or len([c for c in q["choices"] if c]) < 2):
            continue
        if q["kind"] == "tf" and q["answer"] is None:
            continue
        seen.add(q["id"])
        lesson = _name(raw.get("lesson"))[:80] if isinstance(raw, dict) else ""
        if lesson:  # for the analysis by lesson
            q["lesson"] = lesson
        out.append(q)
    if not out:
        raise QuizError("اختر سؤالًا واحدًا على الأقل له إجابة محددة في «بنك الأسئلة».")
    if len(out) > MAX_QUESTIONS:
        raise QuizError(f"الحد {MAX_QUESTIONS} سؤالًا في الاختبار القصير.")
    return out


def _half(value, top: float) -> float | None:
    """A mark: a number from 0 to `top` in steps of a half."""
    try:
        x = round(float(value) * 2) / 2
    except (TypeError, ValueError):
        return None
    return x if 0 <= x <= top else None


def clean_settings(raw, questions: list[dict], mode: str, old: dict | None = None) -> dict:
    """The teacher's choices. Marks per question count in both kinds; the rest is for an online quiz."""
    raw = raw if isinstance(raw, dict) else {}
    old = old or {}
    ids = {q["id"] for q in questions}
    s = {}
    marks = raw.get("marks") if isinstance(raw.get("marks"), dict) else old.get("marks", {})
    kept = {}
    for k, v in (marks or {}).items():
        x = _half(v, MAX_MARK)
        if k in ids and x and x != 1:
            kept[k] = x
    if kept:
        s["marks"] = kept
    if mode != "online":
        return s
    code = _name(raw.get("code"))[:20]
    if code:
        s["code"] = code
    opens, closes = _at(raw.get("opens_at")), _at(raw.get("closes_at"))
    now = datetime.now(timezone.utc)
    if closes:
        if closes <= (opens or now):
            raise QuizError("وقت إغلاق الاختبار يجب أن يكون بعد وقت فتحه وبعد الآن.")
        if closes - (opens or now) > timedelta(days=MAX_DAYS):
            raise QuizError(f"أطول مدة لإتاحة الاختبار {MAX_DAYS} يومًا.")
        s["closes_at"] = closes.isoformat(timespec="minutes")
    if opens and opens > now:
        s["opens_at"] = opens.isoformat(timespec="minutes")
    try:
        minutes = int(raw.get("minutes") or 0)
    except (TypeError, ValueError):
        minutes = 0
    if minutes:
        s["minutes"] = max(1, min(minutes, MAX_MINUTES))
    try:
        attempts = int(raw.get("attempts") or 1)
    except (TypeError, ValueError):
        attempts = 1
    s["attempts"] = max(1, min(attempts, MAX_ATTEMPTS))
    s["keep"] = raw.get("keep") if raw.get("keep") in KEEP else "best"
    s["shuffle_q"] = raw.get("shuffle_q") is True
    s["shuffle_c"] = raw.get("shuffle_c") is True
    s["paging"] = "one" if raw.get("paging") == "one" else "all"
    s["after_close"] = raw.get("after_close") is True and "closes_at" in s
    cert = raw.get("cert")
    if isinstance(cert, (int, float)) and not isinstance(cert, bool) or (isinstance(cert, str) and cert.isdigit()):
        s["cert"] = max(50, min(int(cert), 100))
    return s


def mark_of(quiz: dict, qid: str) -> float:
    return quiz.get("settings", {}).get("marks", {}).get(qid, 1)


def _quiz(row) -> dict:
    d = dict(row)
    d["questions"] = json.loads(d["questions"])
    d["is_open"] = bool(d["is_open"])
    d["mode"] = d.get("mode") if d.get("mode") in MODES else "class"
    try:
        d["settings"] = json.loads(d.get("settings") or "{}")
    except ValueError:
        d["settings"] = {}
    return d


def state(quiz: dict, now: datetime | None = None) -> str:
    """open, soon (an online quiz before its time) or closed."""
    if not quiz["is_open"]:
        return "closed"
    if quiz["mode"] != "online":
        return "open"
    now = now or datetime.now(timezone.utc)
    st = quiz["settings"]
    if st.get("opens_at") and now < _at(st["opens_at"]):
        return "soon"
    if st.get("closes_at") and now >= _at(st["closes_at"]):
        return "closed"
    return "open"


def create(uid: int, gid: int, title: str, questions, show: str, mode: str = "class", settings=None) -> dict:
    title = _name(title)[:MAX_TITLE] or "اختبار قصير"
    qs = clean_questions(questions)
    show = show if show in SHOW else "full"
    mode = mode if mode in MODES else "class"
    st = clean_settings(settings, qs, mode)
    with db.connect() as conn:
        cur = conn.execute("INSERT INTO quizzes(user_id, grade_id, token, title, questions, show, created_at, mode, settings) "
                           "VALUES(?,?,?,?,?,?,?,?,?)",
                           (uid, gid, secrets.token_urlsafe(9), title, json.dumps(qs, ensure_ascii=False), show, _now(), mode,
                            json.dumps(st, ensure_ascii=False)))
        old = [r["id"] for r in conn.execute("SELECT id FROM quizzes WHERE user_id=? AND grade_id=? ORDER BY id DESC LIMIT -1 OFFSET ?",
                                              (uid, gid, MAX_QUIZZES))]
        for qid in old:
            conn.execute("DELETE FROM quiz_answers WHERE quiz_id=?", (qid,))
            conn.execute("DELETE FROM quizzes WHERE id=?", (qid,))
    return get(uid, gid, cur.lastrowid)


def list_for(uid: int, gid: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("""SELECT q.*, (SELECT COUNT(*) FROM quiz_answers a WHERE a.quiz_id=q.id AND a.status='done') AS answers,
                                      (SELECT COUNT(*) FROM quiz_answers a WHERE a.quiz_id=q.id AND a.status='started') AS solving
                               FROM quizzes q WHERE q.user_id=? AND q.grade_id=? ORDER BY q.id DESC""", (uid, gid)).fetchall()
    out = []
    for r in rows:
        d = _quiz(r)
        out.append({"id": d["id"], "token": d["token"], "title": d["title"], "show": d["show"], "is_open": d["is_open"],
                    "created_at": d["created_at"], "questions": len(d["questions"]), "answers": r["answers"],
                    "solving": r["solving"], "mode": d["mode"], "state": state(d),
                    "closes_at": d["settings"].get("closes_at"), "opens_at": d["settings"].get("opens_at")})
    return out


def _owned(conn, uid: int, gid: int, qid: int):
    return conn.execute("SELECT * FROM quizzes WHERE id=? AND user_id=? AND grade_id=?", (qid, uid, gid)).fetchone()


def score(quiz: dict, answers: dict, essay: dict) -> dict:
    """Marks of one attempt: auto (mcq, tf), essays (given by the teacher), and how many essays still wait."""
    auto, given, waiting, top = 0.0, 0.0, 0, 0.0
    for q in quiz["questions"]:
        m = mark_of(quiz, q["id"])
        top += m
        a = answers.get(q["id"])
        if q["kind"] == "essay":
            if q["id"] in essay:
                given += min(essay[q["id"]], m)
            elif a:
                waiting += 1
        elif a is not None and a == q["answer"]:
            auto += m
    return {"auto": auto, "essay": given, "total": auto + given, "max": top, "waiting": waiting}


def _counted(quiz: dict, sub: dict) -> dict:
    """The score that counts for a student: the last attempt, or the best of them if the teacher said so."""
    now = score(quiz, sub["answers"], sub["essay"])
    if quiz["settings"].get("keep", "best") != "best" or not sub["history"]:
        return now
    every = [score(quiz, h.get("answers", {}), h.get("essay", {})) for h in sub["history"]]
    if sub["status"] == "done":
        every.append(now)
    return max(every, key=lambda x: x["total"]) if every else now


def _finish(conn, quiz: dict, row, answers: dict | None = None) -> None:
    """Close an attempt with what was sent, or with the last saved copy when the time ran out."""
    kept = answers if answers is not None else json.loads(row["draft"] or "{}")
    conn.execute("UPDATE quiz_answers SET status='done', answers=?, draft='{}', created_at=? WHERE id=?",
                 (json.dumps(kept, ensure_ascii=False), _now(), row["id"]))


def _late(row, now: datetime) -> bool:
    d = _at(row["deadline"])
    return bool(d and now > d + timedelta(seconds=GRACE))


def _expire(conn, quiz: dict) -> None:
    """Attempts whose time ran out (or whose quiz closed) end with what was saved."""
    now = datetime.now(timezone.utc)
    closed = state(quiz, now) == "closed"
    for row in conn.execute("SELECT * FROM quiz_answers WHERE quiz_id=? AND status='started'", (quiz["id"],)).fetchall():
        if closed or _late(row, now):
            _finish(conn, quiz, row)


def _sub(row) -> dict:
    s = {k: row[k] for k in ("id", "name", "student_id", "created_at", "status", "started_at", "deadline", "leaves", "attempt")}
    s["answers"], s["essay"] = json.loads(row["answers"]), json.loads(row["essay"])
    s["history"] = json.loads(row["history"] or "[]")
    return s


def get(uid: int, gid: int, qid: int) -> dict | None:
    with db.connect() as conn:
        row = _owned(conn, uid, gid, qid)
        if not row:
            return None
        quiz = _quiz(row)
        _expire(conn, quiz)
        subs = [_sub(r) for r in conn.execute("SELECT * FROM quiz_answers WHERE quiz_id=? ORDER BY id", (qid,))]
    for s in subs:
        s["score"] = _counted(quiz, s)
        s["attempts"] = len(s["history"]) + (1 if s["status"] == "done" else 0)
        if s["status"] == "started" and not s["history"]:  # solving their first attempt: nothing counts yet
            s["score"] = dict(s["score"], total=0, auto=0, essay=0)
        start, end = _at(s["started_at"]), _at(s["created_at"])
        s["seconds"] = int((end - start).total_seconds()) if s["status"] == "done" and start and end and end >= start else None
        del s["history"]
    quiz["submissions"] = subs
    quiz["state"] = state(quiz)
    quiz["max"] = sum(mark_of(quiz, q["id"]) for q in quiz["questions"])
    return quiz


def update(uid: int, gid: int, qid: int, *, is_open=None, show=None, title=None, settings=None) -> dict:
    with db.connect() as conn:
        row = _owned(conn, uid, gid, qid)
        if not row:
            raise LookupError("quiz not found")
        if is_open is not None:
            conn.execute("UPDATE quizzes SET is_open=? WHERE id=?", (1 if is_open else 0, qid))
        if show in SHOW:
            conn.execute("UPDATE quizzes SET show=? WHERE id=?", (show, qid))
        if title is not None and _name(title):
            conn.execute("UPDATE quizzes SET title=? WHERE id=?", (_name(title)[:MAX_TITLE], qid))
        if isinstance(settings, dict):
            q = _quiz(row)
            st = clean_settings(settings, q["questions"], q["mode"], q["settings"])
            conn.execute("UPDATE quizzes SET settings=? WHERE id=?", (json.dumps(st, ensure_ascii=False), qid))
    return get(uid, gid, qid)


def delete(uid: int, gid: int, qid: int) -> bool:
    with db.connect() as conn:
        if not _owned(conn, uid, gid, qid):
            return False
        conn.execute("DELETE FROM quiz_answers WHERE quiz_id=?", (qid,))
        conn.execute("DELETE FROM quizzes WHERE id=?", (qid,))
    return True


def mark_essays(uid: int, gid: int, qid: int, sub_id: int, marks: dict) -> dict:
    """The teacher's marks for the essay answers of one attempt: 0 up to the question's mark, in halves."""
    with db.connect() as conn:
        row = _owned(conn, uid, gid, qid)
        if not row:
            raise LookupError("quiz not found")
        quiz = _quiz(row)
        essays = {q["id"] for q in quiz["questions"] if q["kind"] == "essay"}
        kept = {}
        for k, v in (marks or {}).items():
            x = _half(v, mark_of(quiz, k)) if k in essays else None
            if x is not None:
                kept[k] = x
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
    """A student who sent by mistake (or under a wrong name) can start again once the teacher removes it."""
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


def _public_q(quiz: dict, q: dict, rnd: random.Random | None = None) -> dict:
    item = {"id": q["id"], "kind": q["kind"], "text": q["text"], "mark": mark_of(quiz, q["id"])}
    if q["kind"] == "mcq":
        item["choices"] = [(i, c) for i, c in enumerate(q["choices"]) if c]
        if rnd:
            rnd.shuffle(item["choices"])
    return item


def public(quiz: dict) -> dict:
    """What the student's page may know: the questions without their answers (an online quiz: only about it)."""
    out = {"title": quiz["title"], "is_open": state(quiz) == "open", "mode": quiz["mode"], "count": len(quiz["questions"])}
    if quiz["mode"] != "online":
        out["questions"] = [_public_q(quiz, q) for q in quiz["questions"]]
        return out
    st = quiz["settings"]
    out.update(state=state(quiz), code=bool(st.get("code")), minutes=st.get("minutes"), attempts=st.get("attempts", 1),
               opens_at=st.get("opens_at"), closes_at=st.get("closes_at"), paging=st.get("paging", "all"),
               max=sum(mark_of(quiz, q["id"]) for q in quiz["questions"]))
    return out


def _keep_answers(quiz: dict, answers) -> dict:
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
    return kept


def _review(quiz: dict, kept: dict) -> list[dict]:
    return [{"id": q["id"], "kind": q["kind"], "text": q["text"], "mine": kept.get(q["id"]), "mark": mark_of(quiz, q["id"]),
             "right": q["choices"][q["answer"]] if q["kind"] == "mcq" else q["answer"] if q["kind"] == "tf" else None,
             "ok": None if q["kind"] == "essay" else kept.get(q["id"]) == q["answer"],
             "mine_text": q["choices"][kept[q["id"]]] if q["kind"] == "mcq" and q["id"] in kept else None}
            for q in quiz["questions"]]


def _result(quiz: dict, kept: dict, essay: dict | None = None) -> dict:
    result = {"ok": True, "show": quiz["show"]}
    if quiz["show"] in ("full", "score"):
        sc = score(quiz, kept, essay or {})
        result["score"] = {k: sc[k] for k in ("auto", "total", "max", "waiting")}
    if quiz["show"] == "full":
        result["review"] = _review(quiz, kept)
    return result


def submit(token: str, name: str, answers) -> dict:
    """«فصلي بالجوال»: the name and the answers in one go."""
    quiz = by_token(token)
    if not quiz:
        raise QuizError("رابط الاختبار غير صحيح.")
    if quiz["mode"] == "online":
        raise QuizError("ابدأ الاختبار من صفحته.")
    if not quiz["is_open"]:
        raise QuizError("أُغلق هذا الاختبار؛ لم يعد يستقبل إجابات.")
    name = _name(name)
    if len(name) < 2:
        raise QuizError("اكتب اسمك.")
    kept = _keep_answers(quiz, answers)
    with db.connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM quiz_answers WHERE quiz_id=?", (quiz["id"],)).fetchone()[0]
        if n >= MAX_ANSWERS:
            raise QuizError("اكتمل عدد الإجابات في هذا الاختبار.")
        if conn.execute("SELECT 1 FROM quiz_answers WHERE quiz_id=? AND name_key=?", (quiz["id"], name_key(name))).fetchone():
            raise QuizError("أُرسلت إجابة بهذا الاسم من قبل؛ إن كان خطأ فاطلب من معلمك حذفها.")
        conn.execute("INSERT INTO quiz_answers(quiz_id, name, name_key, answers, created_at) VALUES(?,?,?,?,?)",
                     (quiz["id"], name, name_key(name), json.dumps(kept, ensure_ascii=False), _now()))
    return _result(quiz, kept)


# ---------- «إلكتروني»: start, save as it goes, send, then the result and the certificate ----------

def _online(token: str) -> dict:
    quiz = by_token(token)
    if not quiz:
        raise QuizError("رابط الاختبار غير صحيح.")
    if quiz["mode"] != "online":
        raise QuizError("هذا الاختبار يُحل من صفحته مباشرة.")
    return quiz


def _paper(quiz: dict, row) -> dict:
    """The questions as this student sees them: in their own order if the teacher shuffles."""
    st = quiz["settings"]
    rnd = random.Random(row["seed"] or 0)
    qs = list(quiz["questions"])
    if st.get("shuffle_q"):
        rnd.shuffle(qs)
    items = [_public_q(quiz, q, rnd if st.get("shuffle_c") else None) for q in qs]
    return {"session": row["session"], "name": row["name"], "questions": items, "deadline": row["deadline"],
            "draft": json.loads(row["draft"] or "{}"), "paging": st.get("paging", "all"), "attempt": row["attempt"],
            "attempts": st.get("attempts", 1), "now": _now(), "leaves": row["leaves"]}


def _session_row(conn, quiz: dict, session) -> dict | None:
    if not isinstance(session, str) or not 10 <= len(session) <= 64:
        return None
    return conn.execute("SELECT * FROM quiz_answers WHERE quiz_id=? AND session=?", (quiz["id"], session)).fetchone()


def start(token: str, name: str, code: str, session: str | None = None) -> dict:
    quiz = _online(token)
    st = quiz["settings"]
    with db.connect() as conn:
        _expire(conn, quiz)
        mine = _session_row(conn, quiz, session)
        if mine and mine["status"] == "started":  # back on the same device: carry on
            return _paper(quiz, mine)
        now_state = state(quiz)
        if now_state == "soon":
            raise QuizError("لم يبدأ وقت الاختبار بعد.")
        if now_state == "closed":
            raise QuizError("انتهى وقت هذا الاختبار؛ لم يعد يستقبل إجابات.")
        if st.get("code") and name_key(code or "") != name_key(st["code"]):
            raise QuizError(WRONG_CODE)
        name = _name(name)
        if len(name) < 2:
            raise QuizError("اكتب اسمك.")
        row = conn.execute("SELECT * FROM quiz_answers WHERE quiz_id=? AND name_key=?", (quiz["id"], name_key(name))).fetchone()
        now = datetime.now(timezone.utc)
        deadline = None
        if st.get("minutes"):
            deadline = now + timedelta(minutes=st["minutes"])
        if st.get("closes_at"):
            closes = _at(st["closes_at"])
            deadline = min(deadline, closes) if deadline else closes
        dl = deadline.isoformat(timespec="seconds") if deadline else None
        seed = secrets.randbelow(2 ** 31)
        if row:
            if row["status"] == "started":
                raise QuizError("بدأ أحد الاختبار بهذا الاسم من جهاز آخر. أكمل من الجهاز نفسه، أو اطلب من معلمك حذف المحاولة.")
            if not mine or mine["id"] != row["id"]:
                raise QuizError("أُرسلت إجابة بهذا الاسم من قبل؛ إن كان خطأ فاطلب من معلمك حذفها.")
            if row["attempt"] >= st.get("attempts", 1):
                raise QuizError("استنفدت عدد المحاولات المسموح في هذا الاختبار.")
            history = json.loads(row["history"] or "[]")
            history.append({"answers": json.loads(row["answers"]), "essay": json.loads(row["essay"]), "at": row["created_at"]})
            new = secrets.token_urlsafe(24)
            conn.execute("""UPDATE quiz_answers SET status='started', session=?, answers='{}', essay='{}', draft='{}', leaves=0,
                            attempt=attempt+1, history=?, started_at=?, deadline=?, seed=?, created_at=? WHERE id=?""",
                         (new, json.dumps(history, ensure_ascii=False), _now(), dl, seed, _now(), row["id"]))
        else:
            if conn.execute("SELECT COUNT(*) FROM quiz_answers WHERE quiz_id=?", (quiz["id"],)).fetchone()[0] >= MAX_ANSWERS:
                raise QuizError("اكتمل عدد الطلاب في هذا الاختبار.")
            new = secrets.token_urlsafe(24)
            conn.execute("""INSERT INTO quiz_answers(quiz_id, name, name_key, answers, created_at, status, session, started_at,
                            deadline, seed) VALUES(?,?,?,'{}',?,'started',?,?,?,?)""",
                         (quiz["id"], name, name_key(name), _now(), new, _now(), dl, seed))
        return _paper(quiz, _session_row(conn, quiz, new))


def save(token: str, session: str, answers, leaves) -> dict:
    """What the student has answered so far, kept on the server; and how many times they left the page."""
    quiz = _online(token)
    with db.connect() as conn:
        row = _session_row(conn, quiz, session)
        if not row:
            raise QuizError("انتهت هذه المحاولة؛ افتح رابط الاختبار من جديد.")
        if row["status"] != "started":
            return {"done": True}
        if _late(row, datetime.now(timezone.utc)) or state(quiz) == "closed":
            _finish(conn, quiz, row)
            return {"done": True}
        try:
            left = max(row["leaves"], min(int(leaves or 0), 999))
        except (TypeError, ValueError):
            left = row["leaves"]
        conn.execute("UPDATE quiz_answers SET draft=?, leaves=? WHERE id=?",
                     (json.dumps(_keep_answers(quiz, answers), ensure_ascii=False), left, row["id"]))
    return {"ok": True}


def send(token: str, session: str, answers, leaves=None) -> dict:
    quiz = _online(token)
    with db.connect() as conn:
        row = _session_row(conn, quiz, session)
        if not row:
            raise QuizError("انتهت هذه المحاولة؛ افتح رابط الاختبار من جديد.")
        if row["status"] == "started":
            try:
                left = max(row["leaves"], min(int(leaves or 0), 999))
            except (TypeError, ValueError):
                left = row["leaves"]
            conn.execute("UPDATE quiz_answers SET leaves=? WHERE id=?", (left, row["id"]))
            late = _late(row, datetime.now(timezone.utc)) or state(quiz) == "closed"
            _finish(conn, quiz, row, None if late else _keep_answers(quiz, answers))
    return result(token, session)


def result(token: str, session: str) -> dict:
    """What the student may see of their attempt now, by the teacher's choice."""
    quiz = _online(token)
    with db.connect() as conn:
        _expire(conn, quiz)
        row = _session_row(conn, quiz, session)
    if not row:
        raise QuizError("لا توجد محاولة محفوظة على هذا الجهاز.")
    if row["status"] == "started":
        return {"started": True}
    st = quiz["settings"]
    out = {"ok": True, "name": row["name"], "attempt": row["attempt"], "attempts": st.get("attempts", 1),
           "again": row["attempt"] < st.get("attempts", 1) and state(quiz) == "open"}
    if st.get("after_close") and state(quiz) != "closed":
        return dict(out, show=quiz["show"], wait=st.get("closes_at"))
    kept, essay = json.loads(row["answers"]), json.loads(row["essay"])
    out.update(_result(quiz, kept, essay))
    if cert_ok(quiz, row):
        out["cert"] = True
    return out


def cert_ok(quiz: dict, row) -> bool:
    """A certificate for a mark at or above the teacher's percent, once the essays are marked and the result is out."""
    st = quiz["settings"]
    if not st.get("cert") or row["status"] != "done" or quiz["show"] == "none":
        return False
    if st.get("after_close") and state(quiz) != "closed":
        return False
    sc = score(quiz, json.loads(row["answers"]), json.loads(row["essay"]))
    return not sc["waiting"] and sc["max"] > 0 and 100 * sc["total"] / sc["max"] >= st["cert"]


def cert_for(token: str, session: str) -> tuple[dict, str] | None:
    quiz = _online(token)
    with db.connect() as conn:
        row = _session_row(conn, quiz, session)
    if not row or not cert_ok(quiz, row):
        return None
    return quiz, row["name"]


def qr_svg(url: str) -> str:
    import segno
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=8, border=2, dark="#111", light="#fff", xmldecl=False, svgns=True)
    return buf.getvalue().decode()
