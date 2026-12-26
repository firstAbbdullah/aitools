"""The PDF toolbox: merge, compress, page numbers and watermark, pages to pictures, Office to PDF, tables to
Excel; plus the storage report on the admin page and the download guard."""
import io
import re
import zipfile
from pathlib import Path

import openpyxl
import pymupdf
import pytest
from openpyxl import Workbook
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

import doc_convert
import storage_health
from conftest import browser

ROOT = Path(__file__).resolve().parent.parent


def _client():
    c = browser()
    page = c.get("/")
    c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', page.text).group(1)
    return c


def _pdf(pages: int, label: str = "page") -> bytes:
    d = pymupdf.open()
    for i in range(pages):
        d.new_page().insert_text((72, 72), f"{label} {i + 1}")
    return d.tobytes()


def _picture_pdf() -> bytes:
    """A page holding one large photo-like picture: something the compressor can shrink."""
    from PIL import Image
    import random
    random.seed(4)
    img = Image.new("RGB", (1800, 1800))
    img.putdata([(random.randrange(256), (x * 7) % 256, 120) for x in range(1800 * 1800)])
    buf = io.BytesIO()
    img.save(buf, "PNG")
    d = pymupdf.open()
    d.new_page().insert_image(pymupdf.Rect(36, 36, 559, 559), stream=buf.getvalue())
    return d.tobytes()


def _arabic_table_pdf() -> bytes:
    import branding
    branding.register_fonts()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    rows = [["الاسم", "الدرجة"], ["سارة", "95"], ["محمد", "88"]]
    x0, y0, w, h = 150, 700, 150, 30
    for r, row in enumerate(rows):
        for k, text in enumerate(row):
            x = x0 + (1 - k) * w  # first column on the right, as Arabic tables are drawn
            y = y0 - r * h
            c.rect(x, y, w, h)
            c.setFont("Amiri", 12)
            c.drawRightString(x + w - 8, y + 10, branding.ar(text))
    c.save()
    return buf.getvalue()


def _process(c, tool, files, **fields):
    r = c.post(f"/tools/{tool}/process", files=[("files", f) for f in files], data=fields)
    assert r.status_code == 200, r.text
    return r.json()


def test_pdfs_merge_in_the_chosen_order_with_a_bookmark_for_each():
    c = _client()
    body = _process(c, "pdf_merge", [("ب.pdf", _pdf(2, "second")), ("أ.pdf", _pdf(3, "first"))], title="الملف الكامل")
    assert body["outputs"][0]["pages"] == 5
    pdf = c.post("/tools/pdf_merge/export/pdf", json={"token": body["token"], "index": 0})
    assert "filename*=UTF-8''" in pdf.headers["content-disposition"]
    with pymupdf.open(stream=pdf.content, filetype="pdf") as d:
        assert "second 1" in d[0].get_text() and "first 1" in d[2].get_text()
        assert [t[1] for t in d.get_toc()] == ["ب", "أ"]
    r = c.post("/tools/pdf_merge/process", files=[("files", ("a.pdf", _pdf(1)))])
    assert r.status_code in (400, 422)  # one file is not a merge


def test_compression_shrinks_pictures_and_never_returns_a_bigger_file():
    c = _client()
    big = _picture_pdf()
    body = _process(c, "pdf_compress", [("صور.pdf", big)], level="strong")
    out = c.post("/tools/pdf_compress/export/pdf", json={"token": body["token"], "index": 0}).content
    assert len(out) < len(big) * 0.8
    assert any(k == "التوفير" for k, _ in body["facts"])
    text_only = _pdf(2)
    body = _process(c, "pdf_compress", [("نص.pdf", text_only)], level="light")
    out = c.post("/tools/pdf_compress/export/pdf", json={"token": body["token"], "index": 0}).content
    assert len(out) <= len(text_only)


def test_page_numbers_and_an_arabic_watermark_on_every_page():
    c = _client()
    body = _process(c, "pdf_stamp", [("خطة.pdf", _pdf(4))], numbers="1", style="page_of", skip_first="1",
                    wm_text="مسودة", start="1")
    pdf = c.post("/tools/pdf_stamp/export/pdf", json={"token": body["token"], "index": 0}).content
    with pymupdf.open(stream=pdf, filetype="pdf") as d:
        assert d.page_count == 4
        assert "page 2" in d[1].get_text()  # the page's own text is kept
        texts = [p.get_text() for p in d]
    assert "4" not in texts[0].replace("page 1", "")  # the cover carries no number
    assert any("4" in t.replace("page 4", "") for t in texts[1:])
    r = c.post("/tools/pdf_stamp/process", files=[("files", ("a.pdf", _pdf(1)))], data={"numbers": "0"})
    assert r.status_code in (400, 422)  # nothing to add


