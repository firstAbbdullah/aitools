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
    r = c.post("/auth/register", json={"username": "aud_student", "password": PASSWORD, "audience": "student"})
    assert r.status_code == 200, r.text
    signed = browser("aud_student")
    assert re.search(r'server = \{[^}]*"audience": "student"', signed.get("/").text)
    r = signed.post("/profile/prefs", json={"theme": "dark"})
    assert r.json()["prefs"] == {"theme": "dark", "audience": "student"}  # appearance does not wipe the kind
    assert signed.post("/profile/prefs", json={"audience": "teacher"}).json()["prefs"]["audience"] == "teacher"
    assert signed.post("/profile/prefs", json={"audience": "boss"}).json()["prefs"]["audience"] == "teacher"
    assert re.search(r'name="audience" value="teacher" checked', signed.get("/profile").text)


def test_hidden_tools_still_work():
    c = _fresh()
    c.post("/auth/register", json={"username": "aud_staff", "password": PASSWORD, "audience": "staff"})
    signed = browser("aud_staff")
    assert signed.get("/").status_code == 200 and 'data-tool-tab="study_timer"' in signed.get("/").text
