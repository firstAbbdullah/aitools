"""«ملف الإنجاز»: the step-by-step wizard through the HTTP API (FastAPI TestClient)."""
import colorsys
import io
import re
import time
import zipfile

import pymupdf
import pytest
from PIL import Image, ImageDraw

import analyzer
import branding
import portfolio
import portfolio_evidence as ev
import portfolio_exporters as px
import samples
import storage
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


def upload(c, name, data, role="source", ctype=None):
    ctype = ctype or {"png": "image/png", "jpg": "image/jpeg", "pdf": "application/pdf", "csv": "text/csv",
                      "xlsx": samples.XLSX}.get(name.rsplit(".", 1)[-1], "application/octet-stream")
    return c.post("/portfolio/api/files", files={"file": (name, data, ctype)}, data={"role": role})


def build(c, state, outputs=ALL_OUTPUTS, bundles=("pdf", "zip")):
    r = c.post("/portfolio/api/build", json={"state": state, "outputs": list(outputs), "bundles": list(bundles)})
    assert r.status_code == 200, r.text
    return r.json()


def check_pdf(data: bytes, min_pages=1) -> int:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        pages = doc.page_count
        text = "".join(p.get_text() for p in doc)
    assert pages >= min_pages
    assert len(ARABIC.findall(text)) > 50, "the PDF carries Arabic text"
    return pages


def is_colour(hex_: str) -> bool:
    r, g, b = (int(hex_[i:i + 2], 16) / 255 for i in (0, 2, 4))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return s > 0.25 and 0.08 < l < 0.92


def _guest_owner(client):
    return ev.Owner.guest(client.cookies.get("pf_guest"))


# ---------------------------------------------------------------- the page

def test_page_shows_eight_numbered_steps(guest):
    html = guest.get("/portfolio?v=institute").text
    assert [label for _, label in portfolio.STEPS] == ["الملفات الشخصية", "تقسيم الجدول", "توزيع المنهج",
                                                       "معدّ الدروس", "أنشطة الصف", "العروض والاختبارات",
                                                       "حالات الضعف وعلاجها", "المراجعة والتصدير"]
    for n, (_, label) in enumerate(portfolio.STEPS, 1):
        assert f'data-go="{n}"' in html and label in html
        assert f'data-step="{n}"' in html
    assert 'role="progressbar"' in html and 'id="pf-prev"' in html and 'id="pf-next"' in html
    assert "<h1>ملف الإنجاز</h1>" in html and "مسار ملف الإنجاز" not in html
    assert re.search(r'<input type="file"[^>]*multiple[^>]*id="pf-personal-file"', html), "several documents at once"
    for slot in ("schedule", "curriculum", "lesson", "activities"):
        assert f'data-upload="{slot}"' in html, "each tool step takes its own file"


def test_home_lists_the_portfolio_as_tool_01(guest):
    html = guest.get("/").text
    grid = html[html.index('id="toolList"'):html.index("</ol>", html.index('id="toolList"'))]
    first = grid[:grid.index("</li>")]
    assert 'href="/portfolio"' in first and "ملف الإنجاز" in first and ">01<" in first
    numbers = re.findall(r'<span class="idx" aria-hidden="true">(\d\d)</span>', grid)
    assert numbers == [f"{n:02d}" for n in range(1, len(numbers) + 1)] and len(numbers) == 22
    assert "22 أداة" in html


# ---------------------------------------------------------------- the full path

def test_demo_full_path_guest(guest):
    r = guest.post("/portfolio/api/demo")
    assert r.status_code == 200, r.text
    state = r.json()["state"]
    assert state["step"] == len(portfolio.STEPS)
    assert [d["category"] for d in state["personal"]] == ["qualification", "cv", "certificate"]
    assert state["schedule"]["result"]["entries"]
    assert state["curriculum"]["result"]["grid"] and state["curriculum"]["days"], "plan linked to the schedule's days"
    assert state["lesson"]["pack"]["mcq"] and state["activities"]["pack"]["cards"]
    # the linked plan only uses the teacher's days
    days = set(state["curriculum"]["days"])
    for week in state["curriculum"]["result"]["grid"]:
        assert all(not cell for i, cell in enumerate(week) if i not in days)

    out = build(guest, state)
    assert out["guest"] is True
    keys = {o["key"] for o in out["outputs"]}
    assert keys == {f"{k}-pdf" for k in ALL_OUTPUTS} | {"all-pdf", "all-zip"}
    files = {}
    for o in out["outputs"]:
        assert o["size"] > 0 and re.fullmatch(r"\d+(\.\d)? (KB|MB)", o["size_text"]) and o["saved"] is None
        r = guest.get(f"/portfolio/api/build/{out['token']}/{o['key']}")
        assert r.status_code == 200
        files[o["key"]] = r.content
        if o["fmt"] == "pdf":
            assert check_pdf(r.content) == o["pages"]
        # a visitor's copy is deleted once delivered
        assert guest.get(f"/portfolio/api/build/{out['token']}/{o['key']}").status_code == 404

    # the combined file: title page, contents with real page numbers, bookmarks, one page numbering
    with pymupdf.open(stream=files["all-pdf"], filetype="pdf") as doc:
        toc = doc.get_toc()
        titles = [t[1] for t in toc if t[0] == 1]
        assert titles == [*portfolio.CATEGORIES.values(), *[t for k, t in px.SECTIONS if k != "personal"]], \
            "a part for each kind of the teacher's documents first, then the tools' sections"
        n = doc.page_count
        cover, contents = doc[0].get_text(), doc[1].get_text()
        footer = doc[n - 1].get_text()
    assert ARABIC.search(cover) and px.eastern(1) not in cover, "no header or footer on the title page"
    assert _num(toc[0][2], contents)
    assert _num(n, footer) and "ﻣﻠﻒ" in footer, "the page number and «ملف الإنجاز» on the last page"
    with pymupdf.open(stream=files["all-pdf"], filetype="pdf") as doc:
        toc = doc.get_toc()
        parts = [(t, p) for lvl, t, p in toc if lvl == 1]
        assert parts[0][1] == 3, "right after the title page and the contents"
        for (title, page), (_n, nxt) in zip(parts[:3], parts[1:4]):
            assert nxt == page + 2, f"«{title}»: its divider page, then the one-page demo document"
            docs = [t for lvl, t, p in toc if lvl == 2 and page < p < nxt]
            assert len(docs) == 1
        contents = doc[1].get_text()
        assert all(_num(p, contents) for _t, p in parts), "the contents shows where each part starts"
        cert = parts[2][1] + 1
        assert doc[cert - 1].get_images(full=True) or "ﺷﻬﺎﺩﺓ" in doc[cert - 1].get_text() or doc[cert - 1].get_drawings(), \
            "the certificate is drawn on its page"
        assert all(_num(i + 1, doc[i].get_text()) and "ﻣﻠﻒ" in doc[i].get_text() for i in range(1, n)), \
            "the footer on every page, documents too"
    with zipfile.ZipFile(io.BytesIO(files["all-zip"])) as z:
        names = z.namelist()
        assert sorted(names) == sorted(f"{px.FILE_NAMES[k]}.pdf" for k in ALL_OUTPUTS)
        assert all(z.read(n).startswith(b"%PDF") for n in names)


