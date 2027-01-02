"""معد الأسئلة: the questions written into the school's form (at «الأسئلة» or after its content), as Word and PDF."""
import io
import re
import zipfile

import docx
import pymupdf
import pytest

import exam_builder as eb
from conftest import browser


def _client():
    c = browser()
    c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', c.get("/").text).group(1)
    return c


def _form(marker: str | None = "الأسئلة", in_cell=False) -> bytes:
    d = docx.Document()
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "وزارة التعليم"
    t.cell(0, 1).text = "اسم الطالب: ........"
    d.add_paragraph("اختبار الفصل الأول")
    if marker and in_cell:
        box = d.add_table(rows=1, cols=1)
        box.cell(0, 0).text = marker
    elif marker:
        d.add_paragraph(marker)
    d.add_paragraph("توقيع المعلم")
    d.add_paragraph("")
    d.add_paragraph("")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


PARTS = [
    {"type": "mcq", "marks": 4, "items": [{"text": "وحدة قياس القوة:", "choices": ["النيوتن", "الجول", "", "الواط"]},
                                          {"text": "   "}]},  # an empty item is left out
    {"type": "tf", "marks": 2, "title": "", "items": [{"text": "الشمس نجم."}]},
    {"type": "essay", "marks": "2.5", "items": [{"text": "اشرح دورة الماء.", "lines": 4}]},
]


def _texts(data: bytes) -> list[str]:
    d = docx.Document(io.BytesIO(data))
    return [p.text for p in d.element.body.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p")
            for p in [docx.text.paragraph.Paragraph(p, d._body)]]


def _upload(c, data, name="نموذج.docx"):
    return c.post("/tools/exam_builder/process", files={"files": (name, data, eb.DOCX_MEDIA)})


def test_questions_take_the_place_of_the_marker_line_in_word_and_pdf():
    c = _client()
    up = _upload(c, _form()).json()
    assert up["marker"] is True and "وزارة التعليم" in up["lines"]
    r = c.post("/tools/exam_builder/action/build", json={"token": up["token"], "title": "اختبار العلوم", "parts": PARTS})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["name"] == "اختبار العلوم" and ["مجموع الدرجات", "8.5"] in out["facts"] and ["الفقرات", "3"] in out["facts"]
    assert not out["warnings"]
    word = c.post("/tools/exam_builder/export/docx", json={"token": out["token"]})
    assert word.status_code == 200 and "attachment" in word.headers["content-disposition"]
    texts = [t for t in _texts(word.content) if t.strip()]
    assert "الأسئلة" not in texts, "the marker line is gone"
    i = texts.index("اختبار الفصل الأول")
    assert texts[i + 1].startswith("السؤال الأول: اختر الإجابة الصحيحة فيما يلي") and "(٤ درجات)" in texts[i + 1]
    assert texts.index("توقيع المعلم") > texts.index("١- اشرح دورة الماء."), "the form's lines after the marker stay after"
    assert any(t.startswith("السؤال الثاني: ضع علامة") and "(درجتان)" in t for t in texts), "an empty title: the default"
    assert any("(٢٫٥ درجة)" in t for t in texts)
    assert "أ) النيوتن" in texts and "ج) الواط" in texts, "an empty choice is dropped, the letters follow on"
    assert any(t.startswith("١- الشمس نجم.") and t.endswith("(        )") for t in texts)
    assert texts[-1] != "" and "انتهت الأسئلة" in " ".join(texts)
    pdf = c.post("/tools/exam_builder/export/pdf", json={"token": out["token"]})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    with pymupdf.open(stream=pdf.content, filetype="pdf") as doc:
        assert doc.page_count == 1


def test_without_a_marker_the_questions_follow_the_forms_content():
    c = _client()
    up = _upload(c, _form(None)).json()
    assert up["marker"] is False
    out = c.post("/tools/exam_builder/action/build", json={"token": up["token"], "parts": PARTS}).json()
    assert out["warnings"] and out["name"] == "نموذج"
    texts = [t for t in _texts(c.post("/tools/exam_builder/export/docx", json={"token": out["token"]}).content)]
    i = texts.index("توقيع المعلم")
    assert all(not t for t in texts[i + 1:i + 2]) and texts[i + 2].startswith("السؤال الأول"), \
        "the form's trailing empty lines are not left above the questions"


