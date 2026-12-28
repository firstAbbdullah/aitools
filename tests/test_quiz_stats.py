"""تحليل الاختبارات القصيرة: the class's figures, each student's, the impact between two quizzes, and the reports."""
import io

import pymupdf
from openpyxl import load_workbook

from conftest import browser

QS = [
    {"id": "q1", "kind": "mcq", "text": "عاصمة المملكة؟", "choices": ["جدة", "الرياض", "مكة"], "answer": 1, "lesson": "المدن"},
    {"id": "q2", "kind": "tf", "text": "الشمس نجم.", "answer": True, "lesson": "الفضاء"},
    {"id": "q3", "kind": "mcq", "text": "أكبر كوكب؟", "choices": ["المشتري", "الأرض"], "answer": 0, "lesson": "الفضاء"},
]


def _quiz(c, gid, title, answers):
    q = c.post(f"/profile/classes/{gid}/quizzes", json={"title": title, "questions": QS, "show": "score"}).json()
    token = q["link"].rsplit("/", 1)[1]
    for name, a in answers.items():
        assert browser().post(f"/q/{token}", json={"name": name, "answers": a}).status_code == 200
    return q


def test_analysis_reports_and_impact(make_user):
    c, _ = make_user()
    gid = c.post("/profile/question-bank/grades", json={"name": "خامس"}).json()["grade"]["id"]
    c.put(f"/profile/classes/{gid}/students", json={"students": [{"name": "سعد"}, {"name": "خالد"}, {"name": "فهد"}]})
    pre = _quiz(c, gid, "قبلي", {"سعد": {"q1": 0, "q2": True}, "خالد": {"q1": 0, "q2": False}, "فهد": {"q1": 2}})
    post = _quiz(c, gid, "بعدي", {"سعد": {"q1": 1, "q2": True, "q3": 0}, "خالد": {"q1": 1, "q2": True}, "فهد": {"q1": 2}})
    a = c.get(f"/profile/classes/{gid}/quizzes/{pre['id']}/analysis").json()
    assert a["sent"] == 3 and a["max"] == 3 and a["high"] == 1 and a["low"] == 0
    q1 = a["questions"][0]
    assert q1["share"] == 0 and q1["level"] == "صعب" and q1["trap"] == {"text": "جدة", "count": 2}
    assert {x["lesson"] for x in a["lessons"]} == {"المدن", "الفضاء"} and sum(b["count"] for b in a["bands"]) == 3
    sub = next(s for s in a["students"] if s["name"] == "سعد")
    one = c.get(f"/profile/classes/{gid}/quizzes/{pre['id']}/analysis/{sub['id']}").json()
    assert one["total"] == 1 and one["wrong"] == [1, 3] and "المدن" in one["weak"]
    for body, kind in (({}, "pdf"), ({"fmt": "xlsx"}, "xlsx"), ({"kind": "students"}, "pdf")):
        r = c.post(f"/profile/classes/{gid}/quizzes/{pre['id']}/report", json=body)
        assert r.status_code == 200, r.text
        if kind == "pdf":
            with pymupdf.open(stream=r.content, filetype="pdf") as doc:
                assert doc.page_count >= (3 if body.get("kind") else 1)
        else:
            wb = load_workbook(io.BytesIO(r.content))
            assert wb.sheetnames == ["الطلاب", "الأسئلة", "الملخص"]
    assert c.post(f"/profile/classes/{gid}/quizzes/{pre['id']}/report", json={"kind": "students", "subs": []}).status_code == 400
    d = c.get(f"/profile/classes/{gid}/impact", params={"pre": pre["id"], "post": post["id"]}).json()
    assert d["both"] == 3 and d["improved"] == 2 and d["same"] == 1 and d["change"] > 0 and d["verdict"]
    top = d["rows"][0]
    assert top["name"] == "سعد" and top["pre"] == 33.3 and top["post"] == 100.0 and top["gain"] == 1.0
    for fmt in ("pdf", "xlsx"):
        assert c.post(f"/profile/classes/{gid}/impact/report", json={"pre": pre["id"], "post": post["id"], "fmt": fmt}).status_code == 200
    assert c.get(f"/profile/classes/{gid}/impact", params={"pre": pre["id"], "post": pre["id"]}).status_code == 400
