"""Signature and stamp on a PDF: upload, a page picture, the marks placed where they were put, and the checks."""
import base64
import io
import re

import pymupdf
from PIL import Image

from conftest import browser


def _client():
    c = browser()
    c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', c.get("/").text).group(1)
    return c


def _pdf(pages=3, rotate_second=False) -> bytes:
    d = pymupdf.open()
    for i in range(pages):
        p = d.new_page(width=595, height=842)
        p.insert_text((72, 72), f"page {i + 1}")
        if rotate_second and i == 1:
            p.set_rotation(90)
    return d.tobytes()


def _png(w=300, h=100, colour=(20, 40, 120, 255)) -> str:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for x in range(20, w - 20):
        for y in range(h // 2 - 6, h // 2 + 6):
            im.putpixel((x, y), colour)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _upload(c, data=None):
    r = c.post("/tools/pdf_sign/process", files={"files": ("عقد.pdf", data or _pdf(), "application/pdf")})
    assert r.status_code == 200, r.text
    return r.json()


def test_sign_places_the_signature_and_a_stamp_on_every_page():
    c = _client()
    up = _upload(c, _pdf(3, rotate_second=True))
    assert up["pages"] == 3 and up["sizes"][1] == [842.0, 595.0]  # the turned page is drawn upright
    page = c.post("/tools/pdf_sign/action/page", json={"token": up["token"], "page": 2}).json()
    assert page["src"].startswith("data:image/jpeg;base64,") and page["w"] > page["h"]

    marks = [{"kind": "sign", "image": 0, "page": 3, "x": 0.1, "y": 0.8, "w": 0.25, "h": 0.05},
             {"kind": "stamp", "image": 1, "all": True, "x": 0.6, "y": 0.75, "w": 0.2, "h": 0.14}]
    r = c.post("/tools/pdf_sign/action/apply", json={"token": up["token"], "images": [_png(), _png(200, 200)], "marks": marks})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["name"] == "عقد - موقّع.pdf"
    assert ["التوقيعات", "1"] in out["facts"] and ["الأختام", "3"] in out["facts"]

    pdf = c.post("/tools/pdf_sign/export/pdf", json={"token": up["token"]})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    doc = pymupdf.open(stream=pdf.content, filetype="pdf")
    shown = [p.get_image_info(xrefs=True) for p in doc]  # the pictures drawn on each page
    assert [len(s) for s in shown] == [1, 1, 2]
    sign_rect = min((pymupdf.Rect(i["bbox"]) for i in shown[2]), key=lambda r: r.x0)
    # inside the box chosen (10% from the left, 80% down), the picture kept its proportions
    assert 0.09 * 595 <= sign_rect.x0 <= 0.2 * 595 and 0.79 * 842 <= sign_rect.y0 <= 0.86 * 842
    assert len({i["xref"] for s in shown for i in s}) == 2  # the stamp is stored once for the three pages


def test_sign_refuses_bad_pictures_pages_and_expired_files():
    c = _client()
    up = _upload(c)
    t = up["token"]
    mark = {"kind": "sign", "image": 0, "page": 1, "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1}
    bad = [
        {"token": t, "images": ["data:image/svg+xml;base64,PHN2Zz4="], "marks": [mark]},
        {"token": t, "images": ["data:image/png;base64," + base64.b64encode(b"not a png").decode()], "marks": [mark]},
        {"token": t, "images": [_png(colour=(0, 0, 0, 0))], "marks": [mark]},  # nothing drawn
        {"token": t, "images": [_png()], "marks": [dict(mark, page=9)]},
        {"token": t, "images": [_png()], "marks": [dict(mark, image=3)]},
        {"token": t, "images": [_png()], "marks": []},
        {"token": "x" * 32, "images": [_png()], "marks": [mark]},
    ]
    for body in bad:
        r = c.post("/tools/pdf_sign/action/apply", json=body)
        assert r.status_code in (400, 422), body
        assert r.json()["detail"]
    r = c.post("/tools/pdf_sign/export/pdf", json={"token": t})  # nothing signed yet
    assert r.status_code in (400, 422)
    # a place outside the page is brought back onto it
    ok = c.post("/tools/pdf_sign/action/apply", json={"token": t, "images": [_png()], "marks": [dict(mark, x=5, y=-3)]})
    assert ok.status_code == 200
    doc = pymupdf.open(stream=c.post("/tools/pdf_sign/export/pdf", json={"token": t}).content, filetype="pdf")
    r0 = pymupdf.Rect(doc[0].get_image_info()[0]["bbox"])
    assert r0.x1 <= 595.5 and r0.y0 >= -0.5
    r = c.post("/tools/pdf_sign/process", files={"files": ("x.txt", b"hello", "text/plain")})
    assert r.status_code in (400, 415, 422)


def test_sign_tool_is_on_the_home_page():
    html = browser().get("/").text
    assert 'data-tool="pdf_sign"' in html and "التوقيع والختم على PDF" in html and 'id="ps2-pad"' in html
