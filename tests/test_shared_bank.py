"""«بنك منجزي» and «بنك المدرسة»: the admin publishes a reviewed draft, a teacher copies from it, teachers of a school share."""
import auth
import billing
import db
import shared_bank
from conftest import PASSWORD, browser

import main

CAT = "m2:science"
UNITS = [{"name": "الوحدة الأولى: الخلية", "lessons": [{"name": "مكونات الخلية", "questions": [
    {"kind": "mcq", "text": "ما مركز التحكم في الخلية؟", "choices": ["النواة", "الجدار", "الفجوة", "السيتوبلازم"], "answer": 0, "level": "easy"},
    {"kind": "tf", "text": "للخلية النباتية جدار خلوي.", "answer": True},
    {"kind": "essay", "text": "قارن بين الخلية النباتية والحيوانية.", "answer": "الجدار والبلاستيدات", "lines": 3}]}]}]


def _subject(c, grade, name="العلوم", catalog=CAT):
    g = c.post("/profile/question-bank/grades", json={"name": grade}).json()["grade"]
    return c.post(f"/profile/question-bank/grades/{g['id']}/subjects", json={"name": name, "catalog": catalog}).json()["subject"]


def test_published_bank_reaches_the_teacher_who_copies_from_it():
    draft = shared_bank.add_draft(CAT, "1", "كتاب العلوم ص10-20", UNITS)
    assert shared_bank.publish(draft) == 3 and not shared_bank.drafts()
    db.create_user("sb_teacher", PASSWORD, "أ. سعد")
    c = browser("sb_teacher")
    sub = _subject(c, "ثاني متوسط ب")
    assert sub["catalog"] == CAT and "العلوم" in sub["catalog_label"]
    tree = c.get(f"/profile/question-bank/subjects/{sub['id']}/shared").json()
    unit = tree["public"]["1"][0]
    lesson = unit["lessons"][0]
    assert lesson["n"] == 3 and "school" not in tree  # not in a school: no school bank
    qs = c.get(f"/profile/question-bank/subjects/{sub['id']}/shared/public/1/{unit['id']}/{lesson['id']}").json()["questions"]
    r = c.post(f"/profile/question-bank/subjects/{sub['id']}/take",
               json={"src": "public", "term": "1", "unit": unit["id"], "lesson": lesson["id"], "ids": [qs[0]["id"]]}).json()
    assert r["added"] == 1 and r["subject"]["counts"]["questions"] == 1
    r = c.post(f"/profile/question-bank/subjects/{sub['id']}/take",
               json={"src": "public", "term": "1", "unit": unit["id"], "lesson": lesson["id"]}).json()
    assert r["added"] == 2 and r["subject"]["counts"]["questions"] == 3  # the one already there is not doubled
    mine = r["subject"]["terms"]["1"]["units"][0]
    assert mine["name"] == "الوحدة الأولى: الخلية" and mine["lessons"][0]["name"] == "مكونات الخلية"
    # an unlinked subject is linked from its page
    other = _subject(c, "ثاني متوسط ج", catalog="")
    assert c.get(f"/profile/question-bank/subjects/{other['id']}/shared").json() == {"catalog": ""}
    assert c.put(f"/profile/question-bank/subjects/{other['id']}/catalog", json={"catalog": "zz:nope"}).status_code == 400
    assert c.put(f"/profile/question-bank/subjects/{other['id']}/catalog", json={"catalog": CAT}).json()["catalog"] == CAT
    # another teacher cannot reach this subject
    db.create_user("sb_other", PASSWORD, "أ. خارجي")
    assert browser("sb_other").get(f"/profile/question-bank/subjects/{sub['id']}/shared").status_code == 404


def test_teachers_of_a_school_share_a_lesson_and_only_the_writer_or_the_head_removes():
    db.create_user("sb_head", PASSWORD, "أ. المدير")
    billing.create_school("متوسطة الشروق", "school_s", "sb_head")
    for u, n in (("sb_t1", "أ. نورة"), ("sb_t2", "أ. هيا")):
        db.create_user(u, PASSWORD, n)
        link = browser("sb_head").post("/school/api/invite", json={}).json()["link"]
        browser(u).post("/school/join/" + link.rsplit("/", 1)[1], json={})
    t1, t2 = browser("sb_t1"), browser("sb_t2")
    s1 = _subject(t1, "ثاني متوسط")
    terms = {"terms": {"1": {"units": UNITS}, "2": {"units": []}, "3": {"units": []}}}
    full = t1.put(f"/profile/question-bank/subjects/{s1['id']}", json=terms)
    assert full.status_code == 200
    s1 = t1.get(f"/profile/question-bank/subjects/{s1['id']}").json()["subject"]
    u = s1["terms"]["1"]["units"][0]
    r = t1.post(f"/profile/question-bank/subjects/{s1['id']}/share", json={"term": "1", "unit": u["id"], "lesson": u["lessons"][0]["id"]})
    assert r.json()["added"] == 3
    assert t1.post(f"/profile/question-bank/subjects/{s1['id']}/share",
                   json={"term": "1", "unit": u["id"], "lesson": u["lessons"][0]["id"]}).json()["added"] == 0
    s2 = _subject(t2, "ثاني متوسط أ")
    tree = t2.get(f"/profile/question-bank/subjects/{s2['id']}/shared").json()
    unit = tree["school"]["1"][0]
    qs = t2.get(f"/profile/question-bank/subjects/{s2['id']}/shared/school/1/{unit['id']}/{unit['lessons'][0]['id']}").json()["questions"]
    assert {q["by"] for q in qs} == {"أ. نورة"}
    taken = t2.post(f"/profile/question-bank/subjects/{s2['id']}/take",
                    json={"src": "school", "term": "1", "unit": unit["id"], "lesson": unit["lessons"][0]["id"]}).json()
    assert taken["added"] == 3 and taken["subject"]["terms"]["1"]["units"][0]["lessons"][0]["questions"][0]["by"] == "أ. نورة"
    # t2 cannot remove t1's question; the principal can
    assert t2.delete(f"/profile/question-bank/subjects/{s2['id']}/shared/school/1/{qs[0]['id']}").status_code == 403
    assert t1.delete(f"/profile/question-bank/subjects/{s1['id']}/shared/school/1/{qs[1]['id']}").status_code == 200
    head = browser("sb_head")
    hs = _subject(head, "إدارة")
    assert head.delete(f"/profile/question-bank/subjects/{hs['id']}/shared/school/1/{qs[0]['id']}").status_code == 200
    left = t2.get(f"/profile/question-bank/subjects/{s2['id']}/shared").json()["school"]["1"][0]["lessons"][0]["n"]
    assert left == 1
    # a teacher outside the school sees no school bank and cannot share
    db.create_user("sb_alone", PASSWORD, "أ. وحيد")
    alone = browser("sb_alone")
    sa = _subject(alone, "ثاني")
    assert alone.post(f"/profile/question-bank/subjects/{sa['id']}/take",
                      json={"src": "school", "term": "1", "unit": unit["id"], "lesson": unit["lessons"][0]["id"]}).status_code == 400


