"""التقرير الشهري: a month of a grade in one PDF."""
from datetime import date

import pymupdf

import monthly


def test_months_list():
    m = monthly.months(date(2026, 12, 26))
    assert m[0]["label"] == "رجب 1448هـ" and m[0]["start"] == "2026-12-10" and m[0]["end"] == "2027-01-08"
    g = [x for x in m if x["calendar"] == "gregorian"]
    assert g[0] == {"label": "ديسمبر 2026م", "start": "2026-12-01", "end": "2026-12-31", "calendar": "gregorian"}
    assert g[1]["label"] == "نوفمبر 2026م" and len(m) == 24


def test_monthly_report(make_user):
    c, _ = make_user()
    gid = c.post("/profile/question-bank/grades", json={"name": "رابع أ"}).json()["grade"]["id"]
    ids = [s["id"] for s in c.put(f"/profile/classes/{gid}/students", json={"students": [{"name": "سعد"}, {"name": "خالد"}, {"name": "نواف"}]}).json()["students"]]
    for day, st in (("2026-12-20", "a"), ("2026-12-21", "a"), ("2026-12-22", "l"), ("2026-09-23", "a")):  # the last one is a holiday
        c.put(f"/profile/classes/{gid}/attendance/{day}", json={"marks": {ids[0]: st, ids[1]: "p", ids[2]: "p"}})
    for _ in range(2):
        c.post(f"/profile/classes/{gid}/notes", json={"students": [ids[2]], "kind": "bad", "label": "إزعاج في الحصة", "day": "2026-12-21"})
    c.post(f"/profile/classes/{gid}/notes", json={"students": [ids[1]], "kind": "good", "label": "مشاركة متميزة", "day": "2026-12-21"})
    c.put(f"/profile/classes/{gid}/remedial", json={"plan": {"title": "خطة القراءة", "skills": ["القراءة"], "start": "2026-12-01", "end": "2026-12-31", "students": [{"id": ids[0]}]}})
    r = c.post(f"/profile/classes/{gid}/monthly/file", json={"start": "2026-12-01", "end": "2026-12-31", "label": "ديسمبر 2026م", "calendar": "gregorian"})
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    txt = "".join(p.get_text() for p in pymupdf.open(stream=r.content, filetype="pdf"))
    assert "3" in txt
    data = monthly.gather(1, gid, [{"id": i, "name": n} for i, n in zip(ids, ["سعد", "خالد", "نواف"])],
                          {"2026-12-20": {ids[0]: "a"}, "2026-09-23": {ids[0]: "a"}}, "2026-09-01", "2026-12-31",
                          {"2026-09-23": "إجازة اليوم الوطني"}, None, [])
    assert data["attendance"]["days"] == 1
    # nothing recorded: the report still says so
    other = c.post("/profile/question-bank/grades", json={"name": "خامس"}).json()["grade"]["id"]
    c.put(f"/profile/classes/{other}/students", json={"students": [{"name": "فيصل"}]})
    assert c.post(f"/profile/classes/{other}/monthly/file", json={"start": "2026-12-01", "end": "2026-12-31"}).status_code == 200
    assert c.get(f"/profile/classes/{gid}/monthly").json()["months"]
