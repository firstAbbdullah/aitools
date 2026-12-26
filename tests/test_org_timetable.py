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


def test_one_management_page_with_tabs():
    """The management of the school or the institute is one page: its sections are tabs, and the menu links it once."""
    _org("institute", "om")
    head, sup, t1 = browser("omhead"), browser("omvice"), browser("omt1")
    page = head.get("/school").text
    for href in ('href="/school/sections"', 'href="/school/timetables"', 'href="/school/calendar"'):
        assert href in page
    assert 'id="sc-invite"' in page and 'id="ic-box"' not in page  # the calendar is its own tab
    cal = head.get("/school/calendar").text
    assert 'id="ic-box"' in cal and 'id="sc-invite"' not in cal and 'href="/school/calendar" aria-current="page"' in cal
    assert page.count("إدارة المدرسة</a>") == 1 and "مدرستي</a>" not in page  # one link in the menu, no duplicate
    # the supervisor manages without the members tab, and /school takes them to the sections
    r = sup.get("/school", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/school/sections"
    sec = sup.get("/school/sections").text
    assert 'href="/school/timetables"' in sec and 'href="/school">' not in sec and 'href="/school/calendar"' not in sec
    assert sec.count("إدارة المدرسة</a>") == 1
    assert "إدارة المدرسة</a>" not in t1.get("/").text  # a trainer has no management link
    _org("school", "on")
    assert browser("onhead").get("/school/calendar", follow_redirects=False).headers["location"] == "/school"


def test_small_notes_of_the_review():
    """A member sees only their workplace's portfolio edition; the profile has five tabs and no «صفوفي» copy;
    the members table says whose timetable was sent."""
    s, head, ids = _org("school", "sn")
    t1 = browser("snt1")
    assert "نسخة المعاهد" not in t1.get("/portfolio/school").text
    db.create_user("snfree", PASSWORD, "أ. حر")
    assert "نسخة المعاهد" in browser("snfree").get("/portfolio/school").text
    prof = t1.get("/profile").text
    nav = prof[prof.index('class="page-nav"'):prof.index("</nav>", prof.index('class="page-nav"'))]
    assert nav.count("<a ") == 5 and 'id="question-bank"' not in prof and 'id="storage"' in prof
    sup = browser("snvice")
    sup.put(f"/school/api/timetables/{ids['t1']}", json={"cells": {"0-0": {"course": "أول أ", "subject": "", "room": ""}}})
    sent = {m["id"]: m["tt_sent"] for m in head.get("/school/api").json()["members"]}
    assert sent[ids["t1"]] and not sent[ids["t2"]]


def test_deletion_request_reaches_the_principal_and_the_admin():
    from test_billing import _admin
    s, head, ids = _org("school", "dr")
    t1 = browser("drt1")
    st = t1.get("/profile/delete-request").json()
    assert st["request"] is None and st["orgs"] and not st["leads"]
    assert t1.post("/profile/delete-request", json={"username": "drt1", "password": "wrong"}).status_code == 400
    assert t1.post("/profile/delete-request", json={"username": "other", "password": PASSWORD}).status_code == 400
    assert t1.post("/profile/delete-request", json={"username": "DRT1", "password": PASSWORD, "note": "انتقلت"}).json()["ok"]
    asked = {m["id"]: m["delete_asked"] for m in head.get("/school/api").json()["members"]}
    assert asked[ids["t1"]] and not asked[ids["t2"]]
    a = _admin()
    reqs = a.get("/admin/api/deletion-requests").json()["requests"]
    mine = next(r for r in reqs if r["user_id"] == ids["t1"])
    assert mine["note"] == "انتقلت" and mine["orgs"]
    # the head of the school has no one above them: the request goes to the admin only, with a word about the school
    hs = head.get("/profile/delete-request").json()
    assert hs["leads"] and not hs["orgs"]
    # cancelled, then asked again and done by the admin: the account and its membership are gone
    t1.delete("/profile/delete-request")
    assert not any(r["user_id"] == ids["t1"] for r in a.get("/admin/api/deletion-requests").json()["requests"])
    t1.post("/profile/delete-request", json={"username": "drt1", "password": PASSWORD})
    assert a.delete(f"/admin/api/users/{ids['t1']}").status_code == 200
    assert ids["t1"] not in [m["id"] for m in head.get("/school/api").json()["members"]]
    assert not any(r["user_id"] == ids["t1"] for r in a.get("/admin/api/deletion-requests").json()["requests"])
