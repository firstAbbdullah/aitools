"""اختبار قصير بالجوال: made from bank questions, answered without an account, marked at once (essays by the teacher)."""
from conftest import browser

QS = [
    {"id": "q1", "kind": "mcq", "text": "عاصمة المملكة؟", "choices": ["جدة", "الرياض", "مكة"], "answer": 1},
    {"id": "q2", "kind": "tf", "text": "الشمس نجم.", "answer": True},
    {"id": "q3", "kind": "essay", "text": "اشرح دورة الماء.", "answer": "تبخر ثم تكاثف ثم هطول"},
    {"id": "q4", "kind": "mcq", "text": "بلا إجابة", "choices": ["أ", "ب"], "answer": None},  # left out: no answer set
]


def _setup(c):
    gid = c.post("/profile/question-bank/grades", json={"name": "ثالث متوسط"}).json()["grade"]["id"]
    roster = c.put(f"/profile/classes/{gid}/students", json={"students": [{"name": "سعد محمد العتيبي"}, {"name": "خالد فهد"}]}).json()["students"]
    return gid, roster


def test_quiz_flow(make_user):
    c, _ = make_user()
    gid, roster = _setup(c)
    q = c.post(f"/profile/classes/{gid}/quizzes", json={"title": "اختبار الوحدة الأولى", "questions": QS, "show": "full"}).json()
    assert len(q["questions"]) == 3 and "/q/" in q["link"]
    token = q["link"].rsplit("/", 1)[1]
    assert c.get(f"/profile/classes/{gid}/quizzes/{q['id']}/qr.svg").text.lstrip().startswith("<svg")
    # the student's page has the questions but not the answers
    s = browser()
    page = s.get(f"/q/{token}").text
    assert "عاصمة المملكة؟" in page and "تبخر ثم تكاثف" not in page
    assert s.post(f"/q/{token}", json={"name": " ", "answers": {}}).status_code == 400
    r = s.post(f"/q/{token}", json={"name": "سعد محمد العتيبى", "answers": {"q1": 1, "q2": False, "q3": "يتبخر الماء"}}).json()
    assert r["score"] == {"auto": 1, "total": 1, "max": 3, "waiting": 1}
    assert r["review"][0]["ok"] is True and r["review"][1]["ok"] is False and r["review"][1]["right"] is True
    # one submission per name, spelled alike
    assert "أُرسلت إجابة بهذا الاسم" in browser().post(f"/q/{token}", json={"name": "سعد  محمد العتيبي", "answers": {}}).json()["detail"]
    browser().post(f"/q/{token}", json={"name": "طالب جديد", "answers": {"q1": 0}})
    # the teacher: matched by name, essays marked by hand, then a column in the grade book
    v = c.get(f"/profile/classes/{gid}/quizzes/{q['id']}").json()
    subs = {x["name"]: x for x in v["submissions"]}
    saad = subs["سعد محمد العتيبى"]
    assert v["matches"][str(saad["id"])] == roster[0]["id"] and v["matches"][str(subs["طالب جديد"]["id"])] is None
    v = c.post(f"/profile/classes/{gid}/quizzes/{q['id']}/answers/{saad['id']}", json={"essay": {"q3": 0.5, "q1": 1}}).json()
    assert next(x for x in v["submissions"] if x["id"] == saad["id"])["score"] == {"auto": 1, "essay": 0.5, "total": 1.5, "max": 3, "waiting": 0}
    other = subs["طالب جديد"]["id"]
    c.post(f"/profile/classes/{gid}/quizzes/{q['id']}/answers/{other}", json={"student_id": roster[1]["id"]})
    r = c.post(f"/profile/classes/{gid}/quizzes/{q['id']}/to-marks", json={"name": "قصير 1"}).json()
    assert r["added"] == 2
    book = c.get(f"/profile/classes/{gid}/marks").json()["books"][0]
    col = book["columns"][-1]
    assert col["name"] == "قصير 1" and col["max"] == 3
    assert book["values"][roster[0]["id"]][col["id"]] == 1.5 and book["values"][roster[1]["id"]][col["id"]] == 0
    # closed: no more answers; the score-only and nothing views
    c.post(f"/profile/classes/{gid}/quizzes/{q['id']}", json={"is_open": False})
    assert browser().post(f"/q/{token}", json={"name": "متأخر", "answers": {}}).status_code == 400
    c.post(f"/profile/classes/{gid}/quizzes/{q['id']}", json={"is_open": True, "show": "none"})
    r = browser().post(f"/q/{token}", json={"name": "ثالث", "answers": {"q1": 1}}).json()
    assert "score" not in r and "review" not in r
    c.post(f"/profile/classes/{gid}/quizzes/{q['id']}", json={"show": "score"})
    r = browser().post(f"/q/{token}", json={"name": "رابع", "answers": {"q1": 1}}).json()
    assert r["score"]["auto"] == 1 and "review" not in r
    # someone else's quiz is out of reach; deleting stops the link
    other_c, _ = make_user()
    assert other_c.get(f"/profile/classes/{gid}/quizzes/{q['id']}").status_code == 404
    assert c.delete(f"/profile/classes/{gid}/quizzes/{q['id']}").json()["ok"]
    assert browser().get(f"/q/{token}").status_code == 404


