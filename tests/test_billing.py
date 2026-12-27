"""Plans and activation codes, school accounts, and the paywall (off by default: nothing is locked)."""
from conftest import PASSWORD, browser

import billing


def _admin():
    a = browser()
    assert a.post("/admin/login", json={"passcode": "Tests-Admin-Code-1"}).status_code == 200
    return a


def test_pricing_page_and_paywall_off_by_default(guest, make_user):
    r = guest.get("/pricing")
    assert r.status_code == 200 and "باقة المعلم" in r.text and "89" in r.text and "790" in r.text
    assert "الاشتراكات لم تبدأ بعد" in r.text
    c, _ = make_user()
    st = c.get("/profile/plan").json()
    assert st["paywall"] is False
    assert c.get("/classes").status_code == 200 and "هذه الأدوات ضمن باقة المعلم" not in c.get("/classes").text


def test_trial_starts_for_a_teacher(guest):
    r = guest.post("/auth/register", json={"accept": True, "username": "trialteacher", "password": PASSWORD, "confirm": PASSWORD, "audience": "teacher"})
    assert r.status_code == 200
    st = guest.get("/profile/plan").json()
    assert st["trial_ends"] and st["access"]["teacher"] == {"active": True, "until": st["trial_ends"], "via": "trial"}


def test_activation_code(make_user):
    c, user = make_user()
    admin = _admin()
    assert c.post("/admin/api/billing/codes", json={"plan": "teacher"}).status_code == 401
    codes = admin.post("/admin/api/billing/codes", json={"plan": "teacher", "count": 2, "note": "تحويل 123"}).json()["codes"]
    assert len(codes) == 2 and all(len(x) == 19 for x in codes)
    assert c.post("/profile/plan/activate", json={"code": "AAAA-BBBB-CCCC-DDDD"}).status_code == 400
    r = c.post("/profile/plan/activate", json={"code": codes[0].lower()})
    assert r.status_code == 200, r.text
    st = r.json()["status"]
    assert st["access"]["teacher"]["via"] == "plan" and st["access"]["portfolio"]["via"] == "plan"
    # used once only; a second code adds a year after the first
    assert c.post("/profile/plan/activate", json={"code": codes[0]}).json()["detail"] == "هذا الرمز استُخدم من قبل."
    first_end = r.json()["ends"]
    second = c.post("/profile/plan/activate", json={"code": codes[1]}).json()
    assert second["ends"] > first_end
    listed = admin.get("/admin/api/billing").json()
    assert sum(1 for x in listed["codes"] if x["used_by"] == user["username"]) == 2
    assert all(codes[0] not in str(x) for x in listed["codes"])  # only a hint of the code is kept
    # an unused code can be withdrawn, a used one cannot
    spare = admin.post("/admin/api/billing/codes", json={"plan": "portfolio"}).json()["codes"][0]
    cid = next(x["id"] for x in admin.get("/admin/api/billing").json()["codes"] if x["hint"] == spare[-4:] and not x["used_at"])
    assert admin.delete(f"/admin/api/billing/codes/{cid}").status_code == 200
    assert c.post("/profile/plan/activate", json={"code": spare}).status_code == 400


