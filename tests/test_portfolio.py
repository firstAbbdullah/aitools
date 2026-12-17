"""«مُعدّ ملف الإنجاز»: the whole wizard through the HTTP API (FastAPI TestClient)."""
import colorsys
import io
import json
import re
import time
import zipfile

import docx
import pymupdf
import pytest
from PIL import Image, ImageDraw

import branding
import portfolio
import portfolio_evidence as ev
import portfolio_exporters as px
import tempfiles

ARABIC = re.compile(r"[\u0600-\u06FF\uFB50-\uFDFF\uFE70-\uFEFF]")
ALL_OUTPUTS = [k for k, _ in px.SECTIONS]


# ---------------------------------------------------------------- helpers

def png(size=(400, 300), color=(30, 120, 200), mode="RGB") -> bytes:
    img = Image.new(mode, size, color)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def colored_logo() -> bytes:
    """Orange ring around a purple square on a transparent background, with white and black details."""
    img = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((10, 10, 290, 290), fill=(230, 120, 30, 255))
    d.rectangle((90, 90, 210, 210), fill=(110, 40, 160, 255))
    d.rectangle((130, 130, 170, 170), fill=(255, 255, 255, 255))
    d.line((10, 295, 290, 295), fill=(0, 0, 0, 255), width=4)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def upload(c, name, data, role="evidence", ctype=None):
    ctype = ctype or {"png": "image/png", "jpg": "image/jpeg", "pdf": "application/pdf", "csv": "text/csv"}.get(
        name.rsplit(".", 1)[-1], "application/octet-stream")
    return c.post("/portfolio/api/files", files={"file": (name, data, ctype)}, data={"role": role})


def build(c, state, outputs=ALL_OUTPUTS, formats=("pdf", "docx"), bundles=("pdf", "docx", "zip")):
    r = c.post("/portfolio/api/build", json={"state": state, "outputs": list(outputs), "formats": list(formats),
                                             "bundles": list(bundles)})
    assert r.status_code == 200, r.text
    return r.json()


def check_pdf(data: bytes, min_pages=1) -> int:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        pages = doc.page_count
        text = "".join(p.get_text() for p in doc)
    assert pages >= min_pages
    assert len(ARABIC.findall(text)) > 50, "the PDF carries Arabic text"
    return pages


def check_docx(data: bytes) -> docx.Document:
    d = docx.Document(io.BytesIO(data))
    text = "\n".join(p.text for p in d.paragraphs) + "".join(c.text for t in d.tables for r in t.rows for c in r.cells)
    assert ARABIC.search(text)
    xml = d.element.xml
    assert "<w:bidi/>" in xml, "paragraphs are right to left"
    if d.tables:
        assert "bidiVisual" in xml, "tables are right to left"
    assert "Amiri" in xml
    return d


def is_colour(hex_: str) -> bool:
    r, g, b = (int(hex_[i:i + 2], 16) / 255 for i in (0, 2, 4))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return s > 0.25 and 0.08 < l < 0.92


# ---------------------------------------------------------------- the full path with the demo data