def test_steps_one_by_one_with_uploaded_files(guest):
    """What a teacher does by hand: upload each step's file in that step, then run it."""
    sched = upload(guest, "جدول.xlsx", samples.get("trainer_schedule")[2]).json()["file"]
    book = upload(guest, "فهرس.pdf", samples.get("curriculum_planner")[2]).json()["file"]
    lesson = upload(guest, "درس.pdf", portfolio.demo_lesson_pdf()).json()["file"]
    assert {sched["kind"], book["kind"], lesson["kind"]} == {"sheet", "pdf"}

    r = guest.post("/portfolio/api/run/schedule", json={"file": sched["id"]})
    assert r.status_code == 200, r.text
    entries = r.json()["result"]["entries"]
    teacher = entries[0]["trainer"]
    subject = entries[0]["subject"]
    days = portfolio.teaching_days(entries, teacher, subject)
    assert days

    r = guest.post("/portfolio/api/run/curriculum", json={"file": book["id"], "weeks": 6, "days": days})
    assert r.status_code == 200, r.text
    plan = r.json()["result"]
    assert plan["weeks"] == 6 and len(plan["grid"]) == 6 and plan["days"] == days and "source" not in plan

    r = guest.post("/portfolio/api/run/lesson", json={"file": lesson["id"], "questions": 6, "slides": 4})
    assert r.status_code == 200 and r.json()["pack"]["mcq"]
    r = guest.post("/portfolio/api/run/activities", json={"file": lesson["id"], "mode": "teams"})
    assert r.status_code == 200 and r.json()["pack"]["cards"]
    r = guest.post("/portfolio/api/run/activities", json={"text": samples.LESSON})
    assert r.status_code == 200 and r.json()["pack"]

    assert guest.post("/portfolio/api/run/nothing", json={}).status_code == 404
    r = guest.post("/portfolio/api/run/lesson", json={"file": "0" * 32})
    assert r.status_code == 400 and "الخطوة الأولى" in r.json()["detail"]


def test_distribution_follows_teaching_days():
    titles = [f"الدرس {i}" for i in range(1, 8)]
    grid, overflow = portfolio.distribute_on_days(titles, 4, [0, 3])
    assert overflow == 0 and len(grid) == 4
    flat = [cell for week in grid for i, cell in enumerate(week) if cell]
    assert flat == titles
    assert all(not week[i] for week in grid for i in (1, 2, 4))
    grid, _ = portfolio.distribute_on_days(titles, 2, [1])  # more lessons than days: shared, none lost
    assert sum(len(w[1].split("\n")) for w in grid) == 7
    entries = [{"trainer": "أ", "subject": "علوم", "day": "الأحد"}, {"trainer": "أ", "subject": "علوم", "day": "الأربعاء"},
               {"trainer": "أ", "subject": "رياضيات", "day": "الاثنين"}, {"trainer": "ب", "subject": "علوم", "day": "الخميس"}]
    assert portfolio.teaching_days(entries, "أ", "علوم") == [0, 3]


def test_disabled_tool_step_is_refused(guest):
    settings = storage.load_settings()
    storage.update_settings(disabled_tools=["lesson_builder"])
    try:
        f = upload(guest, "درس.pdf", portfolio.demo_lesson_pdf()).json()["file"]
        r = guest.post("/portfolio/api/run/lesson", json={"file": f["id"]})
        assert r.status_code == 403 and "تخطي" in r.json()["detail"]
    finally:
        storage.update_settings(disabled_tools=settings.get("disabled_tools", []))


def test_preview(guest):
    state = guest.post("/portfolio/api/demo").json()["state"]
    out = build(guest, state, outputs=["schedule"], bundles=["pdf", "zip"])
    r = guest.get(f"/portfolio/api/build/{out['token']}/all-pdf/preview")
    assert r.status_code == 200
    body = r.json()
    assert body["kind"] == "pages" and body["pages"][0]["src"].startswith("data:image/jpeg;base64,")
    assert guest.get(f"/portfolio/api/build/{out['token']}/all-zip/preview").status_code == 404


def test_nothing_to_export(guest):
    r = guest.post("/portfolio/api/build", json={"state": portfolio.blank_state(), "outputs": ALL_OUTPUTS, "bundles": ["pdf"]})
    assert r.status_code == 400 and "خطوة واحدة" in r.json()["detail"]