def test_school_account(make_user):
    principal, p = make_user()
    admin = _admin()
    assert admin.post("/admin/api/billing/schools", json={"name": "مدرسة النور", "plan": "school_s", "principal": "nobody-x"}).status_code == 400
    s = admin.post("/admin/api/billing/schools", json={"name": "مدرسة النور", "plan": "school_s", "principal": p["username"]}).json()
    assert s["seats"] == 15 and s["used"] == 0  # the principal is outside the seats
    assert principal.get("/school").status_code == 200 and "دعوة المعلمين" in principal.get("/school").text
    link = principal.post("/school/api/invite", json={}).json()["link"]
    token = link.rsplit("/", 1)[1]
    # teachers join with the link
    members = []
    for _ in range(3):
        c, u = make_user()
        assert "انضم إلى المدرسة" in c.get(f"/school/join/{token}").text
        assert c.post(f"/school/join/{token}", json={}).status_code == 200
        assert c.get("/profile/plan").json()["access"]["teacher"]["via"] == "school"
        assert c.get("/school").status_code == 200 and "دعوة المعلمين" not in c.get("/school").text  # not the principal
        assert c.get("/school/api").status_code == 403
        members.append((c, u))
    data = principal.get("/school/api").json()
    assert data["used"] == 3 and len(data["members"]) == 4
    # a vice-principal and a counsellor do not take a seat
    assert principal.post(f"/school/api/members/{members[0][1]['id']}", json={"role": "vice"}).json()["used"] == 2
    assert principal.post(f"/school/api/members/{members[1][1]['id']}", json={"role": "counselor"}).json()["used"] == 1
    # a new link stops the old one
    principal.post("/school/api/invite", json={})
    c, _ = make_user()
    assert c.post(f"/school/join/{token}", json={}).status_code == 400
    # the principal removes a member; a member leaves by themselves
    assert principal.delete(f"/school/api/members/{members[2][1]['id']}").json()["used"] == 0
    assert members[2][0].get("/profile/plan").json()["school"] is None
    assert members[0][0].post("/profile/plan/leave-school", json={}).status_code == 200
    assert principal.post("/profile/plan/leave-school", json={}).status_code == 400
    # the seats are counted
    sid = s["id"]
    with billing.db.connect() as conn:
        conn.execute("UPDATE schools SET seats=1 WHERE id=?", (sid,))
    link = principal.post("/school/api/invite", json={}).json()["link"]
    token = link.rsplit("/", 1)[1]
    a, _ = make_user()
    b, _ = make_user()
    assert a.post(f"/school/join/{token}", json={}).status_code == 200
    assert b.post(f"/school/join/{token}", json={}).json()["detail"] == "اكتمل عدد المعلمين في باقة هذه المدرسة."
    # deleting the school keeps the accounts
    assert admin.delete(f"/admin/api/billing/schools/{sid}").status_code == 200
    assert a.get("/profile/plan").json()["school"] is None


def test_paywall_on_locks_teacher_tools(make_user):
    admin = _admin()
    c, _ = make_user()
    try:
        assert admin.post("/admin/api/billing/settings", json={"paywall": True}).json()["paywall"] is True
        assert "هذه الأدوات ضمن باقة المعلم" in c.get("/classes").text
        code = admin.post("/admin/api/billing/codes", json={"plan": "teacher"}).json()["codes"][0]
        c.post("/profile/plan/activate", json={"code": code})
        assert "هذه الأدوات ضمن باقة المعلم" not in c.get("/classes").text
    finally:
        admin.post("/admin/api/billing/settings", json={"paywall": False})


def test_privacy_and_terms_pages(guest):
    p, t = guest.get("/privacy"), guest.get("/terms")
    assert p.status_code == 200 and "سياسة الخصوصية" in p.text and "بيانات الطلاب" in p.text
    assert t.status_code == 200 and "الاشتراكات والدفع" in t.text and 'href="/terms"' in guest.get("/").text
    for page in (p.text, t.text):
        body = page[page.index('<div class="legal"'):]
        assert not any(w in body for w in ("ذكاء", "نموذج", "مفتاح", "API"))
    a = _admin()
    a.post("/admin/api/billing/settings", json={"contact_info": "واتساب 0500000000"})
    assert "واتساب 0500000000" in guest.get("/privacy").text and "/privacy" in guest.get("/sitemap.xml").text


def test_admin_insights(make_user):
    c, u = make_user()
    c.get("/")
    a = _admin()
    d = a.get("/admin/api/insights").json()
    assert d["users"] >= 1 and d["active"]["month"] >= 1 and len(d["days"]) == 30
    assert {"people", "orgs", "institutes", "revenue", "expiring", "by_plan"} <= set(d["subs"])
    assert browser().get("/admin/api/insights").status_code == 401


def test_cookie_notice_on_every_page(guest):
    for url in ("/", "/pricing", "/privacy"):
        page = guest.get(url).text
        assert 'id="cookie-bar"' in page and 'href="/privacy#cookies"' in page
    assert 'id="cookies"' in guest.get("/privacy").text


def test_the_school_calendar_has_its_own_admin_page():
    from conftest import browser
    assert browser().get("/admin/calendar", follow_redirects=False).headers["location"] == "/admin"
    a = _admin()
    page = a.get("/admin/calendar").text
    assert 'id="sec-cal"' in page and "admin_calendar.js" in page
    panel = a.get("/admin").text
    assert 'id="sec-cal"' not in panel and 'href="/admin/calendar"' in panel