def test_demo_full_path_guest(guest):
    r = guest.post("/portfolio/api/demo")
    assert r.status_code == 200, r.text
    state = r.json()["state"]
    assert state["schedule"]["result"]["entries"]
    assert state["curriculum"]["result"]["grid"] and state["curriculum"]["days"], "plan linked to the schedule's days"
    assert state["lesson"]["pack"]["mcq"] and state["activities"]["pack"]["cards"]
    assert len(state["questions"]["items"]) == 4 and len(state["remedial"]["students"]) == 2
    assert len(state["portfolio"]["evidence"]) == 3 and state["logo"]
    # the linked plan only uses the teacher's days
    days = set(state["curriculum"]["days"])
    for week in state["curriculum"]["result"]["grid"]:
        assert all(not cell for i, cell in enumerate(week) if i not in days)

    # a coloured logo chosen in the wizard: its colours, never white / black / grey
    logo = upload(guest, "logo.png", colored_logo(), role="logo").json()["file"]
    state["logo"] = logo
    pal = px.brand(ev.read(_guest_owner(guest), logo["id"])[1], "", "", "").palette
    assert pal.from_logo and is_colour(pal.primary) and is_colour(pal.secondary)
    assert branding.contrast(pal.primary, "FFFFFF") >= 4.5

    # one PDF evidence attachment as well (merged in with PyMuPDF)
    att = upload(guest, "شهادة.pdf", _sample_pdf()).json()["file"]
    state["portfolio"]["evidence"].append({"file": att["id"], "title": "شهادة مرفقة", "description": "", "axis": ""})

    out = build(guest, state)
    assert out["guest"] is True
    keys = {o["key"] for o in out["outputs"]}
    assert {f"{k}-{f}" for k in ALL_OUTPUTS for f in ("pdf", "docx")} | {"all-pdf", "all-docx", "all-zip"} == keys
    for o in out["outputs"]:
        assert o["size"] > 0 and re.fullmatch(r"\d+(\.\d)? (KB|MB)", o["size_text"]) and o["saved"] is None
    files = {}
    for o in out["outputs"]:
        r = guest.get(f"/portfolio/api/build/{out['token']}/{o['key']}")
        assert r.status_code == 200
        files[o["key"]] = r.content
        if o["fmt"] == "pdf":
            assert check_pdf(r.content) == o["pages"]
        elif o["fmt"] == "docx":
            check_docx(r.content)
        # a visitor's copy is deleted once delivered
        assert guest.get(f"/portfolio/api/build/{out['token']}/{o['key']}").status_code == 404

    combined = files["all-pdf"]
    with pymupdf.open(stream=combined, filetype="pdf") as doc:
        toc = doc.get_toc()
        assert any(t[1] == "الملاحق" for t in toc), "attachments bookmarked"
        assert any("الجدول الدراسي" == t[1] for t in toc)
        assert doc.page_count > 10
        last = doc[-1].get_text()
    assert "Evidence attachment" in last  # the attached PDF's own page, merged at the end
    with zipfile.ZipFile(io.BytesIO(files["all-zip"])) as z:
        names = z.namelist()
        assert len(names) == 14 and all(z.read(n) for n in names)
    assert sum(n.endswith(".pdf") for n in names) == 7


def _guest_owner(client):
    return ev.Owner.guest(client.cookies.get("pf_guest"))


def _sample_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Evidence attachment page", fontsize=14)
    data = doc.tobytes()
    doc.close()
    return data


def test_preview_pdf_and_docx_twin(guest):
    state = guest.post("/portfolio/api/demo").json()["state"]
    out = build(guest, state, outputs=["questions"], formats=["pdf", "docx"], bundles=[])
    for key in ("questions-pdf", "questions-docx"):
        r = guest.get(f"/portfolio/api/build/{out['token']}/{key}/preview")
        assert r.status_code == 200
        body = r.json()
        assert body["kind"] == "pages" and body["pages"][0]["src"].startswith("data:image/jpeg;base64,")


# ---------------------------------------------------------------- identity colours

def test_no_logo_uses_platform_colours():
    pal = px.brand(None, "t", "o", "a").palette
    assert pal == branding.DEFAULT_PALETTE and not pal.from_logo


@pytest.mark.parametrize("img", [
    png((200, 200), (255, 255, 255)),                 # white
    png((200, 200), (0, 0, 0)),                       # black
    png((200, 200), (128, 128, 128)),                 # grey
    png((200, 200), (0, 0, 0, 0), mode="RGBA"),       # fully transparent
    b"not an image at all",                           # unreadable
])
def test_logo_without_clear_colour_falls_back(img):
    assert px.brand(img, "", "", "").palette == branding.DEFAULT_PALETTE


def test_pale_logo_is_darkened_for_contrast():
    pal = px.brand(png((200, 200), (255, 225, 60)), "", "", "").palette  # pale yellow
    assert pal.from_logo and branding.contrast(pal.primary, "FFFFFF") >= 4.5


def test_guest_build_without_logo(guest):
    state = portfolio.blank_state()
    state["portfolio"] = {"cover": {"name": "أ. تجربة", "organization": "مدرسة 21 (English name)"}, "bio": "نبذة 2025 مع English",
                          "axes": [{"id": "a1", "title": "محور", "description": "وصف"}], "evidence": []}
    out = build(guest, state, outputs=["portfolio"], formats=["pdf", "docx"], bundles=[])
    pdf = guest.get(f"/portfolio/api/build/{out['token']}/portfolio-pdf").content
    check_pdf(pdf)
    check_docx(guest.get(f"/portfolio/api/build/{out['token']}/portfolio-docx").content)


