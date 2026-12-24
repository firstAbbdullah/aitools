"""Word <-> PDF and images -> PDF: the conversions, their limits and what is refused."""
import io
import re
import zipfile

import pymupdf
import pytest
from docx import Document
from PIL import Image

import doc_convert
import images_pdf
import pdf_embedded
from conftest import browser


def _client():
    c = browser()
    page = c.get("/")
    c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', page.text).group(1)
    return c


def _docx(text: str, external_picture: bool = False) -> bytes:
    d = Document()
    d.add_paragraph(text)
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "المفهوم", "التعريف"
    buf = io.BytesIO()
    d.save(buf)
    if not external_picture:
        return buf.getvalue()
    src, out = zipfile.ZipFile(io.BytesIO(buf.getvalue())), io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for i in src.infolist():
            data = src.read(i)
            if i.filename == "word/_rels/document.xml.rels":
                data = data.replace(b"</Relationships>", b'<Relationship Id="rIdX" Type="http://schemas.openxmlformats.org/'
                                    b'officeDocument/2006/relationships/image" Target="http://example.invalid/a.png" '
                                    b'TargetMode="External"/><Relationship Id="rIdL" Type="http://schemas.openxmlformats.org/'
                                    b'officeDocument/2006/relationships/hyperlink" Target="https://example.org" '
                                    b'TargetMode="External"/></Relationships>')
            z.writestr(i, data)
    return out.getvalue()


def _image(w: int, h: int, fmt: str = "JPEG", orientation: int | None = None) -> bytes:
    im = Image.new("RGB", (w, h), "#3a7bd5")
    buf = io.BytesIO()
    if orientation:
        ex = im.getexif()
        ex[0x0112] = orientation
        im.save(buf, fmt, exif=ex.tobytes())
    else:
        im.save(buf, fmt)
    return buf.getvalue()


def _arabic_pdf() -> bytes:
    """A PDF with Arabic text the way Word and LibreOffice write it (no space glyphs, words placed apart)."""
    d = Document()
    d.add_paragraph("دورة الماء في الطبيعة مادة أساسية للحياة على الأرض")
    d.add_paragraph("• بكالوريوس العلوم (الفيزياء)")
    buf = io.BytesIO()
    d.save(buf)
    c = _client()
    r = c.post("/tools/doc_convert/process", files=[("files", ("lesson.docx", buf.getvalue()))])
    assert r.status_code == 200, r.text
    return c.post("/tools/doc_convert/export/pdf", json={"token": r.json()["token"], "index": 0}).content


needs_soffice = pytest.mark.skipif(not doc_convert.word_available(), reason="LibreOffice is not installed here")


@needs_soffice
def test_word_files_become_pdfs_one_by_one_or_in_a_zip():
    c = _client()
    r = c.post("/tools/doc_convert/process", files=[("files", ("درس.docx", _docx("مرحبا بكم"))),
                                                    ("files", ("درس.docx", _docx("الدرس الثاني")))])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["direction"] == "to_pdf" and [o["name"] for o in body["outputs"]] == ["درس.pdf", "درس (2).pdf"]
    one = c.post("/tools/doc_convert/export/pdf", json={"token": body["token"], "index": 1})
    assert one.status_code == 200 and one.content.startswith(b"%PDF")
    with pymupdf.open(stream=one.content, filetype="pdf") as d:
        assert "الثاني" in d[0].get_text()
    z = c.post("/tools/doc_convert/export/zip", json={"token": body["token"]})
    assert sorted(zipfile.ZipFile(io.BytesIO(z.content)).namelist()) == ["درس (2).pdf", "درس.pdf"]
    assert c.post("/tools/doc_convert/export/docx", json={"token": body["token"], "index": 0}).status_code == 400


def test_links_to_outside_files_are_removed_before_libreoffice_opens_a_document(tmp_path):
    src, dest = tmp_path / "a.docx", tmp_path / "b.docx"
    src.write_bytes(_docx("نص", external_picture=True))
    doc_convert._safe_docx(src, dest)
    rels = zipfile.ZipFile(dest).read("word/_rels/document.xml.rels")
    assert b"example.invalid" not in rels and b"https://example.org" in rels  # the picture goes, the link stays


