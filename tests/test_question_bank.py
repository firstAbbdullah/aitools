"""بنك الأسئلة: subjects by grade, term and subject; units, lessons and questions; each user's own."""
import question_bank as qb
from conftest import browser

SUBJECT = {"grade": "ثالث متوسط", "term": "الفصل الدراسي الأول", "subject": "العلوم", "units": [
    {"id": "u1", "name": "المادة وتغيراتها", "lessons": [
        {"id": "l1", "name": "حالات المادة", "questions": [
            {"id": "q1", "kind": "tf", "text": "الماء يغلي عند 100 درجة", "answer": True, "level": "easy"},
            {"id": "q2", "kind": "mcq", "text": "من حالات المادة:", "choices": ["الصلبة", "الضوء", "", ""], "answer": 0},
            {"id": "q3", "kind": "essay", "text": "اشرح التبخر.", "lines": 4, "answer": "تحوّل السائل إلى غاز"},
            {"id": "q4", "kind": "tf", "text": "   "}]}]}]}


def test_create_edit_and_read_a_subject(make_user):
    c, _ = make_user()
    r = c.post("/profile/question-bank", json=SUBJECT)
    assert r.status_code == 200, r.text
    s = r.json()["subject"]
    assert s["counts"] == {"units": 1, "lessons": 1, "questions": 3, "kinds": {"mcq": 1, "tf": 1, "essay": 1}}, "the empty one is dropped"
    q = {x["id"]: x for x in s["units"][0]["lessons"][0]["questions"]}
    assert q["q1"]["answer"] is True and q["q1"]["level"] == "easy"
    assert q["q2"]["choices"] == ["الصلبة", "الضوء", "", ""] and q["q2"]["answer"] == 0
    assert q["q3"]["lines"] == 4 and q["q3"]["answer"] == "تحوّل السائل إلى غاز"
    # the same grade, term and subject twice is refused; another term is a new subject
    assert c.post("/profile/question-bank", json=SUBJECT).status_code == 400
    other = c.post("/profile/question-bank", json={**SUBJECT, "term": "الفصل الدراسي الثاني", "units": []}).json()["subject"]
    listed = c.get("/profile/question-bank").json()["subjects"]
    assert len(listed) == 2 and "units" not in listed[0]
    # save the whole subject: a new unit, a renamed subject
    body = {**SUBJECT, "subject": "علوم", "units": SUBJECT["units"] + [{"name": "", "lessons": [{"name": "", "questions": []}]}]}
    saved = c.put(f"/profile/question-bank/{s['id']}", json=body).json()["subject"]
    assert saved["subject"] == "علوم" and saved["units"][1]["name"] == "الوحدة 2" and saved["units"][1]["lessons"][0]["name"] == "الدرس 1"
    assert c.get(f"/profile/question-bank/{s['id']}").json()["subject"]["units"][1]["id"]
    # renaming onto another subject's place is refused
    assert c.put(f"/profile/question-bank/{other['id']}", json={**body, "units": []}).status_code == 400
    assert c.delete(f"/profile/question-bank/{other['id']}").json()["ok"]
    assert len(c.get("/profile/question-bank").json()["subjects"]) == 1


def test_each_teacher_sees_only_their_own(make_user):
    a, _ = make_user()
    b, _ = make_user()
    sid = a.post("/profile/question-bank", json=SUBJECT).json()["subject"]["id"]
    assert b.get(f"/profile/question-bank/{sid}").status_code == 404
    assert b.put(f"/profile/question-bank/{sid}", json=SUBJECT).status_code == 404
    assert b.delete(f"/profile/question-bank/{sid}").status_code == 404
    assert b.get("/profile/question-bank").json()["subjects"] == []
    assert b.post("/profile/question-bank", json=SUBJECT).status_code == 200, "another teacher may have the same subject"
    assert browser().get("/profile/question-bank").status_code == 401
    assert browser().get("/question-bank", follow_redirects=False).status_code in (302, 303)


def test_bad_input_is_cleaned_or_refused(make_user):
    c, _ = make_user()
    assert "الصف" in c.post("/profile/question-bank", json={**SUBJECT, "grade": "  "}).json()["detail"]
    assert "المادة" in c.post("/profile/question-bank", json={**SUBJECT, "subject": None}).json()["detail"]
    many = {**SUBJECT, "units": [{"name": "و", "lessons": [{"name": "د", "questions": [{"kind": "tf", "text": "س"}] * (qb.MAX_QUESTIONS + 1)}]}]}
    assert "الحد" in c.post("/profile/question-bank", json=many).json()["detail"]
    odd = {**SUBJECT, "units": [{"id": "../x", "name": "<b>و</b>" * 50, "lessons": [{"questions": [
        {"id": "q", "kind": "bad", "text": "\x00نص\x07"}, {"id": "q", "kind": "mcq", "text": "س", "choices": ["أ"] * 9, "answer": 99},
        {"kind": "tf", "text": "ع", "answer": "yes", "level": "x"}]}]}]}
    s = c.post("/profile/question-bank", json=odd).json()["subject"]
    u = s["units"][0]
    assert u["id"] != "../x" and len(u["name"]) <= qb.MAX_NAME
    qs = u["lessons"][0]["questions"]
    assert qs[0]["kind"] == "essay" and qs[0]["text"] == "نص"
    assert len({q["id"] for q in qs}) == 3, "ids made unique"
    assert len(qs[1]["choices"]) == qb.MAX_CHOICES and qs[1]["answer"] is None
    assert qs[2]["answer"] is None and qs[2]["level"] == ""


def test_the_page_and_the_exam_builder_link(make_user):
    c, _ = make_user()
    page = c.get("/question-bank")
    assert page.status_code == 200 and "qb-config" in page.text and "ثالث متوسط" in page.text
    home = c.get("/").text
    assert 'id="eb-bank-open"' in home and "/static/js/exam_bank.js" in home and 'href="/question-bank"' in home