def test_the_admin_drafts_reviews_and_publishes(monkeypatch):
    import lesson_ai
    import samples
    from fastapi.testclient import TestClient
    import re
    monkeypatch.setattr(lesson_ai, "bank_from_text", lambda text, per, stage="": UNITS)
    main.app.dependency_overrides[auth.require_admin] = lambda: None
    c = TestClient(main.app)
    c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', c.get("/").text).group(1)
    try:
        bad = c.post("/admin/api/bank/draft", data={"catalog": "nope", "term": "1"},
                     files={"file": ("b.pdf", samples.lesson_pdf(), "application/pdf")})
        assert bad.status_code == 400
        r = c.post("/admin/api/bank/draft", data={"catalog": "s1:physics", "term": "2", "per_lesson": "6"},
                   files={"file": ("فيزياء.pdf", samples.lesson_pdf(), "application/pdf")})
        assert r.status_code == 200, r.text
        big = samples.lesson_pdf() + b"%" + b" " * (18 * 1024 * 1024)  # a textbook past the 16 MB of other requests
        r2 = c.post("/admin/api/bank/draft", data={"catalog": "s1:physics", "term": "2"}, files={"file": ("كتاب.pdf", big, "application/pdf")})
        assert r2.status_code == 200, r2.text
        c.delete(f"/admin/api/bank/draft/{r2.json()['id']}")
        d = c.get("/admin/api/bank").json()["drafts"][0]
        assert d["id"] == r.json()["id"] and d["label"].startswith("الفيزياء")
        data = d["data"]
        data["terms"]["2"]["units"][0]["lessons"][0]["questions"].pop()  # the reviewer drops one
        assert c.put(f"/admin/api/bank/draft/{d['id']}", json=data).status_code == 200
        assert c.post(f"/admin/api/bank/draft/{d['id']}/publish").json()["added"] == 2
        listing = c.get("/admin/api/bank").json()["public"]
        assert any(p["catalog"] == "s1:physics" and p["terms"]["2"] == 2 for p in listing)
        assert c.delete("/admin/api/bank/public/s1:physics/2").status_code == 200
        assert shared_bank.public("s1:physics")["terms"]["2"]["units"] == []
    finally:
        main.app.dependency_overrides.pop(auth.require_admin, None)


def test_ready_question_files_become_drafts_once(tmp_path):
    import json
    with db.connect() as conn:
        conn.execute("DELETE FROM bank_seeds")
    before = len(shared_bank.drafts())
    (tmp_path / "a.json").write_text(json.dumps({"catalog": "m2:science", "term": "1", "units": [
        {"name": "الوحدة", "lessons": [{"name": "الدرس", "questions": [{"kind": "tf", "text": "سؤال", "answer": True}]}]}]}), encoding="utf-8")
    (tmp_path / "bad.json").write_text(json.dumps({"catalog": "x:y", "term": "1", "units": []}), encoding="utf-8")
    assert shared_bank.add_seeds(tmp_path) == 1
    assert shared_bank.add_seeds(tmp_path) == 0  # each file is added once
    assert len(shared_bank.drafts()) == before + 1
    shared_bank.add_draft("m2:science", "1", "أسئلة منجزي الجاهزة — للمراجعة", [])
    shared_bank.add_seeds(tmp_path)  # the draft of a file taken back is removed
    assert len(shared_bank.drafts()) == before + 1
    # the files shipped with the platform are well formed
    for path in shared_bank.SEED_DIR.glob("*.json"):
        seed = json.loads(path.read_text(encoding="utf-8"))
        assert shared_bank.bank_catalog.valid(seed["catalog"]) and seed["term"] in ("1", "2", "3")
        for u in seed["units"]:
            for le in u["lessons"]:
                for q in le["questions"]:
                    assert q["text"] and (q["kind"] != "mcq" or 0 <= q["answer"] < len(q["choices"]))