# ---------------------------------------------------------------- step 1: the teacher's own documents

def _cert_jpg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (1200, 850), (250, 245, 230)).save(buf, "JPEG")
    return buf.getvalue()


def _two_page_pdf() -> bytes:
    doc = pymupdf.open()
    for n in (1, 2):
        doc.new_page().insert_text((72, 72), f"CV page {n}", fontsize=14)
    data = doc.tobytes()
    doc.close()
    return data


def test_personal_documents_are_uploaded_together_and_appended(guest):
    names = [("السيرة الذاتية.pdf", _two_page_pdf()), ("شهادة بكالوريوس.jpg", _cert_jpg()),
             ("دورة التعلم النشط.png", png((900, 600), (20, 120, 110)))]
    docs = []
    for name, data in names:  # the page sends a multi-file drop one file at a time
        r = upload(guest, name, data, role="personal")
        assert r.status_code == 200, r.text
        f = r.json()["file"]
        assert f["role"] == "personal"
        docs.append({**f, "title": name.rsplit(".", 1)[0]})
    assert [d["category"] for d in docs] == ["cv", "qualification", "certificate"]
    docs[2]["category"] = "certificate"
    state = portfolio.blank_state()
    state["personal"] = docs
    out = build(guest, state, outputs=["personal"], bundles=["pdf"])
    single = guest.get(f"/portfolio/api/build/{out['token']}/personal-pdf").content
    combined = guest.get(f"/portfolio/api/build/{out['token']}/all-pdf").content
    with pymupdf.open(stream=single, filetype="pdf") as doc:
        toc = doc.get_toc()
        n = doc.page_count
        first = next(p for lvl, t, p in toc if t == "الملاحق")
        assert n == first - 1 + 4, "2 CV pages + 1 page per picture"
        # kinds in their fixed order, whatever the upload order
        assert [t for lvl, t, p in toc if lvl == 2 and p >= first] == ["المؤهل العلمي", "السيرة الذاتية", "الدورات والشهادات"]
        assert "CV page 1" in doc[first].get_text() and "CV page 2" in doc[first + 1].get_text()
        # one page numbering: the documents' pages carry it on
        assert all(_num(i + 1, doc[i].get_text()) and "ﻣﻠﻒ" in doc[i].get_text() for i in range(first - 1, n))
    with pymupdf.open(stream=combined, filetype="pdf") as doc:
        toc = doc.get_toc()
        parts = [(t, p) for lvl, t, p in toc if lvl == 1]
        assert [t for t, _p in parts] == ["المؤهل العلمي", "السيرة الذاتية", "الدورات والشهادات"]
        cv = dict(parts)["السيرة الذاتية"]
        assert "CV page 1" in doc[cv].get_text() and "CV page 2" in doc[cv + 1].get_text(), "after its divider page"
        assert doc.page_count == 2 + 3 + 4, "title, contents, three dividers, four pages of documents"
    with pymupdf.open(stream=single, filetype="pdf") as doc:
        assert "ﺍﻟﻤﺆﻫﻞ" in doc[0].get_text() or ARABIC.search(doc[0].get_text())


def test_foreign_or_wrong_kind_documents_are_never_read(make_user, guest):
    a, _ = make_user()
    theirs = upload(a, "سيرة.pdf", _two_page_pdf(), role="personal").json()["file"]
    mine_source = upload(guest, "جدول.png", png(), role="source").json()["file"]
    state = portfolio.blank_state()
    state["personal"] = [{**theirs, "category": "cv", "title": "سيرة غيري"},
                         {**mine_source, "category": "cv", "title": "ليست وثيقة"}]
    r = guest.post("/portfolio/api/build", json={"state": state, "outputs": ["personal"], "bundles": []})
    assert r.status_code == 400, "nothing usable: someone else's file and a non-personal file are both dropped"
    assert portfolio.personal(state["personal"], _guest_owner(guest)) == []


def test_personal_document_limit_and_guess():
    assert portfolio.guess_category("CV-2025.pdf") == "cv"
    assert portfolio.guess_category("ماجستير المناهج.pdf") == "qualification"
    assert portfolio.guess_category("صورة.jpg") == "certificate"
    many = [{"id": f"{i:032x}", "name": f"{i}.pdf", "category": "cv"} for i in range(portfolio.MAX_PERSONAL + 5)]
    assert len(portfolio.personal(many)) == portfolio.MAX_PERSONAL


# ---------------------------------------------------------------- identity colours (from the profile's logo)

def test_signed_in_build_uses_profile_logo_and_is_saved_in_my_files(make_user):
    c, user = make_user()
    r = c.post("/profile/logo", files={"file": ("logo.png", colored_logo(), "image/png")})
    assert r.status_code == 200, r.text
    logo = c.get("/profile/logo").content
    pal = px.brand(logo, "", "", "").palette
    assert pal.from_logo and is_colour(pal.primary) and is_colour(pal.secondary)
    assert branding.contrast(pal.primary, "FFFFFF") >= 4.5

    state = c.post("/portfolio/api/demo").json()["state"]
    out = build(c, state)
    assert out["guest"] is False
    pdfs = [o for o in out["outputs"] if o["fmt"] == "pdf"]
    assert all(o["saved"] for o in pdfs)
    mine = c.get("/profile/files").json()["files"]
    assert len(mine) == len(pdfs) and {f["fmt"] for f in mine} == {"pdf"}
    # a signed-in user's copy stays downloadable (it is also in «ملفاتي»)
    for _ in range(2):
        r = c.get(f"/portfolio/api/build/{out['token']}/all-pdf")
        assert r.status_code == 200
    with pymupdf.open(stream=r.content, filetype="pdf") as doc:
        cover = doc[0].get_text()
        assert doc[0].get_images(), "the logo is on the title page"
    assert branding.ar(user["full_name"]) in cover or "ﻣﻌﻠﻢ" in cover


