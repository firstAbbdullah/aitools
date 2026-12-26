"""Ratings (shown on a tool's card from three, hidden by the admin), suggestions, invitations and the tour."""
import billing
import db
import feedback
from conftest import PASSWORD, browser
from test_billing import _admin


def test_ratings_shown_from_three_and_hidden_by_the_admin():
    clients = []
    for i, stars in enumerate((5, 4, 3)):
        db.create_user(f"rt{i}", PASSWORD, "أ. مقيّم")
        c = browser(f"rt{i}")
        assert c.post("/api/ratings/grade_calculator", json={"stars": stars, "comment": "مفيدة"}).json()["ok"]
        clients.append(c)
        if i == 1:
            assert "grade_calculator" not in feedback.summary()  # two: not shown yet
    assert feedback.summary()["grade_calculator"] == {"avg": 4.0, "n": 3}
    assert "★ 4.0" in browser().get("/").text
    assert clients[0].post("/api/ratings/grade_calculator", json={"stars": 9}).status_code == 400
    assert browser().post("/api/ratings/grade_calculator", json={"stars": 5}).status_code == 401
    assert clients[0].post("/api/ratings/no_such_tool", json={"stars": 5}).status_code == 404
    a = _admin()
    uid = db.authenticate("rt2", PASSWORD)["id"]
    a.post("/admin/api/feedback", json={"hide": {"user_id": uid, "tool_id": "grade_calculator", "hidden": True}})
    assert "grade_calculator" not in feedback.summary()  # two left: under the line
    a.post("/admin/api/feedback", json={"hide": {"user_id": uid, "tool_id": "grade_calculator", "hidden": False}})
    a.post("/admin/api/feedback", json={"public": False})
    try:
        assert feedback.summary() == {} and "★ 4.0" not in browser().get("/").text
        assert a.get("/admin/api/feedback").json()["summary"]  # the admin still sees them
    finally:
        a.post("/admin/api/feedback", json={"public": True})


def test_suggestions_reach_the_admin():
    g = browser()
    assert g.post("/api/suggestions", json={"text": "أداة لجدول المناوبة", "page": "/"}).json()["ok"]
    assert g.post("/api/suggestions", json={"text": " "}).status_code == 400
    a = _admin()
    s = next(x for x in a.get("/admin/api/feedback").json()["suggestions"] if x["text"] == "أداة لجدول المناوبة")
    a.post("/admin/api/feedback", json={"suggestion": {"id": s["id"], "done": True}})
    assert next(x for x in a.get("/admin/api/feedback").json()["suggestions"] if x["id"] == s["id"])["done"] == 1


def test_an_invitee_who_subscribes_earns_the_subscriber_a_discount():
    db.create_user("inviter", PASSWORD, "أ. داعٍ")
    inviter = browser("inviter")
    inv = inviter.get("/profile/invites").json()
    assert inv["link"].endswith("/?ref=" + inv["code"]) and not inv["eligible"]
    with db.connect() as conn:  # the inviter is a subscriber
        uid = conn.execute("SELECT id FROM users WHERE username='inviter'").fetchone()[0]
        conn.execute("INSERT INTO subscriptions(user_id, plan, starts, ends, created_at) VALUES(?,?,?,?,?)",
                     (uid, "teacher", "2026-01-01T00:00:00+00:00", "2027-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"))
    g = browser()
    r = g.post("/auth/register", json={"accept": True, "username": "invitee", "password": PASSWORD, "ref": inv["code"]})
    assert r.status_code == 200
    assert inviter.get("/profile/invites").json()["joined"] == 1
    code = billing.make_codes("teacher", 1, "")[0] if hasattr(billing, "make_codes") else None
    if code is None:
        a = _admin()
        code = a.post("/admin/api/billing/codes", json={"plan": "teacher", "count": 1}).json()["codes"][0]
    assert g.post("/profile/plan/activate", json={"code": code}).status_code == 200
    d = inviter.get("/profile/invites").json()
    assert d["subscribed"] == 1 and d["discounts"] == 1 and d["eligible"]
    a = _admin()
    assert any(x["username"] == "inviter" for x in a.get("/admin/api/feedback").json()["discounts"])
    assert a.post("/admin/api/feedback", json={"use_discount": uid}).json()["ok"]
    assert inviter.get("/profile/invites").json()["discounts"] == 0
    assert a.post("/admin/api/feedback", json={"use_discount": uid}).status_code == 400
    # one's own code earns nothing
    assert not feedback.link_invited(uid, inv["code"])


def test_tour_once_per_account():
    db.create_user("tourer", PASSWORD, "أ. جديد")
    c = browser("tourer")
    assert "window.MJ_TOUR = true" in c.get("/").text
    assert c.post("/profile/tour-done", json={}).json()["ok"]
    assert "window.MJ_TOUR = true" not in c.get("/").text
    assert "window.MJ_TOUR" not in browser().get("/").text
