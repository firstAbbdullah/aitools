"""عرض بقالب المدرسة: the school's template (slides or layouts), its slides copied with the teacher's content."""
import base64
import io
import re
import zipfile

import pytest
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt

import slides_template as st
from conftest import browser


def _client():
    c = browser()
    c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', c.get("/").text).group(1)
    return c


def _png(colour=(20, 110, 90)) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (120, 80), colour).save(b, "PNG")
    return b.getvalue()


def _save(prs) -> bytes:
    b = io.BytesIO()
    prs.save(b)
    return b.getvalue()


def template_with_slides() -> bytes:
    """A cover, a content slide and a closing slide, each with a coloured band and the school's logo."""
    p = Presentation()
    W = p.slide_width
    for layout, title, body in ((0, "عنوان العرض", "اسم المعلم"), (1, "عنوان الشريحة", "النقطة الأولى"), (6, None, None)):
        s = p.slides.add_slide(p.slide_layouts[layout])
        band = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, W, Inches(1))
        band.fill.solid(); band.fill.fore_color.rgb = RGBColor(0x0F, 0x4C, 0x45)
        s.shapes.add_picture(io.BytesIO(_png()), W - Inches(1.4), Inches(0.1), Inches(1.2))
        if title:
            s.shapes.title.text = title
            s.placeholders[1].text = body
            s.placeholders[1].text_frame.paragraphs[0].runs[0].font.size = Pt(26)
        else:
            tb = s.shapes.add_textbox(0, Inches(3), W, Inches(1.4))
            tb.text_frame.text = "شكرًا لكم"
            tb.text_frame.paragraphs[0].runs[0].font.size = Pt(54)
    return _save(p)


def template_with_text_boxes() -> bytes:
    p = Presentation()
    W, H = p.slide_width, p.slide_height
    for t in ("اسم الدرس", "عنوان"):
        s = p.slides.add_slide(p.slide_layouts[6])
        tb = s.shapes.add_textbox(Inches(0.5), Inches(0.2), W - Inches(1), Inches(0.9))
        tb.text_frame.text = t
        tb.text_frame.paragraphs[0].runs[0].font.size = Pt(40)
        tb = s.shapes.add_textbox(Inches(0.7), Inches(1.6), W - Inches(1.4), H - Inches(2.4))
        tb.text_frame.text = "اكتب هنا محتوى الشريحة"
        tb.text_frame.paragraphs[0].runs[0].font.size = Pt(24)
        sm = s.shapes.add_textbox(Inches(0.3), H - Inches(0.5), Inches(3), Inches(0.4))
        sm.text_frame.text = "إدارة تعليم جدة"
        sm.text_frame.paragraphs[0].runs[0].font.size = Pt(11)
    return _save(p)


