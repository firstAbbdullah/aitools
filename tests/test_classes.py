"""صفوفي: a grade's roster, attendance, grade books and certificates."""
import io

import classes
from conftest import browser


def _grade(c, name="ثالث متوسط"):
    return c.post("/profile/question-bank/grades", json={"name": name}).json()["grade"]["id"]


def _roster(c, gid, names):
    r = c.put(f"/profile/classes/{gid}/students", json={"students": [{"name": n} for n in names]})
    assert r.status_code == 200, r.text
    return r.json()["students"]


def test_roster_attendance_and_reports(make_user):
    c, _ = make_user()
    gid = _grade(c)
    st = _roster(c, gid, ["سعد محمد العتيبي", "خالد فهد القحطاني", " ", "سعد محمد العتيبي", "<b>نواف</b> علي"])
    assert [s["name"] for s in st] == ["سعد محمد العتيبي", "خالد فهد القحطاني", "<b>نواف</b> علي"]
    assert c.get("/profile/question-bank").json()["grades"][0]["students"] == 3
    a, b, n = (s["id"] for s in st)
    assert c.put(f"/profile/classes/{gid}/attendance/2026-09-06", json={"marks": {a: "p", b: "a", n: "l", "x": "p"}}).json()["marks"] == {a: "p", b: "a", n: "l"}
    c.put(f"/profile/classes/{gid}/attendance/2026-09-07", json={"marks": {a: "p", b: "e", n: "q"}})
    days = c.get(f"/profile/classes/{gid}/attendance?start=2026-09-01&end=2026-09-30").json()["days"]
    assert days["2026-09-07"] == {a: "p", b: "e"}
    rows = {r["id"]: r for r in classes.summary(st, days)}
    assert rows[a]["rate"] == 100 and rows[b]["rate"] == 0 and rows[n]["recorded"] == 1
    assert c.put(f"/profile/classes/{gid}/attendance/2026-09-07", json={"marks": {}}).status_code == 200
    assert "2026-09-07" not in c.get(f"/profile/classes/{gid}/attendance?start=2026-09-01&end=2026-09-30").json()["days"]
    assert c.put(f"/profile/classes/{gid}/attendance/2026-13-40", json={"marks": {}}).status_code == 400
    assert c.get(f"/profile/classes/{gid}/attendance?start=2020-01-01&end=2026-01-01").status_code == 400
    for fmt, head in (("pdf", b"%PDF"), ("xlsx", b"PK")):
        r = c.post(f"/profile/classes/{gid}/attendance/export/{fmt}", json={"start": "2026-09-01", "end": "2026-09-30"})
        assert r.status_code == 200 and r.content.startswith(head), r.text[:200]
        r = c.post(f"/profile/classes/{gid}/attendance/export/{fmt}", json={"start": "2026-09-01", "end": "2026-09-30", "blank": True})
        assert r.status_code == 200 and r.content.startswith(head)
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(c.post(f"/profile/classes/{gid}/attendance/export/xlsx", json={"start": "2026-09-01", "end": "2026-09-30"}).content))
    cells = [v for row in wb["الأيام"].iter_rows(values_only=True) for v in row]
    assert "غائب" in cells and "خالد فهد القحطاني" in cells


def test_marks_and_certificates(make_user):
    c, _ = make_user()
    gid = _grade(c)
    st = _roster(c, gid, ["سعد محمد العتيبي", "خالد فهد القحطاني"])
    book = {"name": "العلوم", "columns": [{"id": "c1", "name": "اختبار", "max": 20}, {"id": "c2", "name": "مشاركة", "max": 10}],
            "values": {st[0]["id"]: {"c1": "25", "c2": "٧"}, "ghost": {"c1": 1}, st[1]["id"]: {"c1": "abc"}}}
    saved = c.put(f"/profile/classes/{gid}/marks", json={"books": [book]}).json()["books"][0]
    assert saved["values"] == {st[0]["id"]: {"c1": 20, "c2": 7}}, "capped, Arabic digits read, unknown dropped"
    for fmt in ("pdf", "xlsx"):
        r = c.post(f"/profile/classes/{gid}/marks/export/{fmt}", json={"book": saved["id"]})
        assert r.status_code == 200 and len(r.content) > 2000
    assert c.post(f"/profile/classes/{gid}/marks/export/pdf", json={"book": "nope"}).status_code == 404
    r = c.post(f"/profile/classes/{gid}/certificates", json={"students": [s["id"] for s in st], "title": "شهادة تميز",
                                                             "body": classes.DEFAULT_TEXT["m"], "date": "1448/07/16هـ"})
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    import pymupdf as fitz
    assert fitz.open(stream=r.content, filetype="pdf").page_count == 2
    assert c.post(f"/profile/classes/{gid}/certificates", json={"students": []}).status_code == 400