def test_mixed_text_reads_in_order():
    """Arabic + numbers + English in one line keeps the numbers and the Latin words intact."""
    shaped = branding.ar("الفصل الأول 1447هـ مع Google Forms")
    assert "1447" in shaped and "Google Forms" in shaped


# ---------------------------------------------------------------- drafts (signed-in users)

def test_draft_save_load_update(make_user):
    c, user = make_user()
    state = portfolio.blank_state()
    state["portfolio"]["cover"]["name"] = "أ. ليلى"
    state["step"] = 4
    r = c.post("/portfolio/api/drafts", json={"state": state})
    assert r.status_code == 200, r.text
    d = r.json()["draft"]
    assert d["title"] == "ملف إنجاز أ. ليلى" and d["step"] == 4 and d["created_at"] and d["updated_at"]
    got = c.get(f"/portfolio/api/drafts/{d['id']}").json()["draft"]
    assert got["state"]["portfolio"]["cover"]["name"] == "أ. ليلى"
    time.sleep(1.1)
    state["step"] = 7
    state["remedial"]["students"] = [{"name": "طالب"}]
    up = c.put(f"/portfolio/api/drafts/{d['id']}", json={"state": state}).json()["draft"]
    assert up["step"] == 7 and up["updated_at"] > d["updated_at"] and up["created_at"] == d["created_at"]
    assert c.get(f"/portfolio/api/drafts/{d['id']}").json()["draft"]["state"]["remedial"]["students"][0]["name"] == "طالب"
    listed = c.get("/portfolio/api/drafts").json()["drafts"]
    assert [x["id"] for x in listed] == [d["id"]] and "state" not in listed[0]
    assert c.delete(f"/portfolio/api/drafts/{d['id']}").status_code == 200
    assert c.get(f"/portfolio/api/drafts/{d['id']}").status_code == 404


def test_drafts_need_an_account(guest):
    assert guest.get("/portfolio/api/drafts").status_code == 401
    assert guest.post("/portfolio/api/drafts", json={"state": {}}).status_code == 401


def test_user_build_is_saved_in_my_files(make_user):
    c, user = make_user()
    state = c.post("/portfolio/api/demo").json()["state"]
    out = build(c, state, outputs=["portfolio", "remedial"], formats=["pdf", "docx"], bundles=["pdf"])
    assert out["guest"] is False
    assert all(o["saved"] for o in out["outputs"])
    mine = c.get("/profile/files").json()["files"]
    assert {f["fmt"] for f in mine} == {"pdf", "docx"} and len(mine) == len(out["outputs"])
    docx_file = next(f for f in mine if f["fmt"] == "docx")
    check_docx(c.get(f"/profile/files/{docx_file['id']}").content)
    # a signed-in user's copy stays downloadable (it is also in «ملفاتي»)
    for _ in range(2):
        assert c.get(f"/portfolio/api/build/{out['token']}/portfolio-pdf").status_code == 200


# ---------------------------------------------------------------- questions from Google Forms

FORMS_CSV = (
    "Timestamp,Email Address,Score,What is 2+2?,اختر الأعداد الزوجية,الشمس نجم,اشرح دورة الماء\n"
    "2025/10/05 08:01:00 AM GMT+3,a@example.com,3 / 4,4,2;4,صواب,يتبخر الماء ثم يتكاثف ويهطل مطرًا على الأرض مرة أخرى في دورة مستمرة\n"
    "2025/10/05 08:02:00 AM GMT+3,b@example.com,2 / 4,5,2;6,خطأ,تبخر ثم تكاثف ثم هطول ثم جريان سطحي وتسرب إلى باطن الأرض والمياه الجوفية\n"
    "2025/10/05 08:03:00 AM GMT+3,c@example.com,2 / 4,4,4,صواب,الماء يدور بين المحيطات والهواء واليابسة باستمرار وفي رحلة لا تتوقف أبدًا\n"
    "Answer key,,,4,2;4;6,صواب,\n"
)


