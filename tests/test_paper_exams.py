"""تحليل الاختبار الورقي: marks per question saved per grade, the analysis, its PDF and Excel, and the grade book on request."""
import io
import unicodedata

import pymupdf as fitz
from openpyxl import load_workbook

import paper_exams


def _class(make_user):
    c, _ = make_user()
    gid = c.post("/profile/question-bank/grades", json={"name": "ثاني متوسط"}).json()["grade"]["id"]
    names = ["سعد", "خالد", "نواف", "فهد", "ماجد"]
    ids = [s["id"] for s in c.put(f"/profile/classes/{gid}/students", json={"students": [{"name": n} for n in names]}).json()["students"]]
    return c, gid, ids


def test_paper_exam_analysis(make_user):
    c, gid, ids = _class(make_user)
    assert c.get(f"/profile/classes/{gid}/paper-exams").json()["exams"] == []
    qs = [{"name": "السؤال الأول", "kind": "mcq", "max": 4}, {"name": "السؤال الثاني", "kind": "essay", "max": 6}, {"max": 0}]
    e = c.put(f"/profile/classes/{gid}/paper-exams", json={"exam": {"title": "اختبار الفترة", "date": "2027-01-10", "pass": 50,
                                                                     "questions": qs}}).json()["exam"]
    assert len(e["questions"]) == 2 and e["questions"][0]["id"] != e["questions"][1]["id"]  # a question without marks is dropped
    q1, q2 = (q["id"] for q in e["questions"])
    e["marks"] = {ids[0]: {q1: 4, q2: 6}, ids[1]: {q1: 3, q2: 1}, ids[2]: {q1: 2, q2: 9},  # 9 is cut to the question's 6
                  ids[3]: {q1: 1}, "nope": {q1: 4}}
    e["absent"] = [ids[4]]
    e = c.put(f"/profile/classes/{gid}/paper-exams", json={"exam": e}).json()["exam"]
    assert e["marks"][ids[2]][q2] == 6 and "nope" not in e["marks"]
    a = c.get(f"/profile/classes/{gid}/paper-exams/{e['id']}/analysis").json()
    assert a["sat"] == 3 and a["max"] == 10 and [m["name"] for m in a["missing"]] == ["فهد"] and a["absent"] == ["ماجد"]
    assert a["high"] == 10 and a["low"] == 4 and a["passed"] == 2
    assert [q["share"] for q in a["questions"]] == [75.0, 72.2] and a["weakest"] == 2
    assert [b["name"] for b in a["below"]] == ["خالد"]
    assert sum(b["count"] for b in a["bands"]) == 3 and a["bands"][-1]["fail"] and a["bands"][-1]["count"] == 1

    pdf = c.post(f"/profile/classes/{gid}/paper-exams/{e['id']}/report", json={"fmt": "pdf"})
    assert pdf.status_code == 200, pdf.text
    text = unicodedata.normalize("NFKC", "".join(p.get_text() for p in fitz.open(stream=pdf.content, filetype="pdf")))
    assert "خالد" in text and "نواف" in text and "فهد" in text  # the one with missing marks is named in a note
    xl = c.post(f"/profile/classes/{gid}/paper-exams/{e['id']}/report", json={"fmt": "xlsx"})
    assert xl.status_code == 200
    ws = load_workbook(io.BytesIO(xl.content))["الطلاب"]
    rows = [[c.value for c in r] for r in ws.iter_rows() if r[1].value in ("سعد", "خالد", "نواف")]
    assert [r[1] for r in rows] == ["سعد", "نواف", "خالد"] and rows[0][2:5] == [4, 6, 10]

    # the grade book only gets the totals when the teacher asks
    assert c.get(f"/profile/classes/{gid}/marks").json()["books"] == []
    r = c.post(f"/profile/classes/{gid}/paper-exams/{e['id']}/to-marks", json={"name": "الفترة"}).json()
    assert r["added"] == 3 and r["column"] == "الفترة"
    book = c.get(f"/profile/classes/{gid}/marks").json()["books"][0]
    col = book["columns"][0]
    assert col["max"] == 10 and book["values"][ids[0]][col["id"]] == 10 and ids[3] not in book["values"]

    assert c.get(f"/profile/classes/{gid}/paper-exams").json()["summaries"][e["id"]]["sat"] == 3
    other, _ = make_user()
    assert other.get(f"/profile/classes/{gid}/paper-exams/{e['id']}/analysis").status_code == 404
    assert c.delete(f"/profile/classes/{gid}/paper-exams/{e['id']}").json()["ok"]
    assert c.get(f"/profile/classes/{gid}/paper-exams/{e['id']}/analysis").status_code == 404


def test_paper_exam_needs_a_question(make_user):
    c, gid, _ = _class(make_user)
    r = c.put(f"/profile/classes/{gid}/paper-exams", json={"exam": {"title": "بدون أسئلة", "questions": []}})
    assert r.status_code == 400


def test_bands_follow_the_pass_mark():
    assert [b[2] for b in paper_exams.bands(50)][-2:] == ["مقبول (50 إلى 64%)", "دون النجاح"]
    assert [b[2] for b in paper_exams.bands(60)][3] == "مقبول (60 إلى 64%)"
    labels = [b[2] for b in paper_exams.bands(70)]
    assert "مقبول" not in " ".join(labels) and labels[-1] == "دون النجاح" and paper_exams.bands(70)[2][0] == 70
