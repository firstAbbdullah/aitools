"""جدول حصصي: the week saved for the teacher, cells only for their own grades."""


def test_timetable(make_user):
    c, _ = make_user()
    d = c.get("/profile/timetable").json()
    assert len(d["timetable"]["periods"]) == 7 and d["timetable"]["cells"] == {} and d["days"][0] == "الأحد"
    gid = c.post("/profile/question-bank/grades", json={"name": "رابع أ"}).json()["grade"]["id"]
    tt = d["timetable"]
    tt["cells"] = {"0-0": {"grade": gid, "subject": "رياضيات"}, "1-2": {"grade": 99999}, "7-0": {"grade": gid}, "0-30": {"grade": gid}}
    tt["periods"].append({"start": "13:00", "end": "12:00"})
    tt["notify"] = 10
    got = c.put("/profile/timetable", json={"timetable": tt}).json()["timetable"]
    assert got["cells"] == {"0-0": {"grade": gid, "subject": "رياضيات"}} and len(got["periods"]) == 7 and got["notify"] == 10
    assert c.get("/profile/timetable").json()["timetable"]["cells"]["0-0"]["subject"] == "رياضيات"
    # a deleted grade leaves its periods empty
    c.delete(f"/profile/question-bank/grades/{gid}")
    assert c.get("/profile/timetable").json()["timetable"]["cells"] == {}
