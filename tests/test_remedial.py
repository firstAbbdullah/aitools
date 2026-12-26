"""الخطة العلاجية: plans saved per grade, and the group and per-student PDFs."""
import pymupdf as fitz


def test_remedial_plan(make_user):
    c, _ = make_user()
    gid = c.post("/profile/question-bank/grades", json={"name": "رابع ابتدائي"}).json()["grade"]["id"]
    ids = [s["id"] for s in c.put(f"/profile/classes/{gid}/students", json={"students": [{"name": "سعد"}, {"name": "خالد"}, {"name": "نواف"}]}).json()["students"]]
    d = c.get(f"/profile/classes/{gid}/remedial").json()
    assert d["plans"] == [] and len(d["methods"]) >= 8
    plan = {"title": "خطة علاجية في الرياضيات", "subject": "رياضيات", "skills": ["جمع الأعداد", "جمع الأعداد", "الطرح بالاستلاف"],
            "methods": [d["methods"][0], "مراجعة يومية"], "start": "2026-12-01", "end": "2026-12-30", "goal": "إتقان المهارتين",
            "students": [{"id": ids[0], "before": "4/10"}, {"id": ids[2], "before": "3/10", "note": "يحتاج متابعة"}, {"id": "nope"}]}
    p = c.put(f"/profile/classes/{gid}/remedial", json={"plan": plan}).json()["plan"]
    assert p["skills"] == ["جمع الأعداد", "الطرح بالاستلاف"] and [s["id"] for s in p["students"]] == [ids[0], ids[2]]
    p["goal"] = "إتقان"
    assert c.put(f"/profile/classes/{gid}/remedial", json={"plan": p}).json()["plan"]["id"] == p["id"]
    assert len(c.get(f"/profile/classes/{gid}/remedial").json()["plans"]) == 1
    for mode, pages in (("group", 1), ("students", 2), ("both", 3)):
        r = c.post(f"/profile/classes/{gid}/remedial/{p['id']}/file", json={"mode": mode})
        assert r.status_code == 200, r.text
        assert len(fitz.open(stream=r.content, filetype="pdf")) == pages
    empty = c.put(f"/profile/classes/{gid}/remedial", json={"plan": {"title": "فارغة"}}).json()["plan"]
    assert c.post(f"/profile/classes/{gid}/remedial/{empty['id']}/file", json={"mode": "group"}).status_code == 400
    assert c.delete(f"/profile/classes/{gid}/remedial/{empty['id']}").json()["ok"]
    other, _ = make_user()
    assert other.get(f"/profile/classes/{gid}/remedial").status_code == 404
