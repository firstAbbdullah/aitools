"""مُعدّ الدروس: the smart preparation (subscribers, a daily limit, the cache, the local engine as fallback)."""
import llm
import pytest
from conftest import PASSWORD, browser
from fastapi.testclient import TestClient

import db
import lesson_ai
import main
import samples
import storage

CALLS = []


def _fake(contents, schema, temperature=0):
    CALLS.append(schema)
    if schema is lesson_ai.Mcq:
        return {"question": "سؤال جديد عن التبخر؟", "options": ["أ", "ب", "ج", "د"], "answer_index": 2,
                "explanation": "تعليل", "page": 1}
    return {
        "lessons": [{"title": "دورة الماء", "summary": "ملخص الدرس", "objectives": ["أن يذكر مراحل دورة الماء"],
                     "key_terms": [{"term": "التبخر", "definition": "تحول الماء إلى بخار"}]}],
        "mcq": [{"question": f"ما المرحلة {i}؟", "options": ["التبخر", "التكاثف", "الهطول", "الجريان"], "answer_index": 0,
                 "explanation": "لأن الماء يتبخر بالحرارة", "page": 1} for i in range(6)],
        "true_false": [{"statement": "يتكاثف البخار في الأعلى.", "answer": True, "explanation": "يبرد", "page": 1}],
        "short_answer": [{"question": "عرّف الهطول.", "answer": "سقوط الماء", "page": 1}],
        "slides": [{"title": "أهداف الدرس", "bullets": ["يذكر المراحل"], "notes": "ابدأ بسؤال"}],
        "quiz": [{"question": "أول مرحلة؟", "options": ["التبخر", "الهطول"], "correct": 1, "time": 20}],
        "strategies": [{"lesson_title": "دورة الماء", "strategy_id": "bogus", "reason": "", "steps": [], "closing_task": ""}],
    }


@pytest.fixture(autouse=True)
def service(monkeypatch):
    CALLS.clear()
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "generate_json", _fake)
    storage.update_settings(lesson_ai=True)


def _run(c, ai=True):
    files = {"files": ("lesson.pdf", samples.lesson_pdf(), "application/pdf")}
    return c.post("/tools/lesson_builder/process", files=files, data={"ai": "1"} if ai else {})


def test_subscriber_gets_the_smart_pack_with_pages_and_another_question():
    db.create_user("ai_teacher", PASSWORD, "أ. سارة")
    c = browser("ai_teacher")
    st = c.get("/tools/lesson_builder/smart").json()
    assert st["allowed"] and st["left"] == lesson_ai.DAILY
    r = _run(c)
    assert r.status_code == 200, r.text
    pack = r.json()
    assert pack["meta"]["ai"] and pack["meta"]["ai_ref"]
    assert len(pack["mcq"]) == 6 and pack["mcq"][0]["page"] == 1
    q = pack["mcq"][0]
    assert q["options"][q["answer_index"]] == "التبخر"  # the right answer followed the shuffle
    assert "أن يذكر مراحل دورة الماء" in pack["lessons"][0]["summary"]
    assert pack["strategies"] == []  # a strategy the list lacks is dropped
    assert c.get("/tools/lesson_builder/smart").json()["left"] == lesson_ai.DAILY - 1
    # the same lesson again comes from the cache and costs nothing
    n = len(CALLS)
    assert _run(c).json()["meta"]["ai"] and len(CALLS) == n
    assert c.get("/tools/lesson_builder/smart").json()["left"] == lesson_ai.DAILY - 1
    again = c.post("/tools/lesson_builder/smart/again", json={"ref": pack["meta"]["ai_ref"], "kind": "mcq",
                                                               "avoid": [x["question"] for x in pack["mcq"]]})
    assert again.status_code == 200 and again.json()["item"][0]["question"] == "سؤال جديد عن التبخر؟"
    assert c.post("/tools/lesson_builder/smart/again", json={"ref": "nope", "kind": "mcq"}).status_code == 400


def test_guest_limit_failure_and_switch_fall_back_to_the_local_engine(monkeypatch):
    guest = TestClient(main.app)
    import re
    guest.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', guest.get("/").text).group(1)
    assert guest.get("/tools/lesson_builder/smart").json()["reason"] == "guest"
    r = _run(guest)
    assert r.status_code == 200 and not r.json()["meta"]["ai"] and not CALLS

    db.create_user("ai_limit", PASSWORD, "أ. منى")
    c = browser("ai_limit")
    with db.connect() as conn:
        uid = conn.execute("SELECT id FROM users WHERE username=?", ("ai_limit",)).fetchone()[0]
        conn.execute("DELETE FROM lesson_ai_cache")  # a lesson prepared before costs nothing, limit or not
    for _ in range(lesson_ai.DAILY):
        lesson_ai._count(uid, "lessons")
    r = _run(c).json()
    assert not r["meta"]["ai"] and lesson_ai.LIMIT_MSG in r["warnings"]

    db.create_user("ai_fail", PASSWORD, "أ. هدى")
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    r = _run(browser("ai_fail")).json()
    assert not r["meta"]["ai"] and lesson_ai.FAIL_MSG in r["warnings"] and r["mcq"]

    storage.update_settings(lesson_ai=False)
    assert browser("ai_fail").get("/tools/lesson_builder/smart").json() == {"on": False}
    assert "بالذكاء الاصطناعي</span>" not in browser("ai_fail").get("/").text
    storage.update_settings(lesson_ai=True)
    assert "بالذكاء الاصطناعي</span>" in browser("ai_fail").get("/").text


