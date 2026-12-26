"""قوالب الشهادات: designs, colours, occasions, the teacher's background and templates."""
import io

import pymupdf
from PIL import Image

import certificates


def _grade(c):
    gid = c.post("/profile/question-bank/grades", json={"name": "رابع أ"}).json()["grade"]["id"]
    ids = [s["id"] for s in c.put(f"/profile/classes/{gid}/students", json={"students": [{"name": "سعد"}, {"name": "خالد"}]}).json()["students"]]
    return gid, ids


def test_every_design_and_colour(make_user):
    c, _ = make_user()
    gid, ids = _grade(c)
    for d in certificates.DESIGNS:
        r = c.post(f"/profile/classes/{gid}/certificates", json={"students": ids, "style": {"design": d, "color": "maroon"}})
        assert r.status_code == 200 and r.content[:4] == b"%PDF", d
        assert len(pymupdf.open(stream=r.content, filetype="pdf")) == 2
    assert c.get("/profile/certificates/thumb/islamic?color=navy").headers["content-type"] == "image/jpeg"
    assert c.get("/profile/certificates/thumb/nope").status_code == 404
    kit = c.get("/profile/certificates/kit").json()
    assert len(kit["designs"]) == 12 and len(kit["occasions"]) >= 10 and kit["templates"] == []


def test_background_and_templates(make_user):
    c, _ = make_user()
    gid, ids = _grade(c)
    # a background is needed for «custom»
    assert c.post(f"/profile/classes/{gid}/certificates", json={"students": ids, "style": {"design": "custom"}}).status_code == 400
    buf = io.BytesIO(); Image.new("RGB", (800, 1100), "#e8dcc0").save(buf, "PNG")  # portrait: turned to landscape
    r = c.post("/profile/certificates/backgrounds", files={"file": ("شهادة المدرسة.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200, r.text
    bid = r.json()["id"]
    assert r.json()["backgrounds"][0]["name"] == "شهادة المدرسة"
    assert c.get(f"/profile/certificates/backgrounds/{bid}").status_code == 200
    style = {"design": "custom", "background": bid, "name_y": 50, "body_y": 65, "title_on": False, "ink": "white"}
    r = c.post(f"/profile/classes/{gid}/certificates", json={"students": ids[:1], "style": style, "title": "x"})
    assert r.status_code == 200
    page = pymupdf.open(stream=r.content, filetype="pdf")[0]
    assert page.rect.width > page.rect.height and page.get_images()
    assert c.post("/profile/certificates/backgrounds", files={"file": ("a.png", b"nope", "image/png")}).status_code == 400
    # templates: saved by name, updated in place, deleted
    t = {"name": "تفوق الفصل الأول", "style": style, "title": "شهادة تفوق", "body": "للطالب {الاسم}", "gender": "m"}
    r = c.put("/profile/certificates/templates", json={"template": t}).json()
    tid = r["template"]["id"]
    assert r["template"]["style"]["background"] == bid
    r = c.put("/profile/certificates/templates", json={"template": {**t, "id": tid, "title": "شهادة تفوّق"}}).json()
    assert len(r["templates"]) == 1 and r["templates"][0]["title"] == "شهادة تفوّق"
    assert c.put("/profile/certificates/templates", json={"template": {"name": ""}}).status_code == 400
    assert c.delete(f"/profile/certificates/templates/{tid}").json()["templates"] == []
    assert c.delete(f"/profile/certificates/backgrounds/{bid}").json()["backgrounds"] == []
    assert c.get(f"/profile/certificates/backgrounds/{bid}").status_code == 404


def test_archived_grade_still_prints_certificates(make_user):
    c, _ = make_user()
    gid, ids = _grade(c)
    r = c.post("/profile/classes/rollover", json={"label": "1447هـ", "grades": [{"id": gid, "carry": False}]})
    assert r.status_code == 200, r.text
    assert c.post(f"/profile/classes/{gid}/certificates", json={"students": ids}).status_code == 200
    assert c.put(f"/profile/classes/{gid}/students", json={"students": []}).status_code == 409
