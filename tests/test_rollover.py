"""ترحيل الصفوف: last year's grades to the archive (to read, not to change), the kept ones afresh with their students."""


def test_rollover(make_user):
    c, _ = make_user()
    g1 = c.post("/profile/question-bank/grades", json={"name": "رابع أ"}).json()["grade"]["id"]
    g2 = c.post("/profile/question-bank/grades", json={"name": "سادس"}).json()["grade"]["id"]
    ids = [s["id"] for s in c.put(f"/profile/classes/{g1}/students", json={"students": [{"name": "سعد"}, {"name": "خالد"}]}).json()["students"]]
    c.put(f"/profile/classes/{g1}/attendance/2026-12-20", json={"marks": {ids[0]: "a"}})
    c.put(f"/profile/classes/{g1}/notes/presets", json={"presets": [{"label": "أحسنت", "kind": "good"}]})
    c.put(f"/profile/classes/{g1}/remedial", json={"plan": {"title": "خطة القراءة", "skills": ["القراءة"], "students": [{"id": ids[0]}]}})
    tt = c.get("/profile/timetable").json()["timetable"]
    tt["cells"] = {"0-0": {"grade": g1, "subject": "لغتي"}, "1-0": {"grade": g2}}
    c.put("/profile/timetable", json={"timetable": tt})
    assert c.post("/profile/classes/rollover", json={"label": "", "grades": [{"id": g1}]}).status_code == 400
    r = c.post("/profile/classes/rollover", json={"label": "1448هـ", "grades": [{"id": g1, "carry": True, "name": "خامس أ"}, {"id": g2, "carry": False}]}).json()
    assert r == {"ok": True, "archived": 2, "carried": 1}
    tree = c.get("/profile/question-bank").json()["grades"]
    active = [g for g in tree if not g["archived"]]
    assert [g["name"] for g in active] == ["خامس أ"] and {g["name"] for g in tree if g["archived"]} == {"رابع أ — 1448هـ", "سادس — 1448هـ"}
    new = active[0]["id"]
    assert [s["name"] for s in c.get(f"/profile/classes/{new}/students").json()["students"]] == ["سعد", "خالد"]
    assert c.get(f"/profile/classes/{new}/notes").json()["presets"][0]["label"] == "أحسنت"
    plan = c.get(f"/profile/classes/{new}/remedial").json()["plans"][0]
    assert plan["title"] == "خطة القراءة" and plan["students"] == []
    assert c.get(f"/profile/classes/{new}/attendance", params={"start": "2026-12-20", "end": "2026-12-20"}).json()["days"] == {}
    assert c.get("/profile/timetable").json()["timetable"]["cells"] == {"0-0": {"grade": new, "subject": "لغتي"}}
    # the archive: read and print, not change
    assert c.get(f"/profile/classes/{g1}/attendance", params={"start": "2026-12-20", "end": "2026-12-20"}).json()["days"]
    assert c.put(f"/profile/classes/{g1}/attendance/2026-12-21", json={"marks": {}}).status_code == 409
    assert c.post(f"/profile/classes/{g1}/attendance/export/pdf", json={"start": "2026-12-20", "end": "2026-12-20"}).status_code == 200
    # back from the archive
    assert c.post(f"/profile/classes/{g2}/restore").json()["name"] == "سادس"
    assert c.put(f"/profile/classes/{g2}/students", json={"students": [{"name": "نواف"}]}).status_code == 200
