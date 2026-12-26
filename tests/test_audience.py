"""The home page by kind of use: chosen at sign-up, kept with the account, changed from the profile;
other tools hidden, never blocked."""
import re

import audience
from conftest import PASSWORD, browser
from tools import REGISTRY


def _fresh():
    c = browser()
    page = c.get("/")
    c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', page.text).group(1)
    return c


def test_every_card_says_who_it_is_for_and_the_data_organiser_is_for_everyone():
    html = _fresh().get("/").text
    cards = re.findall(r'<li class="tc [^"]*" data-aud="([^"]+)"', html)
    assert len(cards) == len(REGISTRY) + 1  # the tools and the portfolio
    assert audience.of("data_cleaner") == "staff student teacher"
    assert audience.of("portfolio") == "teacher" and "student" in audience.of("study_timer")
    assert "aud-bar" not in html and 'id="aud-show-all"' in html


def test_the_kind_chosen_at_sign_up_is_kept_and_can_be_changed():
    c = _fresh()
    r = c.post("/auth/register", json={"accept": True, "username": "aud_student", "password": PASSWORD, "audience": "trainer"})
    assert r.status_code == 200, r.text
    signed = browser("aud_student")
    assert re.search(r'server = \{[^}]*"audience": "trainer"', signed.get("/").text)
    r = signed.post("/profile/prefs", json={"theme": "dark"})
    assert r.json()["prefs"] == {"theme": "dark", "audience": "trainer"}  # appearance does not wipe the kind
    assert signed.post("/profile/prefs", json={"audience": "student"}).json()["prefs"]["audience"] == "trainer"  # no longer offered
    assert signed.post("/profile/prefs", json={"audience": "teacher"}).json()["prefs"]["audience"] == "teacher"
    assert signed.post("/profile/prefs", json={"audience": "boss"}).json()["prefs"]["audience"] == "teacher"
    assert re.search(r'name="audience" value="teacher" checked', signed.get("/profile").text)


def test_hidden_tools_still_work():
    c = _fresh()
    c.post("/auth/register", json={"accept": True, "username": "aud_staff", "password": PASSWORD, "audience": "teacher"})
    signed = browser("aud_staff")
    assert signed.get("/").status_code == 200 and 'data-tool-tab="study_timer"' in signed.get("/").text


def test_teacher_and_trainer_apart():
    """The sign-up asks معلم or مدرب: the same tools, the trainer with an institute's words and portfolio, until an
    organisation's words take over."""
    import billing
    import db
    c = _fresh()
    page = c.get("/").text
    assert 'value="teacher"' in page and 'value="trainer"' in page and 'value="student"' not in page and 'value="staff"' not in page and "معلم أو مدرب" not in page.split('name="audience"')[0][-400:]
    assert c.post("/auth/register", json={"accept": True, "username": "aud_trainer", "password": PASSWORD, "audience": "trainer"}).status_code == 200
    t = browser("aud_trainer")
    home = t.get("/").text
    assert "aud = 'teacher'" in home  # shown the teacher's tools
    assert '"kind": "institute"' in t.get("/classes").text
    assert t.get("/portfolio", follow_redirects=False).status_code == 200  # the institutes' edition
    with db.connect() as conn:
        uid = conn.execute("SELECT id, trial_ends FROM users WHERE username='aud_trainer'").fetchone()
    assert uid["trial_ends"]  # the two free weeks, like a teacher
    # a teacher: a school's words and the schools' portfolio
    t.post("/profile/prefs", json={"audience": "teacher"})
    assert '"kind": "institute"' not in t.get("/classes").text
    assert t.get("/portfolio", follow_redirects=False).status_code == 303
    # an organisation's words win over the choice
    t.post("/profile/prefs", json={"audience": "trainer"})
    db.create_user("aud_head", PASSWORD, "أ. مدير")
    s = billing.create_school("متوسطة النور", "school_s", "aud_head")
    with db.connect() as conn:
        billing._member(conn, uid["id"], s["id"], "teacher")
    assert '"kind": "institute"' not in t.get("/classes").text