def test_a_marker_inside_a_box_and_no_form_at_all():
    c = _client()
    up = _upload(c, _form("{{ الاسئلة }}", in_cell=True)).json()
    assert up["marker"] is True
    out = c.post("/tools/exam_builder/action/build", json={"token": up["token"], "digits": "latin", "parts": PARTS}).json()
    d = docx.Document(io.BytesIO(c.post("/tools/exam_builder/export/docx", json={"token": out["token"]}).content))
    cell = d.tables[1].cell(0, 0)
    cell_text = [p.text for p in cell.paragraphs]
    assert cell_text[0].startswith("السؤال الأول") and "ب) الجول" in cell_text, \
        "in a box the choices go one under the other (no table inside the box)"
    assert any(t.startswith("1- وحدة") for t in cell_text), "Latin digits when asked"
    blank = c.post("/tools/exam_builder/action/build", json={"title": "قصير", "closing": "", "parts": PARTS[:1]}).json()
    texts = [t for t in _texts(c.post("/tools/exam_builder/export/docx", json={"token": blank["token"]}).content) if t]
    assert texts[0] == "قصير" and not any("انتهت" in t for t in texts), "an empty closing line is left out"


@pytest.mark.parametrize("name,data,msg", [
    ("قديم.doc", b"\xd0\xcf\x11\xe0" + b"\x00" * 100, "غير مدعومة"),
    ("ليس.docx", b"PK\x03\x04 broken", "تعذّر"),
    ("فارغ.docx", b"", ""),
])
def test_a_form_that_is_not_a_word_file_is_refused(name, data, msg):
    r = _upload(_client(), data, name)
    assert r.status_code in (400, 422), r.text
    assert msg in r.json()["detail"]


def test_bad_questions_and_expired_forms():
    c = _client()
    build = lambda body: c.post("/tools/exam_builder/action/build", json=body)
    assert "أضف سؤالًا" in build({"parts": []}).json()["detail"]
    assert "خيارين" in build({"parts": [{"type": "mcq", "items": [{"text": "س", "choices": ["أ"]}]}]}).json()["detail"]
    assert "اكتب نص" in build({"parts": [{"type": "tf", "items": [{"text": " "}]}]}).json()["detail"]
    assert build({"parts": [{"type": "tf", "items": [{"text": "x"}] * (eb.MAX_ITEMS + 1)}]}).status_code == 400
    assert "انتهت" in build({"token": "../../etc/passwd", "parts": PARTS}).json()["detail"]
    assert "انتهت" in build({"token": "A" * 32, "parts": PARTS}).json()["detail"]
    assert c.post("/tools/exam_builder/export/docx", json={"token": "A" * 32}).status_code == 400
    # text is plain text, whatever it holds
    out = build({"parts": [{"type": "essay", "items": [{"text": "<w:p>\x00 نص\x07", "lines": 99}]}]}).json()
    data = c.post("/tools/exam_builder/export/docx", json={"token": out["token"]}).content
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        xml = z.read("word/document.xml").decode()
    assert "&lt;w:p&gt; نص" in xml and xml.count('w:leader="dot"') == 3, "unknown line counts fall back to 3"


def test_marks_in_words():
    assert [eb.marks_text(x) for x in (1, 2, 5, 10, 15, 0.5, "3", "", None, -1, "x", True)] == [
        "درجة واحدة", "درجتان", "٥ درجات", "١٠ درجات", "١٥ درجة", "٠٫٥ درجة", "٣ درجات", "", "", "", "", ""]


def test_the_site_lets_its_own_pages_use_the_microphone_for_dictation():
    """Permissions-Policy «microphone=()» made the browser refuse dictation even after the user allowed it."""
    h = _client().get("/").headers["permissions-policy"]
    assert "microphone=(self)" in h and "camera=()" in h