def test_import_and_isolation(make_user):
    a, _ = make_user()
    b, _ = make_user()
    gid = _grade(a)
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["م", "رقم الهوية", "اسم الطالب", "الصف"])
    for i, n in enumerate(["فيصل عبدالرحمن الدوسري", "ماجد سلطان الشهري"], 1):
        ws.append([i, 1098765430 + i, n, "ثالث"])
    buf = io.BytesIO()
    wb.save(buf)
    r = a.post(f"/profile/classes/{gid}/students/import", files={"file": ("noor.xlsx", buf.getvalue())})
    assert r.json()["names"] == ["فيصل عبدالرحمن الدوسري", "ماجد سلطان الشهري"]
    assert a.post(f"/profile/classes/{gid}/students/import", files={"file": ("x.xlsx", b"not excel")}).status_code == 400
    r = a.post(f"/profile/classes/{gid}/students/import", files={"file": ("a.txt", "سعد محمد\n\nخالد فهد\n".encode())})
    assert r.json()["names"] == ["سعد محمد", "خالد فهد"]
    _roster(a, gid, ["سعد"])
    for method, path in (("get", "/students"), ("put", "/students"), ("get", "/marks"), ("put", "/attendance/2026-09-06"),
                         ("post", "/certificates"), ("post", "/attendance/export/pdf")):
        assert getattr(b, method)(f"/profile/classes/{gid}{path}", **({} if method == "get" else {"json": {}})).status_code == 404
    assert browser().get(f"/profile/classes/{gid}/students").status_code == 401
    # deleting the grade removes everything in it
    assert a.delete(f"/profile/question-bank/grades/{gid}").json()["ok"]
    assert a.get(f"/profile/classes/{gid}/students").status_code == 404


def test_limits(make_user):
    c, _ = make_user()
    gid = _grade(c)
    r = c.put(f"/profile/classes/{gid}/students", json={"students": [{"name": f"طالب {i}"} for i in range(classes.MAX_STUDENTS + 1)]})
    assert r.status_code == 400 and "الحد" in r.json()["detail"]
    r = c.put(f"/profile/classes/{gid}/marks", json={"books": [{"name": "س"}] * (classes.MAX_BOOKS + 1)})
    assert r.status_code == 400
    assert c.get("/classes").status_code == 200 and "ct-body" in c.get("/classes").text


def test_points(make_user):
    c, _ = make_user()
    other, _ = make_user()
    gid = _grade(c)
    a, b = (s["id"] for s in _roster(c, gid, ["سعد محمد", "خالد فهد"]))
    got = c.get(f"/profile/classes/{gid}/points").json()
    assert [r["name"] for r in got["reasons"]][:3] == ["مشاركة", "انضباط", "واجب"] and got["scores"] == {}
    rid = got["reasons"][0]["id"]
    reasons = got["reasons"] + [{"name": "<i>قراءة</i>", "value": 9}, {"name": "", "value": 0}]
    r = c.put(f"/profile/classes/{gid}/points", json={"reasons": reasons, "scores": {a: {rid: 3, "nope": 2}, b: {rid: 0}, "x": {rid: 1}}, "since": "2026-09-06"})
    assert r.status_code == 200, r.text
    got = c.get(f"/profile/classes/{gid}/points").json()
    assert got["scores"] == {a: {rid: 3}} and got["since"] == "2026-09-06"
    assert got["reasons"][-2]["value"] == 5 and got["reasons"][-1] == {"id": got["reasons"][-1]["id"], "name": "نقطة", "value": 1}
    assert c.put(f"/profile/classes/{gid}/points", json={"reasons": [{"name": str(i)} for i in range(13)]}).status_code == 400
    assert other.get(f"/profile/classes/{gid}/points").status_code == 404
    # a student taken off the roster loses their points
    _roster(c, gid, ["خالد فهد"])
    assert c.get(f"/profile/classes/{gid}/points").json()["scores"] == {}


def test_honor_board(make_user):
    c, _ = make_user()
    other, _ = make_user()
    gid = _grade(c)
    a, b, d = (s["id"] for s in _roster(c, gid, ["سعد محمد", "خالد فهد", "نواف علي"]))
    got = c.get(f"/profile/classes/{gid}/honor").json()
    assert [r["total"] for r in got["rows"]] == [0, 0, 0] and {r["rank"] for r in got["rows"]} == {1} and got["past"] == []
    reasons = c.get(f"/profile/classes/{gid}/points").json()["reasons"]
    c.put(f"/profile/classes/{gid}/points", json={"reasons": reasons, "scores": {a: {reasons[0]["id"]: 2}}})
    # a team's points go to every member; a stranger's ids and huge numbers do not count
    assert c.post(f"/profile/classes/{gid}/honor/award", json={"awards": {b: 3, d: 3, "x": 5}}).status_code == 200
    c.post(f"/profile/classes/{gid}/honor/award", json={"awards": {b: 1, a: 9999}})
    rows = c.get(f"/profile/classes/{gid}/honor").json()["rows"]
    assert [(r["name"], r["points"], r["games"], r["total"], r["rank"]) for r in rows] == [
        ("سعد محمد", 2, 100, 102, 1), ("خالد فهد", 0, 4, 4, 2), ("نواف علي", 0, 3, 3, 3)]
    assert c.post(f"/profile/classes/{gid}/honor/award", json={"awards": "no"}).status_code == 400
    r = c.post(f"/profile/classes/{gid}/honor/file", json={})
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    assert other.get(f"/profile/classes/{gid}/honor").status_code == 404
    assert other.post(f"/profile/classes/{gid}/honor/award", json={"awards": {a: 1}}).status_code == 404
    # a new term keeps the old board and starts everyone from zero
    assert c.post(f"/profile/classes/{gid}/honor/term", json={"term": "الفصل الدراسي الثاني"}).status_code == 200
    got = c.get(f"/profile/classes/{gid}/honor").json()
    assert got["term"] == "الفصل الدراسي الثاني" and all(r["total"] == 0 for r in got["rows"])
    assert got["past"][0]["rows"][0] == {"name": "سعد محمد", "total": 102}
    assert c.get(f"/profile/classes/{gid}/points").json()["scores"] == {}


