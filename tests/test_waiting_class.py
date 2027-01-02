"""حصة الانتظار: the page, and the questions of a grade's subject it plays with (only those with an answer)."""
import shared_bank
import waiting_class
from conftest import browser


def _bank(questions):
    return {"terms": {"1": {"units": [{"name": "الطاقة", "lessons": [{"name": "مصادر الطاقة", "questions": questions}]}]},
                      "2": {"units": []}, "3": {"units": []}}}


QS = [{"kind": "mcq", "text": "مصدر متجدد؟", "choices": ["الفحم", "الرياح", "", "النفط"], "answer": 1},
      {"kind": "mcq", "text": "بلا جواب", "choices": ["أ", "ب"]},
      {"kind": "mcq", "text": "خيار واحد", "choices": ["أ", ""], "answer": 0},
      {"kind": "tf", "text": "الصوت ينتقل في الفراغ.", "answer": False},
      {"kind": "tf", "text": "عبارة بلا جواب"},
      {"kind": "essay", "text": "اشرح دورة الماء."}]


def test_only_questions_with_an_answer_are_played():
    got = waiting_class.flat(_bank(QS))
    assert [q["text"] for q in got] == ["مصدر متجدد؟", "الصوت ينتقل في الفراغ."]
    assert got[0]["answer"] == 1 and got[0]["choices"][1] == "الرياح" and got[1]["answer"] is False


def test_the_page_and_the_questions_of_a_grade():
    shared_bank._save_public("m2:science", _bank(QS))
    c = browser()
    html = c.get("/").text
    assert 'data-tool="waiting_class"' in html and 'id="wc-setup"' in html and "js/waiting_class.js" in html
    assert 'data-src="mine"' not in html, "«بنكي» is for a signed-in teacher"
    r = c.get("/tools/waiting_class/questions", params={"catalog": "m2:science"})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["label"] and len(body["public"]) == 2 and body["school"] == []
    assert c.get("/tools/waiting_class/questions", params={"catalog": "zz:nothing"}).status_code == 400
    empty = c.get("/tools/waiting_class/questions", params={"catalog": "p1:math"}).json()
    assert empty["public"] == []