def test_import_google_forms_csv(guest):
    r = guest.post("/portfolio/api/questions/import", files={"file": ("ردود.csv", FORMS_CSV.encode("utf-8-sig"), "text/csv")})
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [q["text"] for q in items] == ["What is 2+2?", "اختر الأعداد الزوجية", "الشمس نجم", "اشرح دورة الماء"]
    assert items[0]["type"] == "choice" and items[0]["answer"] == "4" and set(items[0]["options"]) == {"4", "5"}
    assert items[1]["type"] == "checkbox" and items[1]["answer"] == "2؛ 4؛ 6"
    assert items[2]["type"] == "truefalse" and items[2]["answer"] == "صواب"
    assert items[3]["type"] == "paragraph" and items[3]["options"] == []


def test_import_question_bank_xlsx_and_json(guest):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["السؤال", "النوع", "الخيار 1", "الخيار 2", "الخيار 3", "الإجابة"])
    ws.append(["كم عدد أيام الأسبوع؟", "اختيار من متعدد", "5", "7", "10", "2"])
    buf = io.BytesIO()
    wb.save(buf)
    items = guest.post("/portfolio/api/questions/import", files={"file": ("bank.xlsx", buf.getvalue(), "application/octet-stream")}).json()["items"]
    assert items == [{"text": "كم عدد أيام الأسبوع؟", "type": "choice", "options": ["5", "7", "10"], "answer": "7", "points": 0}]
    api_shape = {"items": [{"title": "Q", "questionItem": {"question": {"grading": {"pointValue": 3, "correctAnswers": {"answers": [{"value": "ب"}]}},
                                                                         "choiceQuestion": {"type": "RADIO", "options": [{"value": "أ"}, {"value": "ب"}]}}}}]}
    items = guest.post("/portfolio/api/questions/import", files={"file": ("form.json", json.dumps(api_shape).encode(), "application/json")}).json()["items"]
    assert items[0]["answer"] == "ب" and items[0]["points"] == 3


def test_google_forms_reading_is_optional(make_user, guest):
    c, _ = make_user()
    r = c.post("/portfolio/api/questions/google", json={"form": "https://docs.google.com/forms/d/" + "a" * 30 + "/edit"})
    assert r.status_code == 400 and "CSV" in r.json()["detail"]      # no access token: the file import is the way
    assert guest.post("/portfolio/api/questions/google", json={"form": "x"}).status_code == 401
    assert c.put("/profile/google-forms", json={"token": "short"}).status_code == 400
    assert c.put("/profile/google-forms", json={"token": "ya29." + "A" * 40}).status_code == 200
    assert c.get("/profile/google-forms").json() == {"configured": True}
    import db
    sealed = db.get_gforms_token(db.user_id_by_name(_username(c)))
    assert sealed and "ya29" not in sealed                           # stored encrypted
    assert c.delete("/profile/google-forms").json()["configured"] is False


def _username(c):
    return c.get("/auth/me").json()["user"]["username"]


def test_bad_question_files(guest):
    r = guest.post("/portfolio/api/questions/import", files={"file": ("q.exe", b"MZ\x90\x00", "application/octet-stream")})
    assert r.status_code == 400
    r = guest.post("/portfolio/api/questions/import", files={"file": ("q.xlsx", b"not a zip", "application/octet-stream")})
    assert r.status_code == 400


# ---------------------------------------------------------------- uploads: refused formats, sizes, traversal

