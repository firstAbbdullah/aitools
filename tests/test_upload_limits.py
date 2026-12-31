"""Upload limits: the PDF splitter takes large files (written to disk in chunks, never read whole into memory);
the other tools keep the platform's limit; a logo may be up to 5 MB."""
import io
import re

import pymupdf
from PIL import Image

import main
import pdf_splitter
from conftest import browser


def _pdf(pages: int, noise_kb: int = 0) -> bytes:
    """A PDF of `pages` pages; with noise_kb, each page carries an image that does not compress (a large file)."""
    import os
    doc = pymupdf.open()
    for n in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"page {n + 1}", fontsize=20)
        if noise_kb:
            side = int((noise_kb * 1024 / 3) ** 0.5)
            img = Image.frombytes("RGB", (side, side), os.urandom(side * side * 3))
            buf = io.BytesIO()
            img.save(buf, "PNG", compress_level=0)
            page.insert_image(pymupdf.Rect(72, 100, 500, 500), stream=buf.getvalue())
    data = doc.tobytes()
    doc.close()
    return data


def _home_client():
    c = browser()
    page = c.get("/")
    c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', page.text).group(1)
    return c


def test_the_splitter_takes_a_file_larger_than_the_platform_limit():
    assert pdf_splitter.MAX_MB == 300 and pdf_splitter.MAX_PAGES == 1000
    assert main.REGISTRY["pdf_splitter"].max_mb == 300
    data = _pdf(30, noise_kb=900)  # ~27 MB: above the 20 MB that the tools took before
    assert len(data) > 20 * 1024 * 1024
    c = _home_client()
    r = c.post("/tools/pdf_splitter/process", files={"files": ("big.pdf", data, "application/pdf")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pages"] == 30 and body["size"] == len(data)
    assert not list(pdf_splitter.CACHE_DIR.glob(".upload-*")), "the upload was taken over, nothing left behind"
    r = c.post("/tools/pdf_splitter/action/prepare", json={"token": body["token"], "mode": "merge", "pages": [1, 2, 30]})
    assert r.status_code == 200, r.text
    assert r.json()["outputs"][0]["count"] == 3


def test_other_tools_keep_their_limit_and_the_splitter_its_own():
    c = _home_client()
    big = b"%PDF-1.4\n" + b"0" * (main.MAX_FILE_MB * 1024 * 1024 + 10)
    r = c.post("/tools/lesson_builder/process", files={"files": ("big.pdf", big, "application/pdf")})
    assert r.status_code in (400, 413) and str(main.MAX_FILE_MB) in r.text
    tool = main.REGISTRY["pdf_splitter"]
    old = tool.max_mb
    try:
        tool.max_mb = 1
        r = c.post("/tools/pdf_splitter/process", files={"files": ("x.pdf", _pdf(2, noise_kb=900), "application/pdf")})
        assert r.status_code in (400, 413)
        r = c.post("/tools/pdf_splitter/process", files={"files": ("x.pdf", b"not a pdf at all", "application/pdf")})
        assert r.status_code == 400
        assert not list(pdf_splitter.CACHE_DIR.glob(".upload-*")), "a refused upload is removed"
    finally:
        tool.max_mb = old


def test_a_logo_up_to_5_mb(make_user):
    import os
    c, _ = make_user()
    side = 1250  # ~4.5 MB of noise as an uncompressed PNG
    img = Image.frombytes("RGB", (side, side), os.urandom(side * side * 3))
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=0)
    data = buf.getvalue()
    assert 2 * 1024 * 1024 < len(data) < 5 * 1024 * 1024
    r = c.post("/profile/logo", files={"file": ("logo.png", data, "image/png")})
    assert r.status_code == 200, r.text
    side = 1400  # ~5.6 MB: refused
    img = Image.frombytes("RGB", (side, side), os.urandom(side * side * 3))
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=0)
    r = c.post("/profile/logo", files={"file": ("logo.png", buf.getvalue(), "image/png")})
    assert r.status_code in (400, 413)


def test_a_file_above_the_old_20_mb_is_taken_by_the_lesson_tools_but_not_by_the_sheet_cleaner():
    assert main.MAX_FILE_MB == 50 and main.MAX_IMAGE_MB == 20
    c = _home_client()
    data = _pdf(30, noise_kb=900)  # ~27 MB of pictures: read, but it has no text
    assert len(data) > 20 * 1024 * 1024
    for tool in ("lesson_builder", "curriculum_planner", "class_activities"):
        r = c.post(f"/tools/{tool}/process", files={"files": ("big.pdf", data, "application/pdf")})
        assert r.status_code not in (400, 413) or "ميجابايت" not in r.text, (tool, r.text)
    assert main.REGISTRY["data_cleaner"].max_mb == 20 and main.REGISTRY["trainer_schedule"].max_mb == 20
    sheet = b"a,b\n" + b"1,2\n" * (11 * 1024 * 1024)  # ~44 MB
    r = c.post("/tools/data_cleaner/process", files={"files": ("big.csv", sheet, "text/csv")})
    assert r.status_code in (400, 413)  # the body is over the tool's own 20 MB before it is read