def _data_url(raw: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(raw).decode()


DECK = {"title": "دورة الماء", "subtitle": "إعداد: أ. سالم\nالصف الثالث",
        "slides": [{"title": "أهداف الدرس", "points": ["أن يعرّف الطالب دورة الماء", "", "أن يذكر مراحلها"], "notes": "ابدأ بسؤال"},
                   {"kind": "section", "title": "المراحل"},
                   {"title": "التبخر", "points": "تحوّل الماء إلى بخار\nبفعل الشمس"},
                   {"title": "  ", "points": []}]}  # an empty slide is left out


def _upload(c, data, name="قالب.pptx", media=st.PPTX_MEDIA):
    return c.post("/tools/slides_template/process", files={"files": (name, data, media)})


def _texts(slide) -> list[str]:
    return [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame]


def test_a_template_with_slides_gives_copies_of_them_with_the_content():
    c = _client()
    up = _upload(c, template_with_slides()).json()
    assert up["source"] == "slides" and up["count"] == 3
    assert up["choice"] == {"cover": 0, "content": 1, "closing": 2}
    assert all(ch["thumb"].startswith("data:image/jpeg;base64,") for ch in up["choices"])
    deck = {**DECK, "token": up["token"]}
    deck["slides"][2] = {**deck["slides"][2], "image": _data_url(_png((200, 40, 40)))}
    r = c.post("/tools/slides_template/action/build", json=deck)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["name"] == "دورة الماء" and ["الشرائح", "5"] in out["facts"] and ["الصور", "1"] in out["facts"]
    data = c.post("/tools/slides_template/export/pptx", json={"token": out["token"]}).content
    prs = Presentation(io.BytesIO(data))
    slides = list(prs.slides)
    assert len(slides) == 5, "cover, three slides, closing; the template's own slides are gone"
    cover, goals, section, evap, closing = slides
    assert "دورة الماء" in _texts(cover) and "إعداد: أ. سالم\nالصف الثالث" in _texts(cover)
    assert "أن يعرّف الطالب دورة الماء\nأن يذكر مراحلها" in _texts(goals)
    assert not any("النقطة الأولى" in t or "عنوان الشريحة" in t for s in slides for t in _texts(s)), "no sample text left"
    assert goals.notes_slide.notes_text_frame.text == "ابدأ بسؤال"
    assert "المراحل" in _texts(section) and "اسم المعلم" not in " ".join(_texts(section))
    assert "شكرًا لكم" in _texts(closing)
    # each slide keeps the template's band and logo; the picture is added on its slide
    for s in slides:
        assert any(sh.shape_type == 13 for sh in s.shapes), "the logo picture"
    assert sum(1 for sh in evap.shapes if sh.shape_type == 13) == 2
    # right to left, Arabic, the template's size kept
    body = next(sh for sh in goals.placeholders if sh.placeholder_format.idx == 1)
    p0 = body.text_frame.paragraphs[0]
    assert p0._p.pPr.get("rtl") == "1" and p0.runs[0].font.size == Pt(26)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        slide_parts = [n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        assert len(slide_parts) == 5, "the removed template slides are not in the file"
    pdf = c.post("/tools/slides_template/export/pdf", json={"token": out["token"]})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_text_boxes_only_and_the_teachers_choice():
    c = _client()
    up = _upload(c, template_with_text_boxes()).json()
    assert up["choice"]["content"] == 1 and up["choice"]["closing"] is None
    out = c.post("/tools/slides_template/action/build",
                 json={**DECK, "token": up["token"], "cover": False, "choice": {"content": 0, "closing": 99}}).json()
    prs = Presentation(io.BytesIO(c.post("/tools/slides_template/export/pptx", json={"token": out["token"]}).content))
    slides = list(prs.slides)
    assert len(slides) == 3, "no cover when the teacher turns it off; an unknown closing slide is ignored"
    texts = _texts(slides[0])
    assert "أهداف الدرس" in texts and "اكتب هنا محتوى الشريحة" not in texts and "إدارة تعليم جدة" in texts, \
        "title and text replaced, the school's small line kept"


def test_a_template_with_layouts_only():
    c = _client()
    blank = Presentation()
    potx = _save(blank)
    up = _upload(c, potx, "قالب.potx", "application/vnd.openxmlformats-officedocument.presentationml.template").json()
    assert up["source"] == "layouts" and up["choice"]["cover"] == 0 and up["choice"]["content"] == 1
    out = c.post("/tools/slides_template/action/build", json={**DECK, "token": up["token"]}).json()
    prs = Presentation(io.BytesIO(c.post("/tools/slides_template/export/pptx", json={"token": out["token"]}).content))
    assert [s.slide_layout.name for s in prs.slides][:2] == ["Title Slide", "Title and Content"]
    assert all(sh.text_frame.text.strip() for s in prs.slides for sh in s.placeholders if sh.has_text_frame), \
        "no empty placeholder left to show «انقر لإضافة نص»"


@pytest.mark.parametrize("name,data", [("قديم.ppt", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100),
                                       ("تالف.pptx", b"PK\x03\x04 broken"),
                                       ("ليس.pptx", b"%PDF-1.4")])
def test_files_that_are_not_templates_are_refused(name, data):
    r = _upload(_client(), data, name)
    assert r.status_code in (400, 422), r.text


def test_bad_content_and_expired_templates():
    c = _client()
    up = _upload(c, template_with_slides()).json()
    build = lambda body: c.post("/tools/slides_template/action/build", json={"token": up["token"], **body})
    assert "الحد" in build({"slides": [{"title": "x", "points": ["ن"] * (st.MAX_POINTS + 1)}]}).json()["detail"]
    assert "صورة" in build({"slides": [{"title": "x", "image": "data:text/html;base64,PGI+"}]}).json()["detail"]
    assert build({"cover": False, "slides": []}).status_code == 400
    r = build({"slides": [{"title": "<a:t>" + "س" * 500, "points": ["\x00نص\x07"]}]})
    assert r.status_code == 200
    prs = Presentation(io.BytesIO(c.post("/tools/slides_template/export/pptx", json={"token": up["token"]}).content))
    texts = " ".join(t for s in prs.slides for t in _texts(s))
    assert "<a:t>" in texts and "\x00" not in texts and "نص" in texts
    for token in ("../../etc/passwd", "A" * 32):
        r = c.post("/tools/slides_template/action/build", json={"token": token, **DECK})
        assert r.status_code == 400 and "انتهت" in r.json()["detail"]
    assert c.post("/tools/slides_template/export/pptx", json={"token": "A" * 32}).status_code == 400
