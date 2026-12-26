"""One account in several schools and institutes: a membership in each, one of them current, and a personal plan apart."""
import billing
import db
from conftest import PASSWORD, browser

ACTIVATE = "/profile/plan/activate"


def _org(head: str, name: str, kind: str = "school") -> dict:
    db.create_user(head, PASSWORD, "أ. مدير")
    return billing.create_school(name, "school_s", head, kind)


def _join(head: str, user: str) -> None:
    link = browser(head).post("/school/api/invite", json={}).json()["link"]
    assert browser(user).post("/school/join/" + link.rsplit("/", 1)[1], json={}).status_code == 200


def test_member_of_two_schools_and_an_institute():
    a, b = _org("m_head_a", "متوسطة النور"), _org("m_head_b", "ثانوية الفجر")
    c = _org("m_head_c", "معهد المهارات", "institute")
    db.create_user("m_teacher", PASSWORD, "أ. سالم")
    for head in ("m_head_a", "m_head_b", "m_head_c"):
        _join(head, "m_teacher")
    t = browser("m_teacher")
    st = t.get("/profile/plan").json()
    assert [o["name"] for o in st["orgs"]][0] == "معهد المهارات"  # the last joined is the current one
    assert {o["name"] for o in st["orgs"]} == {"متوسطة النور", "ثانوية الفجر", "معهد المهارات"}
    assert next(o for o in st["orgs"] if o["kind"] == "institute")["role_name"] == "مدرب"
    # every head sees the teacher among the members, whichever is current
    for sid in (a["id"], b["id"], c["id"]):
        assert "m_teacher" in {m["username"] for m in billing.get_school(sid)["members"]}
    assert '"kind": "institute"' in t.get("/classes").text
    # switching makes the school's words and pages the account's
    r = t.post("/profile/org/switch", json={"school": a["id"]})
    assert r.status_code == 200 and r.json()["status"]["school"]["name"] == "متوسطة النور"
    assert '"kind": "institute"' not in t.get("/classes").text
    assert t.post("/profile/org/switch", json={"school": 999}).status_code == 400
    # leaving one keeps the others; leaving the current one moves to the next
    t.post("/profile/plan/leave-school", json={"school": b["id"]})
    assert {o["name"] for o in t.get("/profile/plan").json()["orgs"]} == {"متوسطة النور", "معهد المهارات"}
    t.post("/profile/plan/leave-school", json={})
    st = t.get("/profile/plan").json()
    assert [o["name"] for o in st["orgs"]] == ["معهد المهارات"] and st["school"]["name"] == "معهد المهارات"
    assert "m_teacher" not in {m["username"] for m in billing.get_school(a["id"])["members"]}


def test_head_of_one_teacher_in_another():
    _org("m_head_x", "مدرسة الأمل")
    y = _org("m_head_y", "معهد الإبداع", "institute")
    _join("m_head_y", "m_head_x")
    h = browser("m_head_x")  # current is the institute now, where they are a trainer
    assert h.post("/school/api/invite", json={}).status_code in (403, 404)
    x = next(o for o in h.get("/profile/plan").json()["orgs"] if o["role"] == "principal")
    h.post("/profile/org/switch", json={"school": x["id"]})
    assert h.post("/school/api/invite", json={}).status_code == 200
    assert h.post("/profile/plan/leave-school", json={"school": x["id"]}).status_code == 400  # the head stays
    # deleting the institute keeps the head's own school
    billing.delete_school(y["id"])
    assert [o["name"] for o in h.get("/profile/plan").json()["orgs"]] == ["مدرسة الأمل"]


def test_personal_plan_apart_from_the_school():
    billing.set_paywall(True)
    try:
        _org("m_head_p", "مدرسة الرواد")
        db.create_user("m_personal", PASSWORD, "أ. خالد")
        _join("m_head_p", "m_personal")
        st = browser("m_personal").get("/profile/plan").json()
        assert all(a["via"] == "school" for a in st["access"].values() if a["active"])
        code = billing.make_codes("teacher", 1)[0]
        assert browser("m_personal").post(ACTIVATE, json={"code": code}).status_code == 200
        st = browser("m_personal").get("/profile/plan").json()
        assert any(s["active"] for s in st["subscriptions"]) and st["orgs"]  # both kept, neither replaces the other
        assert st["access"]["teacher"]["via"] == "plan"
    finally:
        billing.set_paywall(False)


