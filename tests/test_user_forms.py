"""«نماذجي»: forms kept in the profile and used inside the tools without uploading them again."""
import io

import docx

import user_forms
from conftest import browser
from test_slides_template import template_with_slides

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def exam_form() -> bytes:
    d = docx.Document()
    d.add_paragraph("مدرسة النور الابتدائية")
    d.add_paragraph("الأسئلة")
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def _add(c, kind, name, data, filename, **extra):
    return c.post("/profile/forms", data={"kind": kind, "name": name, **extra}, files={"file": (filename, data, "application/octet-stream")})


def test_save_pick_and_use_forms_in_the_tools(make_user):
    c, user = make_user()
    r = _add(c, "exam", "", exam_form(), "ورقة النور.docx")
    assert r.status_code == 200, r.text
    exam = r.json()["form"]
    assert exam["name"] == "ورقة النور" and exam["default"] and exam["tools"] == ["exam_builder"]
    slides = _add(c, "slides", "قالب النور", template_with_slides(), "قالب.potx").json()["form"]
    second = _add(c, "slides", "قالب ثان", template_with_slides(), "ثان.pptx", default="1").json()["form"]
    listed = c.get("/profile/forms?kind=slides").json()["forms"]
    assert [f["id"] for f in listed] == [second["id"], slides["id"]] and listed[0]["default"] and not listed[1]["default"]
    assert "stored_name" not in listed[0]

    # used in the tools exactly like an upload
    out = c.post(f"/tools/exam_builder/process-form/{exam['id']}").json()
    assert out["marker"] is True and out["token"]
    built = c.post("/tools/exam_builder/action/build", json={"token": out["token"], "title": "اختبار",
                   "parts": [{"kind": "tf", "items": [{"text": "الماء يغلي عند 100 درجة"}]}]})
    assert built.status_code == 200, built.text
    up = c.post(f"/tools/slides_template/process-form/{slides['id']}").json()
    assert up["count"] == 3 and up["source"] == "slides"
    # a form of the other kind, or someone else's, cannot be used
    assert c.post(f"/tools/slides_template/process-form/{exam['id']}").status_code == 400
    other, _ = make_user()
    assert other.post(f"/tools/exam_builder/process-form/{exam['id']}").status_code == 404
    assert other.get(f"/profile/forms/{exam['id']}/file").status_code == 404
    assert other.delete(f"/profile/forms/{exam['id']}").status_code == 404
    assert other.get("/profile/forms").json()["forms"] == []
    assert browser().get("/profile/forms").status_code == 401
    assert browser().post(f"/tools/exam_builder/process-form/{exam['id']}").status_code == 401

    # rename, default, download, delete (the default passes to the one left)
    assert c.put(f"/profile/forms/{slides['id']}", json={"name": "  قالب   المدرسة "}).json()["form"]["name"] == "قالب المدرسة"
    assert c.put(f"/profile/forms/{slides['id']}", json={"default": True}).json()["form"]["default"]
    dl = c.get(f"/profile/forms/{slides['id']}/file")
    assert dl.status_code == 200 and dl.content.startswith(b"PK")
    assert b"presentationml.template" not in dl.content  # kept as a presentation
    assert c.delete(f"/profile/forms/{slides['id']}").json()["ok"]
    left = c.get("/profile/forms?kind=slides").json()["forms"]
    assert [f["id"] for f in left] == [second["id"]] and left[0]["default"]
    assert not list((user_forms.FORMS_DIR / f"u{user['id']}").glob("*.pptx"))[1:], "the deleted file is gone"


def test_files_that_are_not_forms_are_refused(make_user):
    c, _ = make_user()
    for kind, data, name, word in (("exam", b"%PDF-1.4", "x.docx", ""), ("exam", exam_form(), "x.pptx", "docx"),
                                   ("slides", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 64, "x.ppt", "pptx"),
                                   ("slides", b"PK\x03\x04 broken", "x.pptx", ""), ("other", exam_form(), "x.docx", "")):
        r = _add(c, kind, "", data, name)
        assert r.status_code == 400, (kind, name, r.text)
        assert word in r.json()["detail"]
    assert c.get("/profile/forms").json()["count"] == 0
    assert c.get("/profile/forms?kind=nope").status_code == 400


def test_the_number_of_forms_is_limited(make_user, monkeypatch):
    c, _ = make_user()
    monkeypatch.setattr(user_forms, "MAX_FORMS", 2)
    for i in range(2):
        assert _add(c, "exam", f"ن{i}", exam_form(), "f.docx").status_code == 200
    r = _add(c, "exam", "ثالث", exam_form(), "f.docx")
    assert r.status_code == 400 and "الحد" in r.json()["detail"]


def test_deleting_an_account_removes_its_forms(make_user):
    import db
    c, user = make_user()
    _add(c, "exam", "", exam_form(), "f.docx")
    folder = user_forms.FORMS_DIR / f"u{user['id']}"
    assert any(folder.iterdir())
    admin = browser()
    assert admin.post("/admin/login", json={"passcode": "Tests-Admin-Code-1"}).status_code == 200
    assert admin.delete(f"/admin/api/users/{user['id']}").status_code == 200
    assert not folder.exists() and db.list_forms(user["id"]) == []