@needs_soffice
def test_a_pdf_becomes_editable_word_text_in_reading_order():
    pdf = _arabic_pdf()
    c = _client()
    r = c.post("/tools/doc_convert/process", files=[("files", ("lesson.pdf", pdf))])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["direction"] == "to_word" and body["outputs"][0]["name"] == "lesson.docx"
    w = c.post("/tools/doc_convert/export/docx", json={"token": body["token"], "index": 0})
    assert w.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.wordprocessingml")
    text = "\n".join(p.text for p in Document(io.BytesIO(w.content)).paragraphs)
    # spaces between words come back, lam-alef is the right way round, brackets stay with their word
    assert "دورة الماء في الطبيعة مادة أساسية للحياة على الأرض" in text
    assert "(الفيزياء)" in text and "األرض" not in text
    shown = c.post("/tools/doc_convert/preview", json={"token": body["token"], "index": 0})
    assert shown.status_code == 200 and shown.content.startswith(b"%PDF")


def test_a_space_drawn_as_a_gap_separates_words():
    # Arabic glyphs inside a word touch; LibreOffice and Word leave ~0.27 x the size between words, no space glyph
    chars, x = [], 300.0
    for word in ("الماء", "في", "الطبيعة"):
        for ch in word:
            chars.append({"c": ch, "x0": x - 4, "y0": 100, "x1": x, "y1": 112})
            x -= 4
        x -= 3.2
    words, _ = pdf_embedded.words_from_lines([{"key": (0, 0), "chars": chars, "h": 12}])
    assert len(words) == 3


def test_word_and_pdf_together_or_a_renamed_file_are_refused():
    c = _client()
    r = c.post("/tools/doc_convert/process", files=[("files", ("a.docx", _docx("x"))), ("files", ("b.pdf", b"%PDF-1.4\n"))])
    assert r.status_code == 422 and "نوع واحد" in r.json()["detail"]
    r = c.post("/tools/doc_convert/process", files=[("files", ("a.docx", b"%PDF-1.4 not a word file"))])
    assert r.status_code == 400 and "Word" in r.json()["detail"]
    r = c.post("/tools/doc_convert/process", files=[("files", ("a.txt", b"hello"))])
    assert r.status_code == 400


def test_pictures_become_one_pdf_in_the_order_and_turns_chosen():
    c = _client()
    files = [("files", ("wide.jpg", _image(1200, 800))), ("files", ("tall.png", _image(800, 1200, "PNG"))),
             ("files", ("phone.jpg", _image(1000, 600, orientation=6)))]
    r = c.post("/tools/images_pdf/process", files=files,
               data={"size": "fit", "margin": "none", "rot": "100", "title": "صور الرحلة"})
    assert r.status_code == 200, r.text
    assert r.json()["pages"] == 3 and r.json()["name"] == "صور الرحلة.pdf"
    pdf = c.post("/tools/images_pdf/export/pdf", json={"token": r.json()["token"]})
    with pymupdf.open(stream=pdf.content, filetype="pdf") as d:
        sizes = [(round(p.rect.width), round(p.rect.height)) for p in d]
    # wide turned a quarter -> upright; the phone photo stands as its EXIF says
    assert sizes == [(561, 842), (561, 842), (505, 842)]
    r = c.post("/tools/images_pdf/process", files=files[:1], data={"size": "a4", "orient": "auto"})
    pdf = c.post("/tools/images_pdf/export/pdf", json={"token": r.json()["token"]})
    with pymupdf.open(stream=pdf.content, filetype="pdf") as d:
        assert (round(d[0].rect.width), round(d[0].rect.height)) == (842, 595)  # a wide picture: landscape A4


def test_more_than_ten_pictures_in_one_go_and_broken_ones_refused():
    c = _client()
    many = [("files", (f"p{i}.jpg", _image(60, 80))) for i in range(images_pdf.MAX_IMAGES)]
    r = c.post("/tools/images_pdf/process", files=many)
    assert r.status_code == 200 and r.json()["pages"] == images_pdf.MAX_IMAGES
    r = c.post("/tools/images_pdf/process", files=many + [("files", ("x.jpg", _image(60, 80)))])
    assert r.status_code == 400
    r = c.post("/tools/images_pdf/process", files=[("files", ("x.jpg", b"\xff\xd8\xff not really a jpeg"))])
    assert r.status_code == 422