def test_ready_heads_without_a_form(tmp_path):
    """An exam made without a form gets the head the teacher picked: the ministry, the school, the subject and
    the marks table; «بدون رأس» keeps only the title, and an unknown kind falls back to it."""
    parts = [{"type": "mcq", "marks": 10, "items": [{"text": "سؤال", "choices": ["أ", "ب"]}]},
             {"type": "tf", "marks": 5, "items": [{"text": "عبارة"}]}]
    head = {"office": "بالمدينة المنورة", "school": "متوسطة النور", "subject": "العلوم", "grade": "الثاني", "time": "ساعتان"}
    for kind in ("official", "box", "short"):
        exam = eb.parse({"title": "اختبار", "header": {"kind": kind, **head}, "parts": parts})
        eb.write(exam, None, tmp_path / f"{kind}.docx")
        d = docx.Document(tmp_path / f"{kind}.docx")
        cells = " ".join(c.text for t in d.tables for r in t.rows for c in r.cells)
        assert "العلوم" in cells
        if kind != "short":
            assert "وزارة التعليم" in cells and "إدارة التعليم بالمدينة المنورة" in cells and "المجموع" in cells
    assert eb.parse({"header": {"kind": "evil"}, "parts": parts})["header"]["kind"] == "none"
    exam = eb.parse({"title": "اختبار", "parts": parts})
    eb.write(exam, None, tmp_path / "none.docx")
    d = docx.Document(tmp_path / "none.docx")
    assert "وزارة التعليم" not in " ".join(c.text for t in d.tables for r in t.rows for c in r.cells)


def test_the_answer_key_marks_the_correct_answers_and_leaves_the_paper_alone():
    """نموذج الإجابة: the same exam, stamped, the correct choice framed in green, ✓/✗ in the brackets, a note where
    no answer was set; the paper itself shows none of it."""
    c = _client()
    parts = [{"type": "mcq", "marks": "4", "items": [
                 {"text": "ما معامل الإسناد؟", "choices": ["", "==", "=", "+"], "answer": 2},  # an empty choice before it
                 {"text": "أي معامل للضرب؟", "choices": ["*", "/"]}]},
             {"type": "tf", "items": [{"text": "الضرب قبل الجمع.", "answer": True},
                                      {"text": "القسمة قبل الأقواس.", "answer": False},
                                      {"text": "عبارة بلا جواب."}]},
             {"type": "essay", "items": [{"text": "اشرح الفرق بين = و =="}]}]
    tok = c.post("/tools/exam_builder/action/build", json={"title": "المعاملات", "parts": parts}).json()["token"]
    paper = [t for t in _texts(c.post("/tools/exam_builder/export/docx", json={"token": tok}).content) if t]
    res = c.post("/tools/exam_builder/export/key-docx", json={"token": tok})
    assert res.status_code == 200
    d = docx.Document(io.BytesIO(res.content))
    key = [p.text for p in d.paragraphs if p.text.strip()]
    assert "نموذج الإجابة" in key[0] and not any("نموذج الإجابة" in t for t in paper)
    assert any(t.endswith("(   ✓   )") for t in key) and any(t.endswith("(   ✗   )") for t in key)
    assert any("عبارة بلا جواب.  (بدون جواب محدد)" in t for t in key)
    assert any("أي معامل للضرب؟  (بدون جواب محدد)" in t for t in key)
    assert any("(يصححه المعلم)" in t for t in key) and not any("يصححه" in t or "✓   )" in t for t in paper)
    framed = [cell.text for t in d.tables for cell in t._cells
              if cell._tc.tcPr is not None and cell._tc.tcPr.find(docx.oxml.ns.qn("w:tcBorders")) is not None]
    assert framed == ["ب) ="], "the empty choice is dropped, the frame stays on «=»"
    pdf = c.post("/tools/exam_builder/export/key-pdf", json={"token": tok})
    if pdf.status_code == 200:  # where LibreOffice is there
        assert "نموذج الإجابة" in "".join(pg.get_text() for pg in pymupdf.open(stream=pdf.content, filetype="pdf"))