def _num(n, text: str) -> bool:
    """A page number in the design's digits (٢٦); text extraction may give a right-to-left run of them reversed."""
    e = px.eastern(n)
    return e in text or e[::-1] in text


def test_no_logo_uses_the_designs_colours():
    assert px.brand(None, "", "", "").palette == px.DESIGN


@pytest.mark.parametrize("img", [
    png((200, 200), (255, 255, 255)), png((200, 200), (0, 0, 0)), png((200, 200), (128, 128, 128)),
    png((200, 200), (0, 0, 0, 0), "RGBA"), b"not an image",
])
def test_logo_without_clear_colour_falls_back(img):
    """A black, white or grey logo gets neutral greys (the platform's green would not match it); an unreadable
    file gets the platform's colours."""
    want = px.DESIGN if img == b"not an image" else px.NEUTRAL
    assert px.brand(img, "", "", "").palette == want


def _demo_state(c):
    r = c.post("/portfolio/api/demo")
    assert r.status_code == 200, r.text
    return r.json()["state"]


def _primary_in(pdf: bytes, hex_: str) -> bool:
    """The colour is used for real on the contents page (the table header band)."""
    want = tuple(int(hex_[i:i + 2], 16) / 255 for i in (0, 2, 4))
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        fills = [d.get("fill") for d in doc[1].get_drawings() if d.get("fill")]
    return any(all(abs(a - b) < 0.01 for a, b in zip(f, want)) for f in fills)


def test_a_logo_uploaded_for_the_portfolio_gives_its_colours_and_sits_top_left(guest):
    state = _demo_state(guest)
    r = upload(guest, "شعار.png", colored_logo(), role="logo")
    assert r.status_code == 200, r.text
    f = r.json()["file"]
    assert f["role"] == "logo" and f["colors"]["source"] == "logo"
    state["logo"] = {"id": f["id"], "name": f["name"], "colors": f["colors"]}
    out = build(guest, state, outputs=[], bundles=["pdf"])
    pdf = guest.get(f"/portfolio/api/build/{out['token']}/all-pdf").content
    assert _primary_in(pdf, f["colors"]["primary"]), "the file takes the logo's colours"
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        w = doc[0].rect.width
        for page in (doc[0], doc[1], doc[doc.page_count - 1]):  # the title page, the contents, a tool's page
            boxes = [page.get_image_rects(x[0])[0] for x in page.get_images()]
            assert any(b.x0 < w / 3 and b.y0 < 120 for b in boxes), "the logo at the top left"


def test_a_grey_logo_gets_grey_colours(guest):
    f = upload(guest, "شعار.png", png((300, 200), (40, 40, 40)), role="logo").json()["file"]
    assert f["colors"]["source"] == "neutral" and f["colors"]["primary"] == px.NEUTRAL.primary


def test_someone_elses_logo_or_another_kind_is_never_used(make_user, guest):
    a, _ = make_user()
    theirs = upload(a, "شعار.png", colored_logo(), role="logo").json()["file"]
    mine_doc = upload(guest, "شهادة.png", colored_logo(), role="personal").json()["file"]
    for fid in (theirs["id"], mine_doc["id"], "../../etc/passwd", 7):
        state = _demo_state(guest)
        state["logo"] = {"id": fid}
        out = build(guest, state, outputs=[], bundles=["pdf"])
        pdf = guest.get(f"/portfolio/api/build/{out['token']}/all-pdf").content
        assert _primary_in(pdf, px.DESIGN.primary), "no logo read: the design's colours"
    assert upload(guest, "شعار.pdf", _two_page_pdf(), role="logo").status_code == 400


def test_mixed_text_reads_in_order():
    """Arabic + numbers + English in one line keeps the numbers and the Latin words intact."""
    shaped = branding.ar("الفصل الأول 1447هـ مع Excel")
    assert "1447" in shaped and "Excel" in shaped


# ---------------------------------------------------------------- uploads: refused formats, sizes, traversal

