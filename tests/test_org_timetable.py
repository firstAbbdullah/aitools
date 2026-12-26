"""جداول المعلمين: the vice or the training supervisor sets a member's week with rooms and sends it to them."""
import billing
import db
from conftest import PASSWORD, browser


def _org(kind, p):
    for n in ("head", "vice", "t1", "t2"):
        db.create_user(f"{p}{n}", PASSWORD, f"أ. {n}")
    s = billing.create_school("الجهة", "school_s", f"{p}head", kind)
    head = browser(f"{p}head")
    token = head.post("/school/api/invite", json={}).json()["link"].rsplit("/", 1)[1]
    ids = {}
    for n in ("vice", "t1", "t2"):
        c = browser(f"{p}{n}")
        assert c.post("/school/join/" + token, json={}).status_code == 200
        with db.connect() as conn:
            ids[n] = conn.execute("SELECT id FROM users WHERE username=?", (f"{p}{n}",)).fetchone()["id"]
    assert head.post(f"/school/api/members/{ids['vice']}", json={"role": "vice"}).status_code == 200
    return s, head, ids


def test_supervisor_sends_a_week(tmp_path):
    s, head, ids = _org("institute", "ot")
    sup = browser("otvice")
    assert browser("ott1").get("/school/api/timetables").status_code == 403  # a trainer does not set timetables
    st = sup.put("/school/api/timetables/setup", json={"rooms": ["قاعة 1", "قاعة 2", "قاعة 2", "  "], "periods": [
        {"start": "08:00", "end": "09:00"}, {"start": "09:00", "end": "10:00"}]}).json()
    assert st["rooms"] == ["قاعة 1", "قاعة 2"] and len(st["periods"]) == 2
    t1 = browser("ott1")
    t1.post("/profile/question-bank/grades", json={"name": "دورة الإسعافات"})
    r = sup.put(f"/school/api/timetables/{ids['t1']}", json={"cells": {
        "0-0": {"course": "دورة الإسعافات", "subject": "الإنعاش", "room": "قاعة 1"},
        "1-1": {"course": "دورة السلامة", "subject": "", "room": "قاعة 9"}}}).json()
    assert r["made"] == ["دورة السلامة"] and not r["conflicts"]
    assert r["subjects"] == ["الإنعاش (دورة الإسعافات)"]  # the subject is made in the trainer's course, for its bank
    bank = {g["name"]: [x["name"] for x in g["subjects"]] for g in t1.get("/profile/question-bank").json()["grades"]}
    assert bank["دورة الإسعافات"] == ["الإنعاش"] and bank["دورة السلامة"] == []
    again = sup.put(f"/school/api/timetables/{ids['t1']}", json={"cells": {
        "0-0": {"course": "دورة الإسعافات", "subject": "الإنعاش", "room": "قاعة 1"},
        "1-1": {"course": "دورة السلامة", "subject": "", "room": "قاعة 9"}}}).json()
    assert again["subjects"] == []  # sent again: not made twice
    mine = t1.get("/profile/timetable").json()
    tt = mine["timetable"]
    names = {g["id"]: g["name"] for g in mine["grades"]}
    assert tt["periods"] == st["periods"] and tt["sent"]["by"] == "أ. vice"
    assert names[tt["cells"]["0-0"]["grade"]] == "دورة الإسعافات" and tt["cells"]["0-0"]["room"] == "قاعة 1"
    assert "room" not in tt["cells"]["1-1"]  # a room that is not in the list is dropped
    # the trainer can still change it
    tt["cells"]["0-0"]["room"] = "المعمل"
    assert t1.put("/profile/timetable", json={"timetable": tt}).json()["timetable"]["cells"]["0-0"]["room"] == "المعمل"
    # the same room at the same time for another trainer is flagged
    r2 = head.put(f"/school/api/timetables/{ids['t2']}", json={"cells": {"0-0": {"course": "دورة", "room": "قاعة 1"}}}).json()
    assert r2["conflicts"] and r2["conflicts"][0]["with"] == "أ. t1"
    assert browser("ott1").get("/school/timetables").text.count("جداول المعلمين يضعها") == 1


def test_school_vice_too():
    s, head, ids = _org("school", "os")
    page = browser("osvice").get("/school/timetables").text
    assert "القاعات وأوقات الحصص" in page and "/school/timetables" in page
