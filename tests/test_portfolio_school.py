"""ملف الإنجاز للمدارس: the eleven elements of the performance evaluation, each with its evidence."""
import io

import pymupdf
from PIL import Image

import billing
import db
import portfolio_school
from conftest import PASSWORD, browser


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), (30, 120, 90)).save(buf, "PNG")
    return buf.getvalue()


def test_school_edition(make_user):
    c, user = make_user()
    assert c.get("/portfolio", follow_redirects=False).headers["location"] == "/portfolio/school"
    page = c.get("/portfolio/school").text
    assert "تنوع أساليب التقويم" in page and "التفاعل مع أولياء الأمور" in page
    up = c.post("/portfolio/api/files", data={"role": "evidence"}, files={"file": ("محضر اجتماع.png", _png(), "image/png")}).json()["file"]
    state = {"edition": "school", "personal": [], "standards": {
        "s3": {"note": "اجتماع أولياء الأمور الأول", "files": [{**up, "title": "محضر اجتماع أولياء الأمور"}]},
        "s9": {"note": "قواعد الصف", "files": [{"id": "0" * 32, "title": "ليس لي"}]}}}
    r = c.post("/portfolio/api/build", json={"state": state, "outputs": [], "bundles": ["pdf", "docx", "zip"]}).json()
    keys = {o["key"] for o in r["outputs"]}
    assert {"all-pdf", "all-docx", "all-zip"} <= keys, r
    assert any("ليس لي" in w for w in r["warnings"])
    pdf = c.get(f"/portfolio/api/build/{r['token']}/all-pdf")
    assert pdf.status_code in (200, 402)
    if pdf.status_code == 200:
        text = "".join(p.get_text() for p in pymupdf.open(stream=pdf.content, filetype="pdf"))
        assert "ﺃﻭﻟﻴﺎﺀ" in text or "أولياء" in text


def test_institute_keeps_its_portfolio():
    db.create_user("pfhead", PASSWORD, "أ. مدير")
    db.create_user("pftr", PASSWORD, "أ. مدرب")
    billing.create_school("معهد", "school_s", "pfhead", "institute")
    assert browser("pfhead").get("/portfolio", follow_redirects=False).status_code == 200
    assert portfolio_school.FILE_NAMES["s10"].startswith("10-")
