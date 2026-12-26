"""حساب المعهد: the school account with a trainer's words, and the institute's own calendar."""
import pymupdf

import billing
import db
import terms
from conftest import PASSWORD, browser


def test_words():
    t = terms.apply
    assert t("أضف طلاب الصف أولًا في «كشف الطلاب».", "institute") == "أضف متدربي البرنامج أولًا في «كشف المتدربين»."
    assert t("لا توجد مواد لهذا الصف بعد، اسأل معلم المادة", "institute") == "لا توجد مقررات لهذا البرنامج بعد، اسأل المدرب"
    assert t("أضف صفوفك، وفي كل صف تجد", "institute") == "أضف برامجك، وفي كل برنامج تجد"
    assert t("الطلاب يحلّون من جوالاتهم", "institute") == "المتدربون يحلّون من جوالاتهم"
    assert t("التقويم الدراسي · مدير المدرسة · ولي الأمر", "institute") == "التقويم التدريبي · مدير المعهد · المتدرب"
    assert t("صفوفي", "institute") == "البرامج التدريبية" and t("ارجع لصفوفي", "institute") == "ارجع للبرامج التدريبية"
    assert t("مدرستي", "institute") == "إدارة المعهد"
    assert t("صفّارة", "institute") == "صفّارة" and t("مصفوفة", "institute") == "مصفوفة"  # whole words only
    assert t("أضف الصفوف أو الشُّعب أو الدورات", "school") == "أضف الصفوف أو الشُّعب"
    assert t("معلم أو مدرب", "school") == "معلم" and t("معلم أو مدرب", "") == "معلم أو مدرب"


def _institute():
    db.create_user("inst_head", PASSWORD, "أ. مدير")
    db.create_user("inst_trainer", PASSWORD, "أ. مدرب")
    s = billing.create_school("معهد المهارات", "school_s", "inst_head", "institute")
    assert s["kind"] == "institute" and s["roles"]["teacher"] == "مدرب" and "المعهد" in s["name_plan"]
    return s


def test_institute_account_pages_and_files():
    s = _institute()
    head = browser("inst_head")
    link = head.post("/school/api/invite", json={}).json()["link"]
    tr = browser("inst_trainer")
    assert tr.post("/school/join/" + link.rsplit("/", 1)[1], json={}).status_code == 200
    # the pages carry the institute's words for the trainer
    page = tr.get("/classes").text
    assert '"kind": "institute"' in page and "js/terms.js" in page
    assert "mj-terms" not in browser().get("/").text  # a visitor keeps the general words
    # the files too: the roster header and the report say المتدرب
    gid = tr.post("/profile/question-bank/grades", json={"name": "دورة الإسعافات"}).json()["grade"]["id"]
    tr.put(f"/profile/classes/{gid}/students", json={"students": [{"name": "سعد"}]})
    r = tr.post(f"/profile/classes/{gid}/attendance/export/pdf", json={"start": "2026-12-01", "end": "2026-12-31"})
    assert r.status_code == 200, r.text
    text = "".join(p.get_text() for p in pymupdf.open(stream=r.content, filetype="pdf"))
    plain = text.replace("\n", " ")
    assert "ﺍﻟﻄﺎﻟﺐ" not in plain and ("ﺍﻟﻤﺘﺪﺭﺏ" in plain or "المتدرب" in plain), plain[:300]
    # the calendar: empty until the manager sets it, then the trainers use it instead of the official one
    assert tr.get("/api/school-calendar").json()["terms"] == []
    bad = head.put("/school/api/calendar", json={"calendar": {"terms": []}})
    assert bad.status_code == 400
    cal = {"year": "1448هـ", "system": "quarter",
           "terms": [{"name": "الربع الأول", "start": "2026-08-30", "end": "2026-11-12"}],
           "events": [{"title": "إجازة المعهد", "start": "2026-12-20", "end": "2026-12-24", "kind": "holiday"}]}
    assert head.put("/school/api/calendar", json={"calendar": cal}).json()["calendar"]["system"] == "quarter"
    got = tr.get("/api/school-calendar").json()
    assert got["institute"] and got["terms"][0]["name"] == "الربع الأول" and "ربعي" in got["system"]
    assert ["2026-12-20", "2026-12-24", "إجازة المعهد"] in got["holidays"]
    # a school's principal has no institute calendar
    db.create_user("sch_head", PASSWORD, "أ. مدير")
    billing.create_school("مدرسة النور", "school_s", "sch_head")
    assert browser("sch_head").get("/school/api/calendar").status_code == 400
    assert "عيد" in "".join(e["title"] for e in browser("sch_head").get("/api/school-calendar").json()["events"])


