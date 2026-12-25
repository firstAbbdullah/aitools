"""بنك الأسئلة: the teacher's own grades, the subjects of each, and per term units, lessons and questions."""
import question_bank as qb
from conftest import browser

TERMS = {"1": {"units": [{"id": "u1", "name": "المادة وتغيراتها", "lessons": [{"id": "l1", "name": "حالات المادة", "questions": [
    {"id": "q1", "kind": "tf", "text": "الماء يغلي عند 100 درجة", "answer": True, "level": "easy"},
    {"id": "q2", "kind": "mcq", "text": "من حالات المادة:", "choices": ["الصلبة", "الضوء", "", ""], "answer": 0},
    {"id": "q3", "kind": "essay", "text": "اشرح التبخر.", "lines": 4, "answer": "تحوّل السائل إلى غاز"},
    {"id": "q4", "kind": "tf", "text": "   "}]}]}]},
    "2": {"units": [{"name": "", "lessons": [{"name": "", "questions": [{"kind": "tf", "text": "س"}]}]}]}}


def _grade(c, name):
    r = c.post("/profile/question-bank/grades", json={"name": name})
    assert r.status_code == 200, r.text
    return r.json()["grade"]


def _subject(c, gid, name):
    r = c.post(f"/profile/question-bank/grades/{gid}/subjects", json={"name": name})
    assert r.status_code == 200, r.text
    return r.json()["subject"]


def test_grades_subjects_and_terms(make_user):
    c, _ = make_user()
    a = _grade(c, "أول متوسط")
    b = _grade(c, "شعبة أ — دورة الإسعافات")
    assert c.post("/profile/question-bank/grades", json={"name": "أول متوسط"}).status_code == 400, "the same name twice"
    sci = _subject(c, a["id"], "العلوم")
    assert sci["terms"] == {"1": {"units": []}, "2": {"units": []}, "3": {"units": []}}
    assert c.post(f"/profile/question-bank/grades/{a['id']}/subjects", json={"name": "العلوم"}).status_code == 400
    _subject(c, b["id"], "العلوم")  # the same subject in another grade is fine
    saved = c.put(f"/profile/question-bank/subjects/{sci['id']}", json={"terms": TERMS})
    assert saved.status_code == 200, saved.text
    assert saved.json()["subject"]["counts"]["terms"] == {"1": 3, "2": 1, "3": 0}, "the empty question is dropped"
    full = c.get(f"/profile/question-bank/subjects/{sci['id']}").json()["subject"]
    q = {x["id"]: x for x in full["terms"]["1"]["units"][0]["lessons"][0]["questions"]}
    assert q["q1"]["answer"] is True and q["q2"]["answer"] == 0 and q["q3"]["lines"] == 4
    assert full["terms"]["2"]["units"][0]["name"] == "الوحدة 1" and full["terms"]["2"]["units"][0]["lessons"][0]["name"] == "الدرس 1"
    # the tree: grades in the order added, their subjects with counts, no questions
    tree = c.get("/profile/question-bank").json()
    assert [g["name"] for g in tree["grades"]] == ["أول متوسط", "شعبة أ — دورة الإسعافات"]
    first = tree["grades"][0]["subjects"][0]
    assert first["name"] == "العلوم" and first["counts"]["questions"] == 4 and "terms" not in first
    # rename, then delete a grade with its subjects
    assert c.put(f"/profile/question-bank/subjects/{sci['id']}", json={"name": "علوم"}).json()["subject"]["name"] == "علوم"
    assert c.get(f"/profile/question-bank/subjects/{sci['id']}").json()["subject"]["counts"]["questions"] == 4, "renaming keeps the questions"
    assert c.put(f"/profile/question-bank/grades/{a['id']}", json={"name": "الأول المتوسط"}).json()["ok"]
    assert c.put(f"/profile/question-bank/grades/{a['id']}", json={"name": b["name"]}).status_code == 400
    assert c.delete(f"/profile/question-bank/grades/{a['id']}").json()["ok"]
    assert c.get(f"/profile/question-bank/subjects/{sci['id']}").status_code == 404
    assert [g["name"] for g in c.get("/profile/question-bank").json()["grades"]] == ["شعبة أ — دورة الإسعافات"]