def test_pages_become_pictures_one_file_or_a_zip():
    c = _client()
    body = _process(c, "pdf_images", [("ورق.pdf", _pdf(5))], format="jpg", quality="low", **{"from": "2", "to": "4"})
    assert len(body["pictures"]) == 3 and body["outputs"][0]["fmt"] == "zip"
    z = c.post("/tools/pdf_images/export/zip", json={"token": body["token"], "index": 0}).content
    names = zipfile.ZipFile(io.BytesIO(z)).namelist()
    assert len(names) == 3 and all(n.endswith(".jpg") for n in names)
    one = _process(c, "pdf_images", [("ورق.pdf", _pdf(5))], **{"from": "3", "to": "3"})
    out = one["outputs"][0]
    assert out["fmt"] == "png"
    png = c.post(f"/tools/pdf_images/export/png", json={"token": one["token"], "index": 0}).content
    assert png.startswith(b"\x89PNG")
    prev = c.post("/tools/pdf_images/preview", json={"token": body["token"], "page": 2})
    assert prev.status_code == 200 and prev.headers["content-type"].startswith("image/")


def test_arabic_tables_reach_excel_in_reading_order():
    c = _client()
    body = _process(c, "pdf_tables", [("درجات.pdf", _arabic_table_pdf())])
    assert body["tables"] and body["tables"][0]["rows"][0] == ["الاسم", "الدرجة"]
    xl = c.post("/tools/pdf_tables/export/xlsx", json={"token": body["token"], "index": 0}).content
    ws = openpyxl.load_workbook(io.BytesIO(xl)).worksheets[0]
    assert ws.sheet_view.rightToLeft
    assert [ws["A1"].value, ws["B1"].value] == ["الاسم", "الدرجة"]
    assert ws["A2"].value == "سارة" and ws["B2"].value == 95  # numbers stay numbers
    r = c.post("/tools/pdf_tables/process", files=[("files", ("a.pdf", _pdf(1)))])
    assert r.status_code in (400, 422) and "جداول" in r.json()["detail"]


@pytest.mark.skipif(not doc_convert.word_available(), reason="LibreOffice is not installed here")
def test_excel_and_powerpoint_become_pdfs():
    from pptx import Presentation
    p = Presentation()
    p.slides.add_slide(p.slide_layouts[1]).shapes.title.text = "عرض"
    pb = io.BytesIO()
    p.save(pb)
    wb = Workbook()
    wb.active.append(["الاسم", "الدرجة"])
    xb = io.BytesIO()
    wb.save(xb)
    c = _client()
    body = _process(c, "office_pdf", [("عرض.pptx", pb.getvalue()), ("درجات.xlsx", xb.getvalue())], one_page="1")
    assert [o["name"] for o in body["outputs"]] == ["عرض.pdf", "درجات.pdf"]
    z = c.post("/tools/office_pdf/export/zip", json={"token": body["token"]}).content
    assert sorted(zipfile.ZipFile(io.BytesIO(z)).namelist()) == ["درجات.pdf", "عرض.pdf"]
    r = c.post("/tools/office_pdf/process", files=[("files", ("x.pptx", b"%PDF-1.4 renamed"))])
    assert r.status_code == 400


def test_a_renamed_or_broken_file_is_refused():
    c = _client()
    for tool in ("pdf_compress", "pdf_stamp", "pdf_images", "pdf_tables"):
        r = c.post(f"/tools/{tool}/process", files=[("files", ("x.pdf", b"PK\x03\x04 not a pdf"))])
        assert r.status_code == 400, tool


def test_storage_report_for_the_admin():
    s = storage_health.report()
    assert s["level"] in ("ok", "warn", "critical") and 0 <= s["percent"] <= 100
    assert s["total"] > 0 and isinstance(s["folders"], list) and set(s["near_quota"]) == {"files", "portfolio"}


def test_every_download_button_is_guarded():
    base = (ROOT / "templates" / "base.html").read_text()
    assert "static_url('js/dl_guard.js')" in base
    js = (ROOT / "static" / "js" / "dl_guard.js").read_text()
    assert "stopImmediatePropagation" in js and "1000" in js and "isTrusted" in js
