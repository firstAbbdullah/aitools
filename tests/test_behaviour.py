"""سجل الملاحظات السلوكية: quick or typed notes, honour-board points, and the student's PDF report."""
from datetime import date, timedelta


def _setup(c):
    gid = c.post("/profile/question-bank/grades", json={"name": "ثاني متوسط"}).json()["grade"]["id"]
    roster = c.put(f"/profile/classes/{gid}/students", json={"students": [{"name": "سعد"}, {"name": "خالد"}, {"name": "نواف"}]}).json()["students"]
    return gid, [s["id"] for s in roster]


def test_notes_and_honour_points(make_user):
    c, _ = make_user()
    gid, ids = _setup(c)
    d = c.get(f"/profile/classes/{gid}/notes").json()
    assert d["notes"] == [] and len(d["presets"]) == 8
    assert c.post(f"/profile/classes/{gid}/notes", json={"students": [], "kind": "good", "label": "مشاركة"}).status_code == 400
    assert c.post(f"/profile/classes/{gid}/notes", json={"students": ids[:1], "kind": "good"}).status_code == 400
    # one note to two students at once, and a typed one
    assert c.post(f"/profile/classes/{gid}/notes", json={"students": ids[:2], "kind": "good", "label": "مشاركة متميزة"}).json()["added"] == 2
    c.post(f"/profile/classes/{gid}/notes", json={"students": ids[:1], "kind": "bad", "text": "تحدث أثناء الشرح"})
    c.post(f"/profile/classes/{gid}/notes", json={"students": ids[1:2], "kind": "good", "label": "واجب مكتمل"})
    d = c.get(f"/profile/classes/{gid}/notes").json()
    assert d["counts"][ids[0]] == {"good": 1, "bad": 1} and d["counts"][ids[1]] == {"good": 2, "bad": 0}
    assert len(c.get(f"/profile/classes/{gid}/notes", params={"student": ids[1]}).json()["notes"]) == 2
    rows = {r["id"]: r for r in c.get(f"/profile/classes/{gid}/honor").json()["rows"]}
    assert rows[ids[0]]["notes"] == 0 and rows[ids[1]]["notes"] == 2 and rows[ids[1]]["total"] == 2 and rows[ids[1]]["rank"] == 1
    # deleting gives the point back; a new term starts from zero
    bad = next(n for n in d["notes"] if n["kind"] == "bad")
    assert c.delete(f"/profile/classes/{gid}/notes/{bad['id']}").json()["ok"]
    rows = {r["id"]: r for r in c.get(f"/profile/classes/{gid}/honor").json()["rows"]}
    assert rows[ids[0]]["notes"] == 1
    # the presets are the teacher's own
    p = c.put(f"/profile/classes/{gid}/notes/presets", json={"presets": [{"label": "أحسنت", "kind": "good"}, {"label": "", "kind": "bad"}]}).json()["presets"]
    assert [x["label"] for x in p] == ["أحسنت"]
    assert c.get(f"/profile/classes/{gid}/notes").json()["presets"][0]["label"] == "أحسنت"
    # the report
    today = date.today()
    r = c.post(f"/profile/classes/{gid}/notes/report", json={"student": ids[1], "start": (today - timedelta(days=30)).isoformat(), "end": today.isoformat()})
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    assert c.post(f"/profile/classes/{gid}/notes/report", json={"student": "nope", "start": today.isoformat(), "end": today.isoformat()}).status_code == 400
    # another teacher cannot reach them
    other, _ = make_user()
    assert other.get(f"/profile/classes/{gid}/notes").status_code == 404