def test_each_teacher_sees_only_their_own(make_user):
    a, _ = make_user()
    b, _ = make_user()
    g = _grade(a, "ثالث متوسط")
    s = _subject(a, g["id"], "الرياضيات")
    assert b.get(f"/profile/question-bank/subjects/{s['id']}").status_code == 404
    assert b.put(f"/profile/question-bank/subjects/{s['id']}", json={"terms": TERMS}).status_code == 404
    assert b.delete(f"/profile/question-bank/subjects/{s['id']}").status_code == 404
    assert b.post(f"/profile/question-bank/grades/{g['id']}/subjects", json={"name": "س"}).status_code == 404
    assert b.put(f"/profile/question-bank/grades/{g['id']}", json={"name": "س"}).status_code == 404
    assert b.delete(f"/profile/question-bank/grades/{g['id']}").status_code == 404
    assert b.get("/profile/question-bank").json()["grades"] == []
    assert browser().get("/profile/question-bank").status_code == 401
    assert browser().get("/classes", follow_redirects=False).status_code in (302, 303)


def test_bad_input_is_cleaned_or_refused(make_user, monkeypatch):
    c, _ = make_user()
    assert "الصف" in c.post("/profile/question-bank/grades", json={"name": "  "}).json()["detail"]
    g = _grade(c, "<b>صف</b>" * 30)
    assert len(g["name"]) <= qb.MAX_NAME
    s = _subject(c, g["id"], "مادة")
    many = {"terms": {"1": {"units": [{"name": "و", "lessons": [{"name": "د", "questions": [{"kind": "tf", "text": "س"}] * (qb.MAX_QUESTIONS + 1)}]}]}}}
    assert "الحد" in c.put(f"/profile/question-bank/subjects/{s['id']}", json=many).json()["detail"]
    odd = {"terms": {"9": {"units": [{"name": "ضائع"}]}, "1": {"units": [{"id": "../x", "lessons": [{"questions": [
        {"id": "q", "kind": "bad", "text": "\x00نص\x07"}, {"id": "q", "kind": "mcq", "text": "س", "choices": ["أ"] * 9, "answer": 99},
        {"kind": "tf", "text": "ع", "answer": "yes", "level": "x"}]}]}]}}}
    assert c.put(f"/profile/question-bank/subjects/{s['id']}", json=odd).status_code == 200
    t = c.get(f"/profile/question-bank/subjects/{s['id']}").json()["subject"]["terms"]
    assert set(t) == {"1", "2", "3"}, "unknown terms are left out"
    u = t["1"]["units"][0]
    qs = u["lessons"][0]["questions"]
    assert u["id"] != "../x" and qs[0]["kind"] == "essay" and qs[0]["text"] == "نص"
    assert len({q["id"] for q in qs}) == 3 and len(qs[1]["choices"]) == qb.MAX_CHOICES and qs[1]["answer"] is None
    assert qs[2]["answer"] is None and qs[2]["level"] == ""
    monkeypatch.setattr(qb, "MAX_GRADES", 1)
    assert "الحد" in c.post("/profile/question-bank/grades", json={"name": "آخر"}).json()["detail"]


def test_the_page_and_the_exam_builder_link(make_user):
    c, _ = make_user()
    assert c.get("/question-bank", follow_redirects=False).headers["location"] == "/classes"
    page = c.get("/classes")
    assert page.status_code == 200 and "qb-config" in page.text and "إضافة صف" in page.text
    home = c.get("/").text
    assert 'id="eb-bank-open"' in home and "/static/js/exam_bank.js" in home and 'href="/classes"' in home