def test_free_storage_quotas():
    import portfolio_evidence
    import user_files
    assert user_files.MAX_BYTES_PER_USER == 50 * 1024 * 1024
    assert portfolio_evidence.MAX_OWNER_BYTES == 100 * 1024 * 1024
    assert portfolio_evidence.MAX_GUEST_BYTES == 50 * 1024 * 1024


@needs_soffice
def test_pdf_to_word_keeps_bold_colour_size_and_table_shading(tmp_path):
    """Formatting drawn in the PDF reaches Word: bold words inside a sentence, colours, sizes, the shading
    of table cells, and a row with empty cells keeps each text in its own column."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    def cs(run, size=None, bold=False):
        rpr = run._r.get_or_add_rPr()
        if bold:
            run.bold = True
            rpr.append(OxmlElement("w:bCs"))
        if size:
            run.font.size = Pt(size)
            el = OxmlElement("w:szCs")
            el.set(qn("w:val"), str(size * 2))
            rpr.append(el)
    d = Document()
    h = d.add_paragraph()
    h.paragraph_format.bidi = True
    r = h.add_run("خطة الأسبوع الأول")
    cs(r, 20, bold=True)
    r.font.color.rgb = RGBColor(0x1F, 0x4E, 0x79)
    p = d.add_paragraph()
    p.paragraph_format.bidi = True
    for text, bold in (("يهدف الدرس إلى ", False), ("فهم دورة الماء", True), (" في الطبيعة", False)):
        cs(p.add_run(text), 13, bold=bold)
    t = d.add_table(rows=3, cols=3)
    t.style = d.styles["Table Grid"]
    for i, row in enumerate([["اليوم", "الدرس", "ملاحظات"], ["الأحد", "الماء", "مراجعة"], ["الاثنين", "", "اختبار"]]):
        for j, v in enumerate(row):
            c = t.cell(i, j)
            c.text = v
            if i == 0:
                shd = OxmlElement("w:shd")
                shd.set(qn("w:val"), "clear")
                shd.set(qn("w:fill"), "D9E2F3")
                c._tc.get_or_add_tcPr().append(shd)
    src = tmp_path / "src.docx"
    d.save(str(src))
    doc_convert.soffice_convert([src], tmp_path)
    doc_convert.pdf_to_docx(tmp_path / "src.pdf", tmp_path / "back.docx", "src", [0], [0])
    out = Document(str(tmp_path / "back.docx"))
    paras = [p for p in out.paragraphs if p.text.strip()]
    title = paras[0].runs[0]
    assert title.bold and str(title.font.color.rgb) == "1F4E79" and title.font.size.pt == 20
    runs = {r.text.strip(): r for r in paras[1].runs if r.text.strip()}
    assert runs["فهم دورة الماء"].bold and not runs["يهدف الدرس إلى"].bold
    table = out.tables[0]
    head = table.rows[0].cells[0]._tc.tcPr.find(qn("w:shd"))
    assert head is not None and head.get(qn("w:fill")) == "D9E2F3"
    last = [c.text for c in table.rows[2].cells]
    assert last[1] == "" and "اختبار" in last and "الاثنين" in last  # the empty cell stays empty


def test_compact_arabic_fonts_keep_words_line_height():
    """Arabic text in Times New Roman, Arial or Tahoma is drawn with compact copies of Amiri and Noto Sans Arabic:
    the free fonts' own lines (1.7 to 2.1 of the size) push the text of fixed boxes and table rows onto the next."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    conf = (root / "deploy" / "fonts-arabic.conf").read_text()
    for family, file in (("Naskh Compact", "NaskhCompact-Regular.ttf"), ("Naskh Compact", "NaskhCompact-Bold.ttf"),
                         ("Sans Arabic Compact", "SansArabicCompact-Regular.ttf"), ("Sans Arabic Compact", "SansArabicCompact-Bold.ttf")):
        font = pymupdf.Font(fontfile=str(root / "deploy" / "fonts" / file))
        assert font.name.startswith(family.replace(" ", "")) or family in font.name
        assert font.ascender - font.descender <= 1.35 and font.has_glyph(ord("ع"))
        assert f"<family>{family}</family>" in conf
    for word_font in ("Times New Roman", "Arial", "Tahoma", "Calibri"):
        assert f"<family>{word_font}</family>" in conf
    assert "bookworm-backports" in (root / "Dockerfile").read_text()