@pytest.mark.parametrize("name,data,ctype,role", [
    ("virus.exe", b"MZ" + b"\x00" * 100, "application/octet-stream", "source"),       # extension not allowed
    ("page.html", b"<html></html>", "text/html", "source"),
    ("fake.png", b"%PDF-1.4 not a png", "image/png", "source"),                       # magic bytes do not match
    ("photo.png", png(), "application/pdf", "source"),                                 # declared type does not match
    ("broken.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 200, "image/png", "source"),      # not decodable
    ("doc.pdf", b"%PDF-1.4\n%garbage", "application/pdf", "source"),                 # unreadable PDF
    ("sheet.xlsx", b"PK\x03\x04garbage", "application/octet-stream", "source"),       # not a real workbook
    ("x.png", png(), "image/png", "nonsense"),                                         # role not offered here
    ("x.png", png(), "image/png", "deck"),                                             # presentations: PDF only
    ("table.xlsx", samples.get("trainer_schedule")[2], samples.XLSX, "personal"),      # not a personal document
])
def test_refused_uploads(guest, name, data, ctype, role):
    r = upload(guest, name, data, role=role, ctype=ctype)
    assert r.status_code == 400, (name, r.status_code, r.text)


def test_too_large_and_decompression_bomb(guest):
    big = b"\x89PNG\r\n\x1a\n" + b"\x00" * (ev.MAX_BYTES["image"] + 10)
    assert upload(guest, "big.png", big).status_code in (400, 413)
    img = Image.new("1", (12000, 12000))  # a tiny file that declares a huge picture
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    assert len(buf.getvalue()) < 2 * 1024 * 1024
    r = upload(guest, "bomb.png", buf.getvalue())
    assert r.status_code == 400 and "كبيرة" in r.json()["detail"]
    r = guest.post("/portfolio/api/files", content=b"x" * 10, headers={"Content-Length": str(200 * 1024 * 1024),
                                                                       "Content-Type": "multipart/form-data; boundary=x"})
    assert r.status_code == 413


def test_file_count_limit(guest, monkeypatch):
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
    with Image.open(path) as img:  # decoded and re-encoded: the original bytes (and EXIF) are gone
        assert img.format == "JPEG"


@pytest.mark.parametrize("fid", ["../../platform.db", "..%2F..%2Fplatform.db", "%2e%2e%2fsettings.json",
                                 "0" * 31 + "/", "A" * 32, "0" * 32 + ".png"])
def test_path_traversal_is_refused(guest, fid):
    assert guest.get(f"/portfolio/api/files/{fid}").status_code == 404
    assert guest.delete(f"/portfolio/api/files/{fid}").status_code in (404, 405)
    assert ev.path_for(_guest_owner(guest), fid) is None
    assert portfolio.build_output(_guest_owner(guest), "../" + "0" * 29, "all-pdf") is None
    assert portfolio.build_output(_guest_owner(guest), "0" * 32, "../../x-pdf") is None


def test_symlink_is_not_followed(make_user, tmp_path):
    c, user = make_user()
    f = upload(c, "a.png", png()).json()["file"]
    real = ev.path_for(ev.Owner.user(user["id"]), f["id"])
    secret = tmp_path / "secret.txt"
    secret.write_text("secret")
    real.unlink()
    real.symlink_to(secret)
    assert c.get(f"/portfolio/api/files/{f['id']}").status_code == 404


# ---------------------------------------------------------------- IDOR

def test_other_users_cannot_reach_files_or_builds(make_user, guest):
    a, _ua = make_user()
    b, _ub = make_user()
    f = upload(a, "درس.pdf", portfolio.demo_lesson_pdf()).json()["file"]
    state = a.post("/portfolio/api/demo").json()["state"]
    out = build(a, state, outputs=["schedule"], bundles=[])
    for other in (b, guest):
        assert other.get(f"/portfolio/api/files/{f['id']}").status_code == 404
        assert other.delete(f"/portfolio/api/files/{f['id']}").status_code == 404
        assert other.get(f"/portfolio/api/build/{out['token']}/schedule-pdf").status_code == 404
        assert other.get(f"/portfolio/api/build/{out['token']}/schedule-pdf/preview").status_code == 404
        # running a step on someone else's file reads as missing
        r = other.post("/portfolio/api/run/lesson", json={"file": f["id"]})
        assert r.status_code == 400 and "الخطوة الأولى" in r.json()["detail"]
    # the owner still has everything
    assert a.get(f"/portfolio/api/files/{f['id']}").status_code == 200
    assert a.get(f"/portfolio/api/build/{out['token']}/schedule-pdf").status_code == 200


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
    assert guest.post("/portfolio/api/run/schedule", json={}).status_code == 403
    assert guest.post("/portfolio/api/build", json={"state": {}}).status_code == 403


# ---------------------------------------------------------------- temporary files

def test_temp_files_are_cleaned(guest):
    owner = _guest_owner(guest)
    f = upload(guest, "a.png", png()).json()["file"]
    assert ev.path_for(owner, f["id"]).is_file()
    state = guest.post("/portfolio/api/demo").json()["state"]
    out = build(guest, state, outputs=["schedule"], bundles=[])
    assert len(list(portfolio.BUILD_DIR.glob(out["token"] + ".*"))) == 2  # json and the pdf
    guest.get(f"/portfolio/api/build/{out['token']}/schedule-pdf")       # delivered to a visitor: removed
    assert not (portfolio.BUILD_DIR / f"{out['token']}.schedule-pdf.pdf").exists()
    later = time.time() + max(ev.GUEST_TTL, portfolio.BUILD_TTL) + 60
    tempfiles.sweep(ev.GUEST_CACHE, now=later)
    tempfiles.sweep(portfolio.BUILD_CACHE, now=later)
    assert ev.path_for(owner, f["id"]) is None
    assert not list(portfolio.BUILD_DIR.glob(out["token"] + ".*"))
    assert not list(ev.GUEST_DIR.glob(owner.key + "_*"))
    assert {"portfolio", "portfolio_builds"} <= set(tempfiles._caches)


def test_deleting_an_account_removes_its_files(make_user):
    c, user = make_user()
    upload(c, "a.png", png())
    folder = ev.PORTFOLIO_DIR / f"u{user['id']}"
    assert any(folder.iterdir())
    ev.remove_user_dir(user["id"])
    assert not folder.exists()


def test_schedule_conflicts_are_not_noted_in_the_portfolio():
    """A teacher's clash in the original schedule is the schedule tool's business, not the portfolio's."""
    from tools import REGISTRY
    entries = [{"trainer": "أ. سالم", "day": "الأحد", "time_slot": "08:00 - 09:00", "subject": "علوم", "level": "أول",
                "room": "1"},
               {"trainer": "أ. سالم", "day": "الأحد", "time_slot": "08:00 - 09:00", "subject": "رياضيات", "level": "ثاني",
                "room": "2"}]
    assert analyzer.conflicts(analyzer.sanitize(entries)), "the sample really has a clash"
    state = portfolio.blank_state()
    state["schedule"] = {"result": {"entries": entries, "slots": ["08:00 - 09:00"]}, "trainer": "أ. سالم", "subject": "علوم"}
    sec = px.section_schedule(state)
    assert sec.blocks and not any("تعارض" in str(b) or "تنبيهات" in str(b) for b in sec.blocks)
    pdf, _ = px.render_pdf(px.package("schedule", {"schedule": sec}, {}, px.brand(None, "", "", "")))
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        assert branding.ar("تعارض") not in "".join(p.get_text() for p in doc)
    res = REGISTRY["trainer_schedule"].export({"entries": entries}, "pdf", None)
    assert res.summary["warnings"], "the schedule tool on its own still warns about it"


def _uses(page, hex_: str) -> bool:
    want = tuple(int(hex_[i:i + 2], 16) / 255 for i in (0, 2, 4))
    near = lambda c: c and all(abs(a - b) < 0.01 for a, b in zip(c, want))  # noqa: E731
    return any(near(d.get("fill")) or near(d.get("color")) for d in page.get_drawings())


def test_picked_colours_run_through_every_page(guest):
    """Colours picked with the eyedropper win over the logo's, on every page, the teacher's own documents too."""
    r = guest.post("/portfolio/api/colors", json={"primary": "#7a1f5c", "secondary": "#d98e04"})
    assert r.status_code == 200 and r.json()["source"] == "custom" and r.json()["primary"] == "7A1F5C"
    pale = guest.post("/portfolio/api/colors", json={"primary": "#fff7a0"}).json()["primary"]
    assert branding.contrast(pale, "FFFFFF") >= 4.5, "a pale pick is darkened so white text stays readable"
    assert guest.post("/portfolio/api/colors", json={"primary": "red; }"}).status_code == 400
    state = _demo_state(guest)
    state["colors"] = {"primary": "#7a1f5c", "secondary": "#d98e04"}
    out = build(guest, state, outputs=[], bundles=["pdf"])
    pdf = guest.get(f"/portfolio/api/build/{out['token']}/all-pdf").content
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        assert all(_uses(page, "7A1F5C") for page in doc), "the identity colour on every page"


def test_bad_picked_colours_are_ignored(guest):
    state = _demo_state(guest)
    state["colors"] = {"primary": "javascript:alert(1)", "secondary": 5}
    out = build(guest, state, outputs=[], bundles=["pdf"])
    pdf = guest.get(f"/portfolio/api/build/{out['token']}/all-pdf").content
    assert _primary_in(pdf, px.DESIGN.primary)


def test_a_visitor_who_signs_in_keeps_the_documents(guest):
    """Uploaded as a visitor, then signed in: the same ids now belong to the account and reach the file."""
    import db
    from conftest import PASSWORD
    doc = upload(guest, "السيرة الذاتية.pdf", _two_page_pdf(), role="personal").json()["file"]
    name = "visitor_then_teacher"
    db.create_user(name, PASSWORD, "أ. معلم")
    assert guest.post("/auth/login", json={"username": name, "password": PASSWORD}).status_code == 200
    page = guest.get("/portfolio?v=institute")
    guest.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', page.text).group(1)
    assert guest.post("/portfolio/api/files/check", json={"ids": [doc["id"]]}).json()["missing"] == []
    state = portfolio.blank_state()
    state["personal"] = [{**doc, "category": "cv", "title": "سيرتي"}]
    out = build(guest, state, outputs=[], bundles=["pdf"])
    assert not out["warnings"] or not any("لم يُضمَّن" in w for w in out["warnings"])
    pdf = guest.get(f"/portfolio/api/build/{out['token']}/all-pdf").content
    with pymupdf.open(stream=pdf, filetype="pdf") as d:
        assert "CV page 1" in "".join(p.get_text() for p in d)


def test_a_document_no_longer_on_the_server_is_reported_not_dropped_silently(guest):
    doc = upload(guest, "شهادة.pdf", _two_page_pdf(), role="personal").json()["file"]
    gone = upload(guest, "السيرة الذاتية.pdf", _two_page_pdf(), role="personal").json()["file"]
    assert guest.delete(f"/portfolio/api/files/{gone['id']}").status_code == 200  # as if it had expired
    assert guest.post("/portfolio/api/files/check", json={"ids": [doc["id"], gone["id"]]}).json()["missing"] == [gone["id"]]
    state = portfolio.blank_state()
    state["personal"] = [{**doc, "category": "certificate", "title": "شهادتي"},
                         {**gone, "category": "cv", "title": "سيرتي الذاتية"}]
    out = build(guest, state, outputs=[], bundles=["pdf"])
    assert any("سيرتي الذاتية" in w and "الخطوة 1" in w for w in out["warnings"])


def test_colours_picked_in_the_profile_go_into_every_file(make_user):
    """The eyedropper on the profile page: the picked colours are kept with the profile logo, every tool's export
    and the portfolio take them, and a new logo starts again from its own colours."""
    import db
    import main
    c, user = make_user()
    assert c.post("/profile/colors", json={"primary": "#7a1f5c"}).status_code == 400, "no logo yet"
    assert c.post("/profile/logo", files={"file": ("logo.png", colored_logo(), "image/png")}).status_code == 200
    assert c.post("/profile/colors", json={"primary": "nope"}).status_code == 400
    r = c.post("/profile/colors", json={"primary": "#7a1f5c", "secondary": "#d98e04"})
    assert r.status_code == 200 and r.json()["chosen"] and r.json()["primary"] == "7A1F5C"
    assert 'data-chosen="1"' in c.get("/profile").text

    fresh = db.get_user(user["id"])
    me = {"has_logo": True, "logo_file": fresh["logo_file"], "brand_colors": db.brand_colors(fresh)}
    logo = main._profile_logo(me)
    assert branding.logo_palette(logo, branding.DEFAULT_PALETTE).primary == "7A1F5C", "every tool's PDF palette"
    assert px.palette_json(logo)["source"] == "profile"

    state = c.post("/portfolio/api/demo").json()["state"]
    out = build(c, state, outputs=[], bundles=["pdf"])
    pdf = c.get(f"/portfolio/api/build/{out['token']}/all-pdf").content
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        assert all(_uses(page, "7A1F5C") for page in doc)

    assert c.delete("/profile/colors").json()["chosen"] is False
    c.post("/profile/colors", json={"primary": "#7a1f5c"})
    assert c.post("/profile/logo", files={"file": ("logo.png", colored_logo(), "image/png")}).status_code == 200
    assert db.brand_colors(db.get_user(user["id"])) is None, "a new logo: its own colours again"


def test_the_whole_portfolio_as_an_editable_word_file(guest):
    """The Word file: the same parts in the same order, its colours in the theme (Accent 1 and 2, so Word's
    Design > Colors recolours everything), real text for the tools, the teacher's documents as page pictures."""
    state = _demo_state(guest)
    state["colors"] = {"primary": "#7a1f5c", "secondary": "#d98e04"}
    out = build(guest, state, outputs=[], bundles=["pdf", "docx", "zip"])
    word = next(o for o in out["outputs"] if o["key"] == "all-docx")
    assert word["fmt"] == "docx" and word["name"].endswith(".docx")
    data = guest.get(f"/portfolio/api/build/{out['token']}/all-docx")
    assert data.status_code == 200 and data.headers["content-type"].startswith(px.MEDIA["docx"])
    assert guest.get(f"/portfolio/api/build/{out['token']}/all-docx/preview").status_code == 404, "no preview for Word"
    with zipfile.ZipFile(io.BytesIO(data.content)) as z:
        body = z.read("word/document.xml").decode()
        theme = z.read("word/theme/theme1.xml").decode()
        settings = z.read("word/settings.xml").decode()
        pictures = [n for n in z.namelist() if n.startswith("word/media/")]
    text = "".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", body))
    order = [*portfolio.CATEGORIES.values(), *[t for k, t in px.SECTIONS if k != "personal"]]
    places = [text.find(t, text.find("ترتيب صفحات الملف") + 1) for t in order]
    assert all(p > 0 for p in places)
    assert re.search(r'<a:accent1>\s*<a:srgbClr val="7A1F5C"', theme), "the picked colour is the theme's Accent 1"
    assert 'w:themeColor="accent1"' in body and 'w:themeFill="accent1"' in body and 'w:themeColor="accent2"' in body
    assert body.count("PAGEREF part") == len(order) and 'w:updateFields w:val="true"' in settings
    assert "<w:bidi/>" in body and "<w:bidiVisual/>" in body, "right to left, tables too"
    assert len(pictures) >= 3, "the teacher's documents as pictures of their pages"
    assert "دورة الماء" in text, "the tools' content is text that can be edited"
    zipped = guest.get(f"/portfolio/api/build/{out['token']}/all-zip").content
    with zipfile.ZipFile(io.BytesIO(zipped)) as z:
        assert all(n.endswith(".pdf") for n in z.namelist())


# ---------------------------------------------------------------- steps 6 and 7: presentations, weaknesses

def _deck(pages: int, label: str = "Deck") -> bytes:
    with pymupdf.open() as doc:
        for i in range(pages):
            doc.new_page(width=842, height=595).insert_text((72, 120), f"{label} slide {i + 1}", fontsize=30)
        return doc.tobytes()


def test_only_the_first_page_of_each_presentation_is_kept_and_placed_in_order(guest):
    decks = []
    for name, pages in (("الكسور.pdf", 30), ("القواسم.pdf", 2)):
        r = upload(guest, name, _deck(pages, name[:3] == "الك" and "Fractions" or "Factors"), role="deck")
        assert r.status_code == 200, r.text
        f = r.json()["file"]
        assert f["role"] == "deck" and f["ext"] == "pdf"
        meta, data = ev.read(_guest_owner(guest), f["id"])
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            assert doc.page_count == 1, "only the first page is stored"
            assert "slide 1" in doc[0].get_text()
        decks.append({**f, "title": name[:-4]})
    assert upload(guest, "notes.png", png(), role="deck").status_code == 400, "PDF only"
    state = portfolio.blank_state()
    state["decks"] = decks[::-1]  # the teacher's order
    out = build(guest, state, outputs=["decks"], bundles=["pdf", "docx"])
    combined = guest.get(f"/portfolio/api/build/{out['token']}/all-pdf").content
    with pymupdf.open(stream=combined, filetype="pdf") as doc:
        toc = doc.get_toc()
        assert [t for lvl, t, p in toc if lvl == 2] == ["القواسم", "الكسور"]
        pages = {t: p for lvl, t, p in toc if lvl == 2}
        assert "Factors slide 1" in doc[pages["القواسم"] - 1].get_text()
        assert "Fractions slide 1" in doc[pages["الكسور"] - 1].get_text()
        assert "slide 2" not in "".join(p.get_text() for p in doc)
        assert doc.page_count == 2 + 1 + 2, "title, contents, divider, one page per lesson"
    docx = guest.get(f"/portfolio/api/build/{out['token']}/all-docx").content
    with zipfile.ZipFile(io.BytesIO(docx)) as z:
        assert len([n for n in z.namelist() if n.startswith("word/media/")]) == 2


def test_weaknesses_and_their_remedies_as_a_table_with_evidence(guest):
    r = upload(guest, "ورقة علاجية.png", png((800, 1000), (240, 240, 230)), role="evidence")
    assert r.status_code == 200, r.text
    evidence = r.json()["file"]
    state = portfolio.blank_state()
    state["remedial"] = {"cases": [
        {"student": "خالد", "grade": "الخامس", "subject": "الرياضيات", "weakness": "جمع الكسور العشرية",
         "cause": "القيمة المنزلية", "remedies": ["دروس تقوية", "علاج مخترع"], "other": "بطاقات يومية",
         "period": "أسبوعان", "result": "تحسّن"},
        {"student": "سعد", "weakness": "القسمة الطويلة", "result": "قيد المتابعة"},
        {"student": "", "weakness": ""},  # an empty row is left out
        {"student": "x" * 500, "result": "نتيجة مخترعة"},
    ], "evidence": [{**evidence, "title": "ورقة عمل علاجية"}]}
    clean = portfolio.remedial(state["remedial"], _guest_owner(guest))
    assert len(clean["cases"]) == 3
    assert clean["cases"][0]["remedies"] == ["دروس تقوية"], "only remedies from the list (plus the free one)"
    assert len(clean["cases"][2]["student"]) == 120 and clean["cases"][2]["result"] == ""
    out = build(guest, state, outputs=["remedial"], bundles=["pdf", "docx"])
    single = guest.get(f"/portfolio/api/build/{out['token']}/remedial-pdf").content
    with pymupdf.open(stream=single, filetype="pdf") as doc:
        text = "".join(p.get_text() for p in doc)
        assert any(t == "شواهد العلاج" for lvl, t, p in doc.get_toc())
        assert doc.page_count == 2, "the table, then the evidence"
    for word in ("ﺧﺎﻟﺪ", "ﺳﻌﺪ", "ﺃﺳﺒﻮﻋﺎﻥ"):
        assert word in text or word.replace("ﺃ", "ﺍ") in text
    assert out["warnings"] == []


def test_a_presentation_or_evidence_no_longer_on_the_server_is_reported(guest):
    state = portfolio.blank_state()
    state["decks"] = [{"id": "0" * 32, "name": "درس.pdf", "title": "درس قديم"}]
    state["remedial"] = {"cases": [{"student": "خالد", "weakness": "القراءة"}],
                         "evidence": [{"id": "1" * 32, "name": "ورقة.pdf", "title": "ورقة قديمة"}]}
    out = build(guest, state, outputs=["remedial"], bundles=["pdf"])
    text = " ".join(out["warnings"])
    assert "«درس قديم»" in text and "الخطوة 6" in text
    assert "«ورقة قديمة»" in text and "الخطوة 7" in text


def test_exams_go_in_whole_mixed_with_the_presentations_in_the_teachers_order(guest):
    deck = upload(guest, "الكسور.pdf", _deck(5, "Fractions"), role="deck").json()["file"]
    r = upload(guest, "اختبار نهائي.pdf", _deck(3, "Final exam"), role="exam")
    assert r.status_code == 200, r.text
    exam = r.json()["file"]
    meta, data = ev.read(_guest_owner(guest), exam["id"])
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        assert doc.page_count == 3, "an exam is kept whole"
    state = portfolio.blank_state()
    state["decks"] = [{**exam, "title": "الاختبار النهائي", "kind": "final"}, {**deck, "title": "الكسور", "kind": "deck"},
                      {**exam, "title": "مكرر"}]  # the same file twice: kept once
    assert [d["kind"] for d in portfolio.decks(state["decks"], _guest_owner(guest))] == ["final", "deck"]
    out = build(guest, state, outputs=["decks"], bundles=["pdf"])
    combined = guest.get(f"/portfolio/api/build/{out['token']}/all-pdf").content
    with pymupdf.open(stream=combined, filetype="pdf") as doc:
        toc = doc.get_toc()
        assert [t for lvl, t, p in toc if lvl == 2] == ["الاختبار النهائي", "الكسور"], "the teacher's order"
        first = dict((t, p) for lvl, t, p in toc if lvl == 2)
        assert "Final exam slide 3" in doc[first["الاختبار النهائي"] + 1].get_text()
        assert "Fractions slide 1" in doc[first["الكسور"] - 1].get_text()
        assert doc.page_count == 2 + 1 + 3 + 1
    single = guest.get(f"/portfolio/api/build/{out['token']}/decks-pdf").content
    with pymupdf.open(stream=single, filetype="pdf") as doc:
        assert doc.page_count >= 1 + 3 + 1


def test_the_cover_of_the_design_shows_what_the_teacher_wrote(guest):
    """«النموذج 1»: the cover's details from the export step, the motto at the foot, Tajawal throughout, the
    sections opening with their band (number in the design's digits) on the same page as their content."""
    state = _demo_state(guest)
    state["cover"] = {"name": "سالم الحربي", "specialty": "العلوم", "school": "", "stage": "المتوسطة",
                      "office": "إدارة تعليم المدينة", "year": "1448هـ", "motto": "<b>رسالة</b>" * 40}
    out = build(guest, state, outputs=[], bundles=["pdf"])
    pdf = guest.get(f"/portfolio/api/build/{out['token']}/all-pdf").content
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        cover = doc[0].get_text()
        for word in ("ﺍﻟﻌﻠﻮﻡ", "ﺍﻟﻤﺘﻮﺳﻄﺔ", "1448", "ﺍﻟﺤﺮﺑﻲ", "ﺍﻟﺘﺨﺼﺺ"):
            assert word in cover, word
        assert "ﺍﻟﻤﺪﺭﺳﺔ" not in cover, "an empty detail is left out (a visitor has no profile to fill it)"
        assert "b>" in cover and len(cover) < 900, "the motto drawn as plain text, cut to fit"
        fonts = {f[3] for p in doc for f in p.get_fonts()}
        assert any("Tajawal" in f for f in fonts)
        toc = doc.get_toc()
        first = next(p for lvl, t, p in toc if lvl == 1 and t == "الجدول الدراسي")
        page = doc[first - 1].get_text()
        assert "ﺍﻟﻘﺴﻢ" in page and "ﺍﻟﺨﻤﻴﺲ" in page, "the band and the schedule itself on one page"
    assert px._cover({"full_name": "أ. مها", "organization": "مدرسة النور"}, {})["school"] == "مدرسة النور"
