"""Forgotten passwords (a recovery code, or a request to the admin), and the public pages: 404, robots, sitemap."""
from conftest import PASSWORD, browser

NEW = "Another-Pass-2027!"


def test_register_gives_a_recovery_code_that_resets_the_password(guest):
    r = guest.post("/auth/register", json={"accept": True, "username": "recoverme", "password": PASSWORD, "confirm": PASSWORD})
    assert r.status_code == 200, r.text
    code = r.json()["recovery_code"]
    assert len(code) == 19 and code.count("-") == 3
    c = browser()
    assert c.post("/auth/recover", json={"username": "recoverme", "code": "AAAA-BBBB-CCCC-DDDD", "password": NEW, "confirm": NEW}).status_code == 400
    assert c.post("/auth/recover", json={"username": "recoverme", "code": code, "password": "short", "confirm": "short"}).status_code == 400
    # typed in lower case and without dashes still works; the used code is replaced by a new one
    r = c.post("/auth/recover", json={"username": "recoverme", "code": code.replace("-", "").lower(), "password": NEW, "confirm": NEW})
    assert r.status_code == 200, r.text
    again = r.json()["recovery_code"]
    assert again != code
    assert c.get("/profile/recovery-code").json() == {"has": True}
    assert browser().post("/auth/login", json={"username": "recoverme", "password": PASSWORD}).status_code == 401
    assert browser().post("/auth/login", json={"username": "recoverme", "password": NEW}).status_code == 200
    assert browser().post("/auth/recover", json={"username": "recoverme", "code": code, "password": PASSWORD, "confirm": PASSWORD}).status_code == 400


def test_new_code_from_the_profile(make_user):
    c, user = make_user()
    assert c.get("/profile/recovery-code").json() == {"has": False}
    assert c.post("/profile/recovery-code", json={"password": "wrong"}).status_code == 400
    r = c.post("/profile/recovery-code", json={"password": PASSWORD})
    assert r.status_code == 200 and c.get("/profile/recovery-code").json() == {"has": True}
    v = browser().post("/auth/recover", json={"username": user["username"], "code": r.json()["recovery_code"], "password": NEW, "confirm": NEW})
    assert v.status_code == 200


def test_request_to_the_admin(make_user):
    _, user = make_user()
    c = browser()
    assert c.post("/auth/reset-request", json={"username": user["username"], "note": "جوال 05xxxxxxxx"}).json() == {"ok": True}
    assert c.post("/auth/reset-request", json={"username": "nobody-here"}).json() == {"ok": True}  # says nothing about the name
    admin = browser()
    assert admin.get("/admin/api/password-requests").status_code == 401
    assert admin.post("/admin/login", json={"passcode": "Tests-Admin-Code-1"}).status_code == 200
    reqs = admin.get("/admin/api/password-requests").json()["requests"]
    mine = [r for r in reqs if r["user_id"] == user["id"]]
    assert len(mine) == 1 and mine[0]["note"] == "جوال 05xxxxxxxx"
    assert admin.post(f"/admin/api/users/{user['id']}/password", json={"password": NEW, "confirm": NEW}).status_code == 200
    assert not [r for r in admin.get("/admin/api/password-requests").json()["requests"] if r["user_id"] == user["id"]]


def test_public_pages(guest):
    r = guest.get("/no-such-page", headers={"accept": "text/html"})
    assert r.status_code == 404 and "لم نجد هذه الصفحة" in r.text
    assert guest.get("/no-such-page").json() == {"detail": "Not Found"}
    assert "Sitemap:" in guest.get("/robots.txt").text and "<urlset" in guest.get("/sitemap.xml").text
    assert guest.get("/favicon.ico").status_code == 200
    assert guest.get("/manifest.webmanifest").json()["name"] == "منجزي"
    home = guest.get("/").text
    assert '<meta name="description"' in home and 'og:image' in home and 'href="/admin"' not in home


def test_sign_up_needs_the_terms_accepted(guest):
    r = guest.post("/auth/register", json={"username": "noaccept", "password": PASSWORD})
    assert r.status_code == 400 and "شروط الاستخدام" in r.json()["detail"]
    assert guest.post("/auth/register", json={"accept": "yes", "username": "noaccept", "password": PASSWORD}).status_code == 400
    ok = guest.post("/auth/register", json={"accept": True, "username": "noaccept", "password": PASSWORD})
    assert ok.status_code == 200
    assert "الموافقة على شروط الاستخدام" in guest.get("/profile/activity").text


def test_health_address_for_an_outside_monitor(guest):
    r = guest.get("/healthz")
    assert r.status_code == 200 and r.json() == {"ok": True, "database": "ok", "disk": "ok"}
    assert guest.head("/healthz").status_code == 200
    assert "Disallow: /healthz" in guest.get("/robots.txt").text
