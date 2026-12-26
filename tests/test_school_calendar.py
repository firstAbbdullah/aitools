"""التقويم الدراسي: the official year the admin keeps, the teacher's own days, and the places that skip holidays."""
from datetime import date

import pymupdf
from conftest import browser

import school_calendar


def _admin():
    a = browser()
    assert a.post("/admin/login", json={"passcode": "Tests-Admin-Code-1"}).status_code == 200
    return a


def test_summary_week_and_next_holiday():
    s = school_calendar.summary(None, date(2026, 12, 27))
    assert s["now"]["term"] == "الفصل الدراسي الأول" and s["now"]["next_holiday"]["title"] == "إجازة منتصف العام"
    t1 = s["terms"][0]
    # the national-day week still has school days; the autumn break (Thursday to the next Saturday) takes one whole week
    assert "2026-11-22" not in t1["weeks"] and "2026-09-20" in t1["weeks"]
    assert s["now"]["week"] == t1["weeks"].index("2026-12-27") + 1
    assert school_calendar.summary(None, date(2027, 3, 1))["now"]["off"] == "إجازة عيد الفطر"


def test_admin_edits_and_own_days(make_user):
    c, _ = make_user()
    a = _admin()
    assert c.put("/admin/api/school-calendar", json={"calendar": {}}).status_code == 401
    cal = a.get("/admin/api/school-calendar").json()["calendar"]
    cal["events"].append({"title": "إجازة إضافية", "start": "2027-02-18", "end": "2027-02-18", "kind": "holiday"})
    assert a.put("/admin/api/school-calendar", json={"calendar": cal}).json()["ok"]
    assert any(e["title"] == "إجازة إضافية" for e in c.get("/api/school-calendar").json()["events"])
    bad = dict(cal, terms=[{"name": "x", "start": "nope", "end": "2027-01-01"}])
    assert a.put("/admin/api/school-calendar", json={"calendar": bad}).status_code == 400
    # a teacher's own day
    e = c.post("/profile/school-calendar/own", json={"title": "تعليق الدراسة للأمطار", "start": "2027-01-20", "kind": "holiday"}).json()["event"]
    d = c.get("/api/school-calendar").json()
    assert d["own"][0]["title"] == "تعليق الدراسة للأمطار" and ["2027-01-20", "2027-01-20", "تعليق الدراسة للأمطار"] in d["holidays"]
    other, _ = make_user()
    assert other.get("/api/school-calendar").json()["own"] == []
    # attendance: a day marked in a holiday is not in the report, the blank sheet has no holiday columns
    gid = c.post("/profile/question-bank/grades", json={"name": "رابع"}).json()["grade"]["id"]
    sid = c.put(f"/profile/classes/{gid}/students", json={"students": [{"name": "سعد"}]}).json()["students"][0]["id"]
    for day in ("2027-01-19", "2027-01-20"):
        assert c.put(f"/profile/classes/{gid}/attendance/{day}", json={"marks": {sid: "a"}}).status_code == 200
    assert c.get(f"/profile/classes/{gid}/attendance", params={"start": "2027-01-17", "end": "2027-01-21"}).json()["holidays"]
    r = c.post(f"/profile/classes/{gid}/attendance/export/pdf", json={"start": "2027-01-17", "end": "2027-01-21", "calendar": "gregorian"})
    txt = "".join(p.get_text() for p in pymupdf.open(stream=r.content, filetype="pdf"))
    assert "19/1" in txt and "20/1" not in txt, txt
    assert c.delete(f"/profile/school-calendar/own/{e['id']}").json()["ok"]
    assert a.post("/admin/api/school-calendar/reset").json()["ok"]


def test_planner_skips_holiday_weeks():
    import curriculum_planner
    cal = curriculum_planner.weeks("2026-11-15", 3, "gregorian")
    assert [w["start_iso"] for w in cal["weeks"]] == ["2026-11-15", "2026-11-29", "2026-12-06"]
    assert cal["weeks"][0]["off"][4] == "إجازة الخريف" and any("تُخطّيت" in n for n in cal["notes"])
