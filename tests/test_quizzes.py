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
    assert r["score"] == {"auto": 1, "max": 3, "waiting": 1}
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
