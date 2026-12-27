"""مراجعة المدير (the teacher sends the portfolio, the principal or the vice reviews it) and تقرير ولي الأمر."""
import io
import re
import zipfile

import billing
import db
from conftest import PASSWORD, browser
from fastapi.testclient import TestClient

import main


def _visitor() -> TestClient:
    c = TestClient(main.app)
    c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', c.get("/").text).group(1)
    return c


def _school(head: str) -> None:
    db.create_user(head, PASSWORD, "أ. المدير")
    billing.create_school("متوسطة الرواد", "school_s", head)


def _join(head: str, user: str) -> None:
    link = browser(head).post("/school/api/invite", json={}).json()["link"]
    assert browser(user).post("/school/join/" + link.rsplit("/", 1)[1], json={}).status_code == 200


def _png() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (300, 200), (20, 90, 60)).save(buf, "PNG")
    return buf.getvalue()


def test_the_principal_reviews_only_what_was_sent():
    _school("rv_head")
    db.create_user("rv_teacher", PASSWORD, "أ. ناصر")
    db.create_user("rv_other", PASSWORD, "أ. خارجي")
    _join("rv_head", "rv_teacher")
    t, head = browser("rv_teacher"), browser("rv_head")
    assert t.post("/portfolio/api/review", json={}).status_code == 400          # empty: nothing to send
    t.post("/portfolio/api/evidence", data={"key": "s3", "title": "اجتماع أولياء الأمور"}, files={"file": ("a.png", _png(), "image/png")})
    assert "اجتماع" not in head.get("/school/portfolios").text                  # not sent yet: not listed
    assert t.post("/portfolio/api/review", json={}).json()["review"]["status"] == "sent"
    tid = db.get_user_by_name("rv_teacher")["id"] if hasattr(db, "get_user_by_name") else None
    page = head.get("/school/portfolios").text
    assert "أ. ناصر" in page and "بانتظار المراجعة" in page
    tid = tid or int(re.search(r'/school/portfolios/(\d+)"', page).group(1))
    one = head.get(f"/school/portfolios/{tid}").text
    assert "اجتماع أولياء الأمور" in one
    fid = re.search(rf'/school/portfolios/{tid}/f/([0-9a-f]+)', one).group(1)
    assert head.get(f"/school/portfolios/{tid}/f/{fid}").status_code == 200
    # someone outside the school sees nothing
    out = browser("rv_other")
    assert out.get("/school/portfolios").status_code == 403
    assert out.get(f"/school/portfolios/{tid}/f/{fid}").status_code == 404
    assert out.put(f"/school/api/portfolios/{tid}", json={"status": "approved"}).status_code == 403
    # «يحتاج استكمال» needs a note; the teacher sees the decision and the notes
    assert head.put(f"/school/api/portfolios/{tid}", json={"status": "needs", "notes": {}}).status_code == 400
    r = head.put(f"/school/api/portfolios/{tid}", json={"status": "needs", "notes": {"s5": "أضف خطة علاجية", "zz": "x"}})
    assert r.status_code == 200 and r.json()["review"]["notes"] == {"s5": "أضف خطة علاجية"}
    mine = t.get("/portfolio/api/review").json()["review"]
    assert mine["status"] == "needs" and mine["reviewer"] == "أ. المدير"
    assert t.post("/portfolio/api/review", json={}).json()["review"]["status"] == "sent"   # sent again, notes kept
    assert head.put(f"/school/api/portfolios/{tid}", json={"status": "approved", "notes": {}}).json()["review"]["status"] == "approved"
    # withdrawn: gone from the school's list
    t.delete("/portfolio/api/review")
    assert head.get(f"/school/portfolios/{tid}", follow_redirects=False).status_code == 303


def test_a_teacher_outside_a_school_cannot_send(make_user):
    c, _u = make_user()
    c.post("/portfolio/api/evidence", data={"key": "s1"}, files={"file": ("a.png", _png(), "image/png")})
    r = c.post("/portfolio/api/review", json={})
    assert r.status_code == 400 and "مدرسة" in r.json()["detail"]