def test_a_pasted_key_is_cleaned_before_it_is_checked():
    import auth
    c = TestClient(main.app)
    import re
    c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', c.get("/").text).group(1)
    main.app.dependency_overrides[auth.require_admin] = lambda: None
    try:
        key = "AIzaSyA1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q"
        assert c.post("/admin/api/key", json={"key": f"\u200f \"{key}\"\n"}).status_code == 200
        assert storage.load_settings()["gemini_api_key"] == key
        assert c.post("/admin/api/key", json={"key": "مفتاح غلط"}).status_code == 400
    finally:
        main.app.dependency_overrides.pop(auth.require_admin, None)
        storage.update_settings(gemini_api_key="")


def test_the_service_client_is_kept_while_a_request_runs(monkeypatch):
    import importlib
    importlib.reload(llm)  # the real functions, not the fixture's stand-ins
    monkeypatch.setattr(storage, "gemini_key", lambda: ("AIzaTestKey1234567890abcdefghij", "admin"))
    a, b = llm._client(), llm._client()
    assert a is b  # one client kept, never one made and dropped per call
    monkeypatch.setattr(storage, "gemini_key", lambda: ("AIzaOtherKey1234567890abcdefgh", "admin"))
    assert llm._client() is not a


def test_the_admin_names_the_model():
    import auth
    main.app.dependency_overrides[auth.require_admin] = lambda: None
    c = TestClient(main.app)
    import re
    c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', c.get("/").text).group(1)
    try:
        assert llm.model() == llm.MODEL
        assert c.post("/admin/api/model", json={"model": " models/gemini-9-pro "}).json()["model"] == "gemini-9-pro"
        assert llm.model() == "gemini-9-pro"
        assert c.post("/admin/api/model", json={"model": "bad name!"}).status_code == 400
        assert c.post("/admin/api/model", json={"model": ""}).json()["model"] == llm.MODEL
    finally:
        main.app.dependency_overrides.pop(auth.require_admin, None)
        storage.update_settings(gemini_model="")


ACT = {
    "title": "دورة الماء",
    "concepts": [{"term": t, "definition": f"تعريف {t}"} for t in ("التبخر", "التكاثف", "الهطول", "الجريان")],
    "cards": [{"kind": k, "front": f"بطاقة {k}", "back": "الإجابة"} for k in ("تطبيق", "مفهوم", "أكمل", "سؤال", "غريب")],
    "warm": [{"question": f"إحماء {i}؟", "answer": "نعم"} for i in range(4)],
    "choice": [{"question": f"اختر {i}", "options": ["التبخر", "ب", "ج", "د"], "answer_index": 0} for i in range(4)],
    "big": [{"question": f"فسّر {i}", "answer": "لأن"} for i in range(4)],
    "true_false": [{"statement": "الماء يتبخر بالحرارة.", "answer": True, "explanation": "صح"}],
}


def test_class_activities_smart_cards_challenge_and_true_false(monkeypatch):
    def fake(contents, schema, temperature=0):
        CALLS.append(schema)
        if schema is lesson_ai.Activities:
            return json.loads(json.dumps(ACT))
        if schema is lesson_ai.Card:
            return {"kind": "تطبيق", "front": "بطاقة جديدة", "back": "مثال"}
        return {"question": "إحماء جديد؟", "answer": "نعم"}
    import json
    monkeypatch.setattr(llm, "generate_json", fake)
    db.create_user("act_teacher", PASSWORD, "أ. ليلى")
    c = browser("act_teacher")
    text = "دورة الماء في الطبيعة. " * 20
    r = c.post("/tools/class_activities/action/generate", json={"text": text, "ai": "1", "groups": 4, "duration": 40})
    assert r.status_code == 200, r.text
    pack = r.json()
    assert pack["meta"]["ai"] and pack["meta"]["ai_ref"]
    assert [c_["kind"] for c_ in pack["cards"]][:2] == ["مفهوم", "سؤال"]  # sorted by kind, an unknown kind becomes a question
    assert [len(r_["items"]) for r_ in pack["rounds"]] == [4, 4, 4]
    assert {it["team"] for it in pack["rounds"][0]["items"]} == {0, 1, 2, 3}
    choice = pack["rounds"][1]["items"][0]
    assert choice["answer"].endswith("التبخر")  # the right answer followed the shuffle
    assert pack["true_false"][0]["answer"] is True and len(pack["matching"]) == 4
    assert len(pack["activities"]) == 3 and pack["rules"]
    # the daily count is the lesson builder's
    assert c.get("/tools/lesson_builder/smart").json()["left"] == lesson_ai.DAILY - 1
    again = c.post("/tools/class_activities/smart/again", json={"ref": pack["meta"]["ai_ref"], "kind": "card", "avoid": ["بطاقة مفهوم"]})
    assert again.json()["item"] == {"kind": "تطبيق", "front": "بطاقة جديدة", "back": "مثال"}
    again = c.post("/tools/class_activities/smart/again", json={"ref": pack["meta"]["ai_ref"], "kind": "warm", "team": 2})
    assert again.json()["item"]["team"] == 2 and again.json()["item"]["question"] == "إحماء جديد؟"
    assert c.post("/tools/class_activities/smart/again", json={"ref": pack["meta"]["ai_ref"], "kind": "mcq"}).status_code == 400
    # without the choice, or when the service fails, the local engine prepares it
    plain = c.post("/tools/class_activities/action/generate", json={"text": text, "groups": 4}).json()
    assert not plain["meta"]["ai"]
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    with db.connect() as conn:
        conn.execute("DELETE FROM lesson_ai_cache")
    failed = c.post("/tools/class_activities/action/generate", json={"text": text, "ai": "1", "groups": 4}).json()
    assert not failed["meta"]["ai"] and lesson_ai.FAIL_MSG in failed["warnings"]