@pytest.mark.parametrize("name,data,ctype,role", [
    ("virus.exe", b"MZ" + b"\x00" * 100, "application/octet-stream", "evidence"),       # extension not allowed
    ("page.html", b"<html></html>", "text/html", "evidence"),
    ("fake.png", b"%PDF-1.4 not a png", "image/png", "evidence"),                       # magic bytes do not match
    ("photo.png", png(), "application/pdf", "evidence"),                                 # declared type does not match
    ("broken.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 200, "image/png", "evidence"),      # not decodable
    ("doc.pdf", b"%PDF-1.4\n%garbage", "application/pdf", "evidence"),                 # unreadable PDF
    ("sheet.xlsx", b"PK\x03\x04garbage", "application/octet-stream", "logo"),           # wrong role
    ("x.png", png(), "image/png", "secret"),                                             # unknown role
])
def test_refused_uploads(guest, name, data, ctype, role):
    r = upload(guest, name, data, role=role, ctype=ctype)
    assert r.status_code == 400, (name, r.status_code, r.text)


def test_too_large_and_decompression_bomb(guest):
    big = b"\x89PNG\r\n\x1a\n" + b"\x00" * (ev.MAX_BYTES["image"] + 10)
    assert upload(guest, "big.png", big).status_code in (400, 413)
    # a tiny file that declares a huge picture (decompression bomb)
    img = Image.new("1", (12000, 12000))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    assert len(buf.getvalue()) < 2 * 1024 * 1024
    r = upload(guest, "bomb.png", buf.getvalue())
    assert r.status_code == 400 and "كبيرة" in r.json()["detail"]
    # the request body itself is capped before it is read
    r = guest.post("/portfolio/api/files", content=b"x" * 10, headers={"Content-Length": str(200 * 1024 * 1024),
                                                                       "Content-Type": "multipart/form-data; boundary=x"})
    assert r.status_code == 413


def test_evidence_count_limit(guest, monkeypatch):
    monkeypatch.setattr(ev, "MAX_GUEST_FILES", 2)
    for i in range(2):
        assert upload(guest, f"e{i}.png", png()).status_code == 200
    r = upload(guest, "e3.png", png())
    assert r.status_code == 400 and "الحد الأقصى" in r.json()["detail"]


def test_stored_names_are_random_and_inside_storage(make_user):
    c, user = make_user()
    r = upload(c, "../../../../etc/passwd.png", png())
    assert r.status_code == 200
    f = r.json()["file"]
    assert re.fullmatch(r"[0-9a-f]{32}", f["id"]) and "/" not in f["name"] and ".." not in f["name"]
    path = ev.path_for(ev.Owner.user(user["id"]), f["id"])
    assert path.parent == (ev.PORTFOLIO_DIR / f"u{user['id']}").resolve() and path.name == f"{f['id']}.jpg"
    # EXIF and the original bytes are gone: the image was decoded and re-encoded
    with Image.open(path) as img:
        assert img.format == "JPEG"


@pytest.mark.parametrize("fid", ["../../platform.db", "..%2F..%2Fplatform.db", "%2e%2e%2fsettings.json",
                                 "0" * 31 + "/", "A" * 32, "0" * 32 + ".png"])
def test_path_traversal_is_refused(guest, fid):
    assert guest.get(f"/portfolio/api/files/{fid}").status_code == 404
    assert guest.get(f"/portfolio/api/files/{fid}/thumb").status_code == 404
    assert guest.delete(f"/portfolio/api/files/{fid}").status_code in (404, 405)
    assert ev.path_for(_guest_owner(guest), fid) is None
    assert portfolio.build_output(_guest_owner(guest), "../" + "0" * 29, "all-pdf") is None
    assert portfolio.build_output(_guest_owner(guest), "0" * 32, "../../x-pdf") is None


def test_symlink_is_not_followed(make_user, tmp_path):
    c, user = make_user()
    f = upload(c, "a.png", png()).json()["file"]
    owner = ev.Owner.user(user["id"])
    real = ev.path_for(owner, f["id"])
    secret = tmp_path / "secret.txt"
    secret.write_text("secret")
    real.unlink()
    real.symlink_to(secret)
    assert c.get(f"/portfolio/api/files/{f['id']}").status_code == 404


# ---------------------------------------------------------------- IDOR

def test_other_users_cannot_reach_drafts_files_or_builds(make_user, guest):
    a, ua = make_user()
    b, ub = make_user()
    d = a.post("/portfolio/api/drafts", json={"state": portfolio.blank_state()}).json()["draft"]
    f = upload(a, "a.png", png()).json()["file"]
    state = portfolio.blank_state()
    state["portfolio"] = {"cover": {"name": "أ"}, "bio": "", "axes": [{"id": "x", "title": "م", "description": ""}],
                          "evidence": [{"file": f["id"], "title": "ش", "axis": "x"}]}
    out = build(a, state, outputs=["portfolio"], formats=["pdf"], bundles=[])
    for other in (b, guest):
        assert other.get(f"/portfolio/api/drafts/{d['id']}").status_code in (401, 404)
        assert other.put(f"/portfolio/api/drafts/{d['id']}", json={"state": {}}).status_code in (401, 404)
        assert other.delete(f"/portfolio/api/drafts/{d['id']}").status_code in (401, 404)
        assert other.get(f"/portfolio/api/files/{f['id']}").status_code == 404
        assert other.get(f"/portfolio/api/files/{f['id']}/thumb").status_code == 404
        assert other.delete(f"/portfolio/api/files/{f['id']}").status_code == 404
        assert other.get(f"/portfolio/api/build/{out['token']}/portfolio-pdf").status_code == 404
        assert other.get(f"/portfolio/api/build/{out['token']}/portfolio-pdf/preview").status_code == 404
        # someone else's evidence id in your own state is dropped, never read
        out2 = build(other, state, outputs=["portfolio"], formats=["pdf"], bundles=[])
        pdf = other.get(f"/portfolio/api/build/{out2['token']}/portfolio-pdf").content
        with pymupdf.open(stream=pdf, filetype="pdf") as doc:
            assert all(not p.get_images() for p in doc)
    # the owner still has everything
    assert a.get(f"/portfolio/api/drafts/{d['id']}").status_code == 200
    assert a.get(f"/portfolio/api/files/{f['id']}").status_code == 200


def test_guest_without_session_token(guest):
    from fastapi.testclient import TestClient

    import main
    c = TestClient(main.app)
    page = c.get("/")
    c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', page.text).group(1)
    assert upload(c, "a.png", png()).status_code == 400          # no visitor token: nothing stored
    c.cookies.set("pf_guest", "guess", path="/portfolio")
    assert upload(c, "a.png", png()).status_code == 400          # a malformed / guessable token is refused


def test_csrf_is_required(guest):
    guest.headers.pop("X-CSRF-Token")
    assert upload(guest, "a.png", png()).status_code == 403
    assert guest.post("/portfolio/api/demo").status_code == 403
    assert guest.post("/portfolio/api/build", json={"state": {}}).status_code == 403


# ---------------------------------------------------------------- temporary files

def test_temp_files_are_cleaned(guest):
    owner = _guest_owner(guest)
    f = upload(guest, "a.png", png()).json()["file"]
    assert ev.path_for(owner, f["id"]).is_file()
    state = portfolio.blank_state()
    state["questions"] = {"title": "", "items": [{"text": "سؤال", "type": "short", "options": [], "answer": ""}]}
    out = build(guest, state, outputs=["questions"], formats=["pdf", "docx"], bundles=[])
    built = list(portfolio.BUILD_DIR.glob(out["token"] + ".*"))
    assert len(built) == 4  # json, pdf, docx and the docx's preview twin
    # delivered to a visitor: removed right away
    guest.get(f"/portfolio/api/build/{out['token']}/questions-pdf")
    assert not (portfolio.BUILD_DIR / f"{out['token']}.questions-pdf.pdf").exists()
    # the periodic sweep removes what has expired, and only that
    later = time.time() + max(ev.GUEST_TTL, portfolio.BUILD_TTL) + 60
    fresh = upload(guest, "b.png", png()).json()["file"]
    tempfiles.sweep(ev.GUEST_CACHE, now=later)
    tempfiles.sweep(portfolio.BUILD_CACHE, now=later)
    assert ev.path_for(owner, f["id"]) is None and ev.path_for(owner, fresh["id"]) is None
    assert not list(portfolio.BUILD_DIR.glob(out["token"] + ".*"))
    assert not list(ev.GUEST_DIR.glob(owner.key + "_*"))
    # both caches are part of the background sweep
    assert {"portfolio", "portfolio_builds"} <= set(tempfiles._caches)


def test_deleting_an_account_removes_its_portfolio_files(make_user):
    c, user = make_user()
    upload(c, "a.png", png())
    folder = ev.PORTFOLIO_DIR / f"u{user['id']}"
    assert any(folder.iterdir())
    ev.remove_user_dir(user["id"])
    assert not folder.exists()