def test_parent_report_link_pdf_and_zip(make_user):
    c, _u = make_user()
    gid = c.post("/profile/question-bank/grades", json={"name": "ثاني متوسط"}).json()["grade"]["id"]
    st = c.put(f"/profile/classes/{gid}/students", json={"students": [{"name": "فهد سالم"}, {"name": "ريان خالد"}]}).json()["students"]
    a, b = st[0]["id"], st[1]["id"]
    c.put(f"/profile/classes/{gid}/attendance/2026-09-06", json={"marks": {a: "a", b: "p"}})
    c.put(f"/profile/classes/{gid}/attendance/2026-09-07", json={"marks": {a: "p", b: "p"}})
    c.put(f"/profile/classes/{gid}/marks", json={"books": [{"name": "الرياضيات", "columns": [{"id": "c1", "name": "اختبار 1", "max": 20}],
                                                              "values": {a: {"c1": 17}, b: {"c1": 19}}}]})
    link = c.put(f"/profile/classes/{gid}/reports/{a}", json={"note": "متميز في المشاركة"}).json()["link"]
    token = link["url"].rsplit("/", 1)[1]
    v = _visitor()
    page = v.get(f"/r/{token}")
    assert page.status_code == 200
    text = page.text
    assert "فهد سالم" in text and "ريان خالد" not in text and "17" in text and "متميز في المشاركة" in text and "50%" in text
    assert page.headers["x-robots-tag"].startswith("noindex")
    assert v.get(f"/r/{token}/pdf").content[:4] == b"%PDF"
    assert c.get(f"/profile/classes/{gid}/reports").json()["links"][a]["views"] == 1
    assert c.get(f"/profile/classes/{gid}/reports/{a}/pdf").content[:4] == b"%PDF"
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/profile/classes/{gid}/reports.zip").content))
    assert len(z.namelist()) == 2
    assert set(c.post(f"/profile/classes/{gid}/reports").json()["links"]) == {a, b}
    # another teacher cannot reach the grade's reports; an unknown student has none
    other, _ = make_user()
    assert other.get(f"/profile/classes/{gid}/reports").status_code == 404
    assert c.put(f"/profile/classes/{gid}/reports/nobody", json={}).status_code == 404
    # stopped: the link no longer opens
    c.delete(f"/profile/classes/{gid}/reports/{a}")
    assert v.get(f"/r/{token}").status_code == 404
    # the student removed from the roster: the link stops showing them
    l2 = c.put(f"/profile/classes/{gid}/reports/{b}", json={}).json()["link"]["url"].rsplit("/", 1)[1]
    c.put(f"/profile/classes/{gid}/students", json={"students": [st[0]]})
    assert v.get(f"/r/{l2}").status_code == 404
    assert "Disallow: /r/" in v.get("/robots.txt").text


def test_audit_fixes_review_box_tab_and_home():
    _school("fx_head")
    db.create_user("fx_teacher", PASSWORD, "أ. هند")
    _join("fx_head", "fx_teacher")
    t, head = browser("fx_teacher"), browser("fx_head")
    page = t.get("/portfolio/school").text
    # one element per id: the export step's summary and the principal's review box apart
    assert page.count('id="ps-review"') == 1 and page.count('id="ps-mgr"') == 1
    # the management's tab, with what waits for review
    t.post("/portfolio/api/evidence", data={"key": "s1"}, files={"file": ("a.png", _png(), "image/png")})
    t.post("/portfolio/api/review", json={})
    for url in ("/school", "/school/sections", "/school/portfolios"):
        assert 'href="/school/portfolios"' in head.get(url).text
    assert "1 للمراجعة" in head.get("/school/portfolios").text
    # a school teacher's home: the eleven elements on the portfolio card, the trainers' schedule not among their tools
    home = t.get("/").text
    assert "11 عنصرًا للتقييم" in home and "قسّم الجدول" not in home
    aud = re.search(r'data-aud="([^"]*)" data-tool-tab="trainer_schedule"', home).group(1)
    assert "teacher" not in aud.split()
    # an institute's trainer keeps it, and the institute's portfolio card
    db.create_user("fx_ihead", PASSWORD, "أ. مدير المعهد")
    billing.create_school("معهد الإتقان", "school_s", "fx_ihead", "institute")
    db.create_user("fx_trainer", PASSWORD, "أ. مدرب")
    _join("fx_ihead", "fx_trainer")
    ihome = browser("fx_trainer").get("/").text
    assert "teacher" in re.search(r'data-aud="([^"]*)" data-tool-tab="trainer_schedule"', ihome).group(1).split()
    assert "مسار من 8 خطوات" in ihome