def test_certificate_preview(make_user):
    c, _ = make_user()
    gid = _grade(c)
    ids = [s["id"] for s in _roster(c, gid, ["سعد محمد", "خالد فهد", "نواف علي"])]
    r = c.post(f"/profile/classes/{gid}/certificates?preview=1", json={"students": ids[:2], "title": "شهادة تميّز"})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["names"] == ["سعد محمد", "خالد فهد"] and len(got["pages"]) == 2
    assert all(p.startswith("data:image/jpeg;base64,") for p in got["pages"])
    assert c.post(f"/profile/classes/{gid}/certificates?preview=1", json={"students": []}).status_code == 400


def test_bingo_cards(make_user):
    c, _ = make_user()
    gid = _grade(c)
    words = [f"كلمة{i}" for i in range(1, 19)]
    cards = [{"name": "سعد", "cells": words[:16]}, {"name": "", "cells": words[2:18]}, {"cells": words[1:17]}]
    r = c.post(f"/profile/classes/{gid}/bingo", json={"title": "بنغو الماء", "size": 4, "words": words, "cards": cards})
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    import pymupdf
    with pymupdf.open(stream=r.content, filetype="pdf") as doc:
        assert len(doc) == 2  # two cards on a page
    bad = [
        {"size": 4, "words": words[:10], "cards": cards},                         # not enough words
        {"size": 4, "words": words, "cards": [{"cells": words[:15] + ["غريبة"]}]},  # a word not in the list
        {"size": 4, "words": words, "cards": [{"cells": words[:15] + [words[0]]}]},  # a word twice
        {"size": 6, "words": words, "cards": cards},
        {"size": 4, "words": words, "cards": []},
    ]
    for body in bad:
        assert c.post(f"/profile/classes/{gid}/bingo", json=body).status_code == 400, body
    words25 = [f"ك{i}" for i in range(24)]
    ok5 = [{"cells": words25[:12] + ["★"] + words25[12:24]}]
    assert c.post(f"/profile/classes/{gid}/bingo", json={"size": 5, "words": words25, "cards": ok5}).status_code == 200


def test_classes_page_tabs():
    """«صفوفي» holds its grades, the own timetable and the calendar as three tabs, each with its own address."""
    import db as _db
    from conftest import PASSWORD as _PW, browser as _browser
    _db.create_user("tabsteacher", _PW, "أ. معلم")
    page = _browser("tabsteacher").get("/classes").text
    tabs = page[page.index('id="qb-tabs"'):page.index('</nav>', page.index('id="qb-tabs"'))]
    for t in ('data-tab="grades"', 'href="#schedule" data-tab="schedule"', 'href="#calendar" data-tab="calendar"'):
        assert t in tabs
    assert 'id="tt-box"' in page and 'id="sc-box"' in page


def test_grade_card_glance(make_user):
    """«صفوفي» cards: absent today and the attendance rate come with the grades."""
    from datetime import datetime, timedelta, timezone
    c, _ = make_user()
    gid = _grade(c, "أول متوسط")
    a, b = (s["id"] for s in _roster(c, gid, ["سعد علي", "خالد فهد"]))
    today = (datetime.now(timezone.utc) + timedelta(hours=3)).date()
    c.put(f"/profile/classes/{gid}/attendance/{today.isoformat()}", json={"marks": {a: "p", b: "a"}})
    c.put(f"/profile/classes/{gid}/attendance/{(today - timedelta(days=1)).isoformat()}", json={"marks": {a: "p", b: "l"}})
    g = next(x for x in c.get("/profile/question-bank").json()["grades"] if x["id"] == gid)
    assert g["glance"] == {"absent": 1, "marked": True, "rate": 75, "quizzes": 0, "answers": 0}
    other = _grade(c, "ثاني متوسط")
    assert next(x for x in c.get("/profile/question-bank").json()["grades"] if x["id"] == other)["glance"] is None