def test_quiz_needs_answered_questions(make_user):
    c, _ = make_user()
    gid, _ = _setup(c)
    r = c.post(f"/profile/classes/{gid}/quizzes", json={"questions": [QS[3]]})
    assert r.status_code == 400


def test_online_quiz(make_user):
    """«إلكتروني»: an entry code, the work saved as it goes, a send, a second attempt that keeps the best, the result
    after closing, the certificate, a time window, and marks that reach the grade book only by the teacher's hand."""
    import json as _json
    from datetime import datetime, timedelta, timezone

    import db
    c, _ = make_user()
    gid, roster = _setup(c)
    settings = {"code": "ABC", "minutes": 10, "attempts": 2, "keep": "best", "shuffle_q": True, "shuffle_c": True,
                "cert": 80, "marks": {"q1": 3}}
    q = c.post(f"/profile/classes/{gid}/quizzes", json={"title": "إلكتروني", "questions": QS, "show": "full", "mode": "online",
                                                       "settings": settings}).json()
    assert q["mode"] == "online" and q["max"] == 5 and q["settings"]["minutes"] == 10
    token = q["link"].rsplit("/", 1)[1]
    s = browser()
    page = s.get(f"/q/{token}").text
    assert "عاصمة المملكة؟" not in page and "رمز الدخول" in page  # the questions come only after starting
    assert s.post(f"/q/{token}/start", json={"name": "سعد محمد العتيبي", "code": "xyz"}).status_code == 400
    p = s.post(f"/q/{token}/start", json={"name": "سعد محمد العتيبي", "code": "abc"}).json()
    sid = p["session"]
    assert len(p["questions"]) == 3 and "answer" not in _json.dumps(p["questions"]) and p["deadline"]
    # someone else with the same name on another device cannot take it over
    assert s.post(f"/q/{token}/start", json={"name": "سعد محمد العتيبي", "code": "abc"}).status_code == 400
    assert s.post(f"/q/{token}/save", json={"session": sid, "answers": {"q1": 0}, "leaves": 2}).json()["ok"]
    again = s.post(f"/q/{token}/start", json={"session": sid}).json()  # the page reopened: carries on
    assert again["draft"] == {"q1": 0} and again["leaves"] == 2
    live = c.get(f"/profile/classes/{gid}/quizzes/{q['id']}").json()
    assert live["submissions"][0]["status"] == "started"
    r = s.post(f"/q/{token}/send", json={"session": sid, "answers": {"q1": 0, "q2": True}, "leaves": 2}).json()
    assert r["score"]["total"] == 1 and r["again"] and not r.get("cert")
    # the second attempt: full marks on the auto questions, the essay marked by the teacher
    p2 = s.post(f"/q/{token}/start", json={"session": sid, "name": "سعد محمد العتيبي", "code": "ABC"}).json()
    r = s.post(f"/q/{token}/send", json={"session": p2["session"], "answers": {"q1": 1, "q2": True, "q3": "تبخر"}}).json()
    assert r["score"]["total"] == 4 and r["score"]["waiting"] == 1 and not r["again"]
    assert s.post(f"/q/{token}/start", json={"session": p2["session"], "name": "سعد محمد العتيبي", "code": "ABC"}).status_code == 400
    one = c.get(f"/profile/classes/{gid}/quizzes/{q['id']}").json()["submissions"][0]
    assert one["attempts"] == 2 and one["leaves"] == 0 and one["score"]["total"] == 4
    c.post(f"/profile/classes/{gid}/quizzes/{q['id']}/answers/{one['id']}", json={"essay": {"q3": 1}})
    r = s.post(f"/q/{token}/result", json={"session": p2["session"]}).json()
    assert r["score"]["total"] == 5 and r["cert"]
    pdf = s.post(f"/q/{token}/certificate/pdf", json={"session": p2["session"]})
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert s.post(f"/q/{token}/certificate/pdf", json={"session": "x" * 20}).status_code == 403
    # nothing reached the grade book until the teacher moved it, and only for the students picked
    assert not (c.get(f"/profile/classes/{gid}/marks").json().get("books") or [{}])[0].get("values")
    assert c.post(f"/profile/classes/{gid}/quizzes/{q['id']}/to-marks", json={"subs": []}).status_code == 400
    moved = c.post(f"/profile/classes/{gid}/quizzes/{q['id']}/to-marks", json={"subs": [one["id"]]}).json()
    assert moved["added"] == 1
    # a timer that ran out ends the attempt with what was saved
    p3 = browser().post(f"/q/{token}/start", json={"name": "خالد فهد", "code": "ABC"}).json()
    browser().post(f"/q/{token}/save", json={"session": p3["session"], "answers": {"q2": True}})
    with db.connect() as conn:
        conn.execute("UPDATE quiz_answers SET deadline=? WHERE session=?",
                     ((datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(), p3["session"]))
    late = browser().post(f"/q/{token}/send", json={"session": p3["session"], "answers": {"q1": 1, "q2": True}}).json()
    assert late["score"]["total"] == 1  # the late send does not count; the saved copy does
    # the result can wait until the quiz closes; a quiz not open yet refuses to start
    soon = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    later = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    q2 = c.post(f"/profile/classes/{gid}/quizzes", json={"title": "لاحقًا", "questions": QS, "mode": "online",
                                                        "settings": {"opens_at": soon, "closes_at": later}}).json()
    t2 = q2["link"].rsplit("/", 1)[1]
    assert browser().post(f"/q/{t2}/start", json={"name": "سعد"}).status_code == 400
    q3 = c.post(f"/profile/classes/{gid}/quizzes", json={"title": "بعد الإغلاق", "questions": QS, "mode": "online",
                                                        "settings": {"closes_at": later, "after_close": True}}).json()
    t3 = q3["link"].rsplit("/", 1)[1]
    b = browser()
    p4 = b.post(f"/q/{t3}/start", json={"name": "سعد"}).json()
    r = b.post(f"/q/{t3}/send", json={"session": p4["session"], "answers": {"q1": 1}}).json()
    assert r["wait"] and "score" not in r
    c.post(f"/profile/classes/{gid}/quizzes/{q3['id']}", json={"is_open": False})
    assert b.post(f"/q/{t3}/result", json={"session": p4["session"]}).json()["score"]["total"] == 1
    assert c.post(f"/profile/classes/{gid}/quizzes", json={"title": "x", "questions": QS, "mode": "online",
                                                          "settings": {"closes_at": "2001-01-01T00:00:00Z"}}).status_code == 400


def test_entry_code_guesses_wait_and_names_stay_text(make_user):
    import main
    import quiz_stats
    import branding
    c, _ = make_user()
    gid, _ = _setup(c)
    q = c.post(f"/profile/classes/{gid}/quizzes", json={"title": "رمز", "questions": QS, "show": "score", "mode": "online",
                                                         "settings": {"code": "7391"}}).json()
    token = q["link"].rsplit("/", 1)[-1]
    main._code_fails.clear()
    s = browser()
    for i in range(main.CODE_TRIES):
        assert s.post(f"/q/{token}/start", json={"name": "طالب", "code": str(1000 + i)}).status_code == 400
    blocked = s.post(f"/q/{token}/start", json={"name": "طالب", "code": "7391"})
    assert blocked.status_code == 429  # even the right code waits: the guesser learns nothing
    main._code_fails.clear()
    assert s.post(f"/q/{token}/start", json={"name": "طالب", "code": "7391"}).status_code == 200
    # a name or an answer with markup in it is printed as it is, not read as formatting
    branding.register_fonts()
    quiz_stats._cell('<font size="60">سعد</font> <img src="x.png"/> x < 5').wrap(300, 100)
