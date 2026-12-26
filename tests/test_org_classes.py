"""تجهيز الصفوف: the supervisor or the vice prepares sections and sends them into each member's «صفوفي»."""
import billing
import db
from conftest import PASSWORD, browser


def _org(kind="institute", p="oc"):
    for u in ("head", "vice", "t1", "t2"):
        db.create_user(f"{p}_{u}", PASSWORD, "أ. " + u)
    s = billing.create_school("معهد المهارات" if kind == "institute" else "متوسطة النور", "school_s", f"{p}_head", kind)
    with db.connect() as conn:
        ids = {u: conn.execute("SELECT id FROM users WHERE username=?", (f"{p}_{u}",)).fetchone()[0] for u in ("vice", "t1", "t2")}
        for u, role in (("vice", "vice"), ("t1", "teacher"), ("t2", "teacher")):
            billing._member(conn, ids[u], s["id"], role)
    return s, {f"oc_{k}": v for k, v in ids.items()}


def test_prepare_and_send_sections():
    s, ids = _org()
    vice = browser("oc_vice")
    assert vice.get("/school/sections").status_code == 200 and "تجهيز الصفوف" in vice.get("/school/sections").text
    assert browser("oc_t1").get("/school/api/sections").status_code == 403  # members do not prepare
    sec = {"diploma": "دبلوم الحاسب", "level": "المستوى الأول", "name": "شعبة 101", "students": ["سعد", "فهد", "سعد"],
           "subjects": [{"name": "البرمجة", "member": ids["oc_t1"]}, {"name": "الشبكات", "member": ids["oc_t2"]},
                        {"name": "قواعد البيانات", "member": ids["oc_t1"]}]}
    r = vice.post("/school/api/sections", json={"section": sec}).json()["section"]
    assert r["students"] == ["سعد", "فهد"]
    assert vice.post("/school/api/sections", json={"section": sec}).status_code == 400  # the same name and place
    out = vice.post(f"/school/api/sections/{r['id']}/send", json={}).json()
    by = {m["member"]: m for m in out["report"]}
    assert by[ids["oc_t1"]]["made"] and sorted(by[ids["oc_t1"]]["subjects"]) == ["البرمجة", "قواعد البيانات"]
    assert by[ids["oc_t2"]]["subjects"] == ["الشبكات"] and by[ids["oc_t2"]]["students"] == 2
    t1 = browser("oc_t1")
    g = next(x for x in t1.get("/profile/question-bank").json()["grades"] if x["name"] == "شعبة 101")
    assert (g["diploma"], g["level"]) == ("دبلوم الحاسب", "المستوى الأول")
    assert sorted(x["name"] for x in g["subjects"]) == ["البرمجة", "قواعد البيانات"]  # only their own subjects
    assert [x["name"] for x in t1.get(f"/profile/classes/{g['id']}/students").json()["students"]] == ["سعد", "فهد"]
    # the trainer changes it; a second send adds only what is new and removes nothing
    t1.put(f"/profile/classes/{g['id']}/students", json={"students": [{"name": "سعد"}, {"name": "خالد"}]})
    t1.post(f"/profile/question-bank/grades/{g['id']}/subjects", json={"name": "مادة خاصة"})
    sec["students"] = ["سعد", "فهد", "ناصر"]
    vice.put(f"/school/api/sections/{r['id']}", json={"section": sec})
    out = vice.post(f"/school/api/sections/{r['id']}/send", json={}).json()
    assert {m["member"]: m for m in out["report"]}[ids["oc_t1"]]["subjects"] == []
    names = [x["name"] for x in t1.get(f"/profile/classes/{g['id']}/students").json()["students"]]
    assert names == ["سعد", "خالد", "فهد", "ناصر"]
    g = next(x for x in t1.get("/profile/question-bank").json()["grades"] if x["name"] == "شعبة 101")
    assert "مادة خاصة" in [x["name"] for x in g["subjects"]]
    # the timetable offers the prepared sections for that member
    assert "شعبة 101" in vice.get(f"/school/api/timetables/{ids['oc_t2']}/courses").json()["courses"]
    # deleting the prepared copy keeps what was sent
    assert vice.delete(f"/school/api/sections/{r['id']}").status_code == 200
    assert any(x["name"] == "شعبة 101" for x in t1.get("/profile/question-bank").json()["grades"])


def test_school_vice_without_diploma_and_a_subject_needs_a_teacher():
    s, ids = _org("school", "os")
    vice = browser("os_vice")
    r = vice.post("/school/api/sections", json={"section": {"diploma": "تجاهل", "name": "أول متوسط أ", "students": ["سعد"],
                                                               "subjects": [{"name": "العلوم", "member": 0}]}}).json()["section"]
    assert r["diploma"] == ""  # schools have no diplomas
    assert vice.post(f"/school/api/sections/{r['id']}/send", json={}).status_code == 400
    assert browser("os_head").get("/school/api/sections").status_code == 200