def test_old_single_membership_is_carried():
    s = _org("m_head_old", "مدرسة قديمة")
    db.create_user("m_old", PASSWORD, "أ. قديم")
    with db.connect() as conn:
        conn.execute("UPDATE users SET school_id=?, school_role='teacher' WHERE username='m_old'", (s["id"],))
        db._migrate(conn)
    assert "m_old" in {m["username"] for m in billing.get_school(s["id"])["members"]}


def test_portfolio_name_is_the_accounts():
    """One subscription, one teacher: the cover carries the account's name, and the name changes twice a year."""
    import io
    import re
    import pymupdf as fitz
    db.create_user("n_teacher", PASSWORD, "أ. سالم")
    t = browser("n_teacher")
    st = {"edition": "school", "cover": {"name": "شخص آخر", "school": "متوسطة النور"},
          "standards": {"s9": {"note": "قواعد الصف.", "files": []}}}
    r = t.post("/portfolio/api/build", json={"state": st, "outputs": [], "bundles": ["pdf"]}).json()
    pdf = t.get(f"/portfolio/api/build/{r['token']}/all-pdf").content
    import unicodedata
    text = unicodedata.normalize("NFKC", "".join(p.get_text() for p in fitz.open(stream=io.BytesIO(pdf).read(), filetype="pdf")))
    assert "شخص آخر" not in text and "سالم" in text
    assert re.search("يتغيّر مرتين في السنة", t.get("/portfolio/school").text)
    for name in ("أ. سالم محمد", "أ. سالم أحمد"):
        assert t.post("/profile", json={"full_name": name, "organization": ""}).status_code == 200
    r = t.post("/profile", json={"full_name": "أ. خالد", "organization": ""})
    assert r.status_code == 400 and "مرتين" in r.json()["detail"]
    assert t.post("/profile", json={"full_name": "أ. سالم أحمد", "organization": "متوسطة"}).status_code == 200  # same name
    with db.connect() as conn:
        uid = conn.execute("SELECT id FROM users WHERE username='n_teacher'").fetchone()[0]
    assert db.update_user(uid, full_name="أ. خالد")["full_name"] == "أ. خالد"  # the admin is not limited


def test_account_menu_without_duplicates():
    """The menu links each page once (the top bar holds the tools, files and workflows), and switches workplaces."""
    import re
    db.create_user("mnuhead", PASSWORD, "أ. مدير")
    db.create_user("mnuhead2", PASSWORD, "أ. مدير ثان")
    db.create_user("mnut", PASSWORD, "أ. معلم")
    billing.create_school("مدرسة الأولى", "school_s", "mnuhead", "school")
    billing.create_school("معهد الثاني", "school_s", "mnuhead2", "institute")
    t = browser("mnut")
    for h in ("mnuhead", "mnuhead2"):
        token = browser(h).post("/school/api/invite", json={}).json()["link"].rsplit("/", 1)[1]
        assert t.post("/school/join/" + token, json={}).status_code == 200
    page = t.get("/").text
    menu = page[page.index('id="account-dropdown"'):page.index('id="account-logout"')]
    links = re.findall(r'<a href="([^"]+)" role="menuitem"( class="m-only")?', menu)
    wide = [h for h, m in links if not m]
    assert wide == ["/classes", "/portfolio", "/profile", "/?tour=1"] and len(set(wide)) == len(wide)
    assert {h for h, m in links if m} == {"/", "/my-files", "/pipelines"}  # for a phone, where the top bar hides them
    assert "/profile#plan" not in menu and "إدارة المدرسة" not in menu  # a teacher manages nothing
    assert "مدرب · معهد الثاني" in menu and "التبديل إلى مدرسة الأولى" in menu  # the latest joined is current
    sid = int(re.search(r'data-org-switch="(\d+)"', menu).group(1))
    assert t.post("/profile/org/switch", json={"school": sid}).status_code == 200
    assert "التبديل إلى معهد الثاني" in t.get("/").text
    head = browser("mnuhead").get("/").text
    assert head.count("إدارة المدرسة</a>") == 1 and "التبديل إلى" not in head
