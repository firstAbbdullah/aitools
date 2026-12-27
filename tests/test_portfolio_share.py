"""The school portfolio kept in the account, «أضف شاهدًا» from the phone, and the link with its QR code."""
import io
import re

from PIL import Image

import billing
from conftest import browser
from fastapi.testclient import TestClient

import main


def _png(color=(30, 120, 90)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), color).save(buf, "PNG")
    return buf.getvalue()


def _visitor() -> TestClient:
    c = TestClient(main.app)
    page = c.get("/")
    c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', page.text).group(1)
    return c


def _named(c, name="أ. سارة المعلمة"):
    assert c.post("/profile", json={"full_name": name, "organization": "متوسطة النور"}).status_code == 200


def test_state_saved_in_the_account_and_guarded_against_an_older_copy(make_user):
    c, _u = make_user()
    assert c.get("/portfolio/api/state").json()["state"] is None
    st = {"edition": "school", "personal": [], "standards": {"s1": {"note": "الدوام", "files": []}}, "cover": {}}
    at = c.put("/portfolio/api/state", json={"state": st, "base": None}).json()["updated_at"]
    assert c.get("/portfolio/api/state").json()["state"]["standards"]["s1"]["note"] == "الدوام"
    at2 = c.put("/portfolio/api/state", json={"state": st, "base": at}).json()["updated_at"]
    assert at2 > at
    r = c.put("/portfolio/api/state", json={"state": st, "base": at})  # an older copy: refused, the newer returned
    assert r.status_code == 409 and r.json()["updated_at"] == at2
    assert c.put("/portfolio/api/state", json={"state": {"edition": "other"}}).status_code == 400
    assert browser().get("/portfolio/api/state").status_code == 401


def test_evidence_from_the_phone_joins_its_element(make_user):
    c, _u = make_user()
    assert "/login" in browser().get("/portfolio/add", follow_redirects=False).headers["location"]
    page = c.get("/portfolio/add").text
    assert "أضف شاهدًا" in page and "الإدارة الصفية" in page
    r = c.post("/portfolio/api/evidence", data={"key": "s9", "title": "لوحة الشرف"}, files={"file": ("a.png", _png(), "image/png")})
    assert r.status_code == 200 and r.json()["count"] == 1
    st = c.get("/portfolio/api/state").json()["state"]
    assert st["standards"]["s9"]["files"][0]["title"] == "لوحة الشرف"
    assert c.post("/portfolio/api/evidence", data={"key": "zz"}, files={"file": ("a.png", _png(), "image/png")}).status_code == 400
    assert c.post("/portfolio/api/evidence", data={"key": "s9"}, files={"file": ("a.exe", b"MZ", "application/octet-stream")}).status_code == 400


def test_the_link_shows_the_elements_and_its_files_only(make_user):
    c, _u = make_user()
    _named(c)
    up = c.post("/portfolio/api/evidence", data={"key": "s4", "title": "التعلم التعاوني"}, files={"file": ("p.png", _png(), "image/png")}).json()
    assert up["count"] == 1
    d = c.post("/portfolio/api/share", json={"password": ""})
    assert d.status_code == 200, d.text
    sh = d.json()["share"]
    assert sh["url"].startswith("http") and "<svg" in sh["qr"] and sh["pdf_at"]
    token = sh["url"].rsplit("/", 1)[1]
    v = _visitor()
    page = v.get(f"/p/{token}")
    assert page.status_code == 200 and "أ. سارة المعلمة" in page.text and "التعلم التعاوني" in page.text
    fid = re.search(rf'/p/{token}/f/([0-9a-f]+)', page.text).group(1)
    img = v.get(f"/p/{token}/f/{fid}")
    assert img.status_code == 200 and img.headers["content-type"].startswith("image/") and img.headers["content-disposition"].startswith("inline")
    assert v.get(f"/p/{token}/f/{'0' * 32}").status_code == 404      # not in the portfolio
    pdf = v.get(f"/p/{token}/pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert c.get("/portfolio/api/share").json()["share"]["views"] == 1
    assert c.get("/portfolio/api/share/qr.png").content[:4] == b"\x89PNG"
    # a password: the page asks for it, the files stay closed until it is given
    c.post("/portfolio/api/share/password", json={"password": "1234"})
    v2 = _visitor()
    assert "رمز المرور" in v2.get(f"/p/{token}").text and v2.get(f"/p/{token}/f/{fid}").status_code == 404
    assert v2.post(f"/p/{token}", data={"password": "nope", "csrf_token": v2.headers["X-CSRF-Token"]}).status_code == 401
    r = v2.post(f"/p/{token}", data={"password": "1234", "csrf_token": v2.headers["X-CSRF-Token"]}, follow_redirects=False)
    assert r.status_code == 303
    assert v2.get(f"/p/{token}/f/{fid}").status_code == 200
    # stopped: the link no longer opens
    assert c.delete("/portfolio/api/share").json()["ok"]
    assert _visitor().get(f"/p/{token}").status_code == 404
    assert "Disallow: /p/" in _visitor().get("/robots.txt").text


def test_an_empty_portfolio_makes_no_link(make_user):
    c, _u = make_user()
    _named(c)
    r = c.post("/portfolio/api/share", json={})
    assert r.status_code == 400 and c.get("/portfolio/api/share").json()["share"] is None


def test_the_visitor_sees_the_introduction():
    home = _visitor().get("/").text
    assert 'id="landing-title"' in home and "ابدأ مجانًا" in home
    assert home.count("<h1") == 1
