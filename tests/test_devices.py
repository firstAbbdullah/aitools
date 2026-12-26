"""An account is open on a few devices at once: a new sign-in signs the oldest out, and the admin sees accounts where
that keeps happening."""
import db
from conftest import PASSWORD, browser
from test_billing import _admin as admin


def test_new_device_signs_out_the_oldest_and_the_admin_is_told():
    db.create_user("dvuser", PASSWORD, "أ. جهاز")
    a, b = browser("dvuser"), browser("dvuser")
    assert a.get("/profile/devices").status_code == 200 and b.get("/profile/devices").status_code == 200
    c = browser("dvuser")  # a third device: the first is signed out, the other two stay
    assert a.get("/profile/devices").status_code == 401
    d = c.get("/profile/devices").json()
    assert d["max"] == 2 and len(d["devices"]) == 2 and sum(x["current"] for x in d["devices"]) == 1
    assert b.get("/profile/devices").status_code == 200
    browser("dvuser"); browser("dvuser")  # two more evictions: three in all, an account to look at
    adm = admin()
    shared = adm.get("/admin/api/devices").json()["shared"]
    assert any(x["username"] == "dvuser" and x["n"] >= 3 for x in shared)


def test_sign_out_other_devices_and_the_limit():
    db.create_user("dvuser2", PASSWORD, "أ. جهاز")
    a, b = browser("dvuser2"), browser("dvuser2")
    assert b.post("/profile/devices/sign-out-others").json()["ok"]
    assert a.get("/profile/devices").status_code == 401
    assert [x["current"] for x in b.get("/profile/devices").json()["devices"]] == [True]
    adm = admin()
    assert adm.post("/admin/api/devices", json={"max": 3}).json()["max"] == 3
    try:
        x, y = browser("dvuser2"), browser("dvuser2")  # b, x and y fit within three
        assert b.get("/profile/devices").status_code == 200 and len(y.get("/profile/devices").json()["devices"]) == 3
    finally:
        adm.post("/admin/api/devices", json={"max": 2})
    # signing out ends this device only
    b.post("/auth/logout")
    assert b.get("/profile/devices").status_code == 401