def test_programmes_under_diploma_and_level():
    """An institute's order: sections under a diploma and a level; a short course stands alone; files carry the path."""
    import io
    import unicodedata
    db.create_user("dip_trainer", PASSWORD, "أ. مدرب")
    t = browser("dip_trainer")
    t.post("/profile/prefs", json={"audience": "trainer"})
    assert '"institute": true' in t.get("/classes").text
    g = t.post("/profile/question-bank/grades", json={"name": "شعبة 101", "diploma": "دبلوم الحاسب", "level": "المستوى الأول"}).json()["grade"]
    assert (g["diploma"], g["level"]) == ("دبلوم الحاسب", "المستوى الأول")
    c = t.post("/profile/question-bank/grades", json={"name": "دورة الإسعافات"}).json()["grade"]
    assert c["diploma"] == "" and c["level"] == ""
    # a level needs a diploma
    r = t.put(f"/profile/question-bank/grades/{c['id']}/place", json={"diploma": "", "level": "المستوى الثاني"}).json()
    assert r["level"] == ""
    tree = {x["name"]: x for x in t.get("/profile/question-bank").json()["grades"]}
    assert tree["شعبة 101"]["diploma"] == "دبلوم الحاسب" and tree["دورة الإسعافات"]["diploma"] == ""
    # the attendance report names the whole path
    t.put(f"/profile/classes/{g['id']}/students", json={"students": [{"name": "سعد"}]})
    pdf = t.post(f"/profile/classes/{g['id']}/attendance/export/pdf", json={"start": "2026-09-01", "end": "2026-09-30", "blank": True}).content
    text = unicodedata.normalize("NFKC", "".join(p.get_text() for p in pymupdf.open(stream=io.BytesIO(pdf).read(), filetype="pdf")))
    assert "دبلوم الحاسب" in text and "101" in text
    assert t.put("/profile/question-bank/grades/99999/place", json={"diploma": "x"}).status_code == 404


def test_subjects_are_courses_for_trainers():
    t = terms.apply
    assert t("لا مواد", "institute") == "لا مقررات" and t("مادة واحدة", "institute") == "مقرر واحد"
    assert t("3 مواد", "institute") == "3 مقررات" and t("لا مواد", "school") == "لا مواد"
    assert t("المادة وخصائصها", "institute") == "المادة وخصائصها"  # matter, in a science lesson, stays


def test_ready_calendar_for_an_institute():
    db.create_user("cal_head", PASSWORD, "أ. مدير")
    billing.create_school("معهد التقويم", "school_s", "cal_head", "institute")
    h = browser("cal_head")
    q = h.get("/school/api/calendar/template", params={"system": "quarter", "start": "2026-09-02"}).json()["calendar"]
    assert [x["name"] for x in q["terms"]] == ["الربع الأول", "الربع الثاني", "الربع الثالث", "الربع الرابع"]
    assert q["terms"][0]["start"] == "2026-08-30"  # the week's Sunday
    assert q["terms"][0]["end"] == "2026-11-12"  # 11 weeks, ending on a Thursday
    assert q["terms"][1]["start"] == "2026-11-22"  # after a week's break
    assert any("اليوم الوطني" in e["title"] for e in q["events"]) and any(e["title"] == "إجازة بعد الربع الأول" for e in q["events"])
    s = h.get("/school/api/calendar/template", params={"system": "semester", "start": "2026-08-30"}).json()["calendar"]
    assert len(s["terms"]) == 2 and s["system"] == "semester"
    assert h.get("/school/api/calendar").json()["calendar"]["terms"] == []  # a draft until the manager saves it
    saved = h.put("/school/api/calendar", json={"calendar": q}).json()["calendar"]
    assert len(saved["terms"]) == 4 and saved["system"] == "quarter"
    assert h.get("/school/api/calendar/template", params={"system": "x", "start": "2026-09-02"}).status_code == 400


def test_institute_plans_of_their_own():
    import billing as _b
    import db as _db
    from conftest import PASSWORD as _PW, browser as _br
    assert _b.plans_for("institute") == ("inst_s", "inst_m", "inst_l") and "inst_s" not in _b.plans_for("school")
    _db.create_user("ipl_head", _PW, "أ. مدير")
    _db.create_user("ipl_head2", _PW, "أ. مدير")
    s = _b.create_school("معهد", "inst_s", "ipl_head", "institute")
    assert s["seats"] == 5 and _b.get_school(s["id"])["name_plan"] == "باقة المعهد الصغيرة"
    try:
        _b.create_school("مدرسة", "inst_m", "ipl_head2", "school"); assert False
    except _b.BillingError:
        pass
    page = _br("ipl_head").get("/pricing").text
    assert 'id="institutes"' in page and "390" in page and "باقة المعهد الكبيرة" in page
