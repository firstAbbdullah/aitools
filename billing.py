"""Plans, activation codes and school accounts.

Payment happens outside the site (a bank transfer); the admin then issues an activation code that the teacher types in
«الملف ← اشتراكي». A school account is made by the admin: its principal invites the teachers with a link, up to the
plan's seats, and every member gets the teacher plan while the school's year lasts.

Nothing is locked until the admin turns the paywall on (setting «paywall» = "1"): with it off, `can_use` answers yes for
everyone and the plans only show on the pricing page and in the profile.
"""
import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

import db

log = logging.getLogger("billing")

TRIAL_DAYS = 14
YEAR_DAYS = 365
MAX_CODES_AT_ONCE = 50
MAX_NOTE = 120
MAX_SCHOOL_NAME = 120

# what the teacher plan opens (the file tools stay free for everyone)
TEACHER_FEATURES = ("صفوفي وإدارة الصفوف: الطلاب والغياب والدرجات والشهادات", "الألعاب التفاعلية كلها", "لوحة الشرف",
                    "بنك الأسئلة", "ملف الإنجاز")
FREE_FEATURES = ("أدوات PDF كلها: دمج وتقسيم وضغط وتحويل وترقيم", "تحويل Word و Excel والعروض والصور إلى PDF",
                 "جداول المدربين ومنظّم Excel", "حاسبة المعدل ومؤقت المذاكرة ومخطط الاختبارات", "معدّ الدروس وموزّع المنهج")

PLANS = {
    "teacher": {"name": "باقة المعلم", "price": 99, "first_price": 89, "kind": "user", "covers": ("teacher", "portfolio")},
    "portfolio": {"name": "ملف الإنجاز", "price": 49, "kind": "user", "covers": ("portfolio",)},
    "school_s": {"name": "باقة المدرسة الصغيرة", "price": 790, "seats": 15, "kind": "school"},
    "school_m": {"name": "باقة المدرسة المتوسطة", "price": 1690, "seats": 40, "kind": "school"},
    "school_l": {"name": "باقة المدرسة الكبيرة", "price": 2790, "seats": 80, "kind": "school"},
    # institutes have fewer trainers: plans of their own (an institute made on a school plan before keeps it)
    "inst_s": {"name": "باقة المعهد الصغيرة", "price": 390, "seats": 5, "kind": "school", "for": "institute"},
    "inst_m": {"name": "باقة المعهد المتوسطة", "price": 890, "seats": 15, "kind": "school", "for": "institute"},
    "inst_l": {"name": "باقة المعهد الكبيرة", "price": 1990, "seats": 40, "kind": "school", "for": "institute"},
}
USER_PLANS = tuple(k for k, v in PLANS.items() if v["kind"] == "user")
SCHOOL_PLANS = tuple(k for k, v in PLANS.items() if v["kind"] == "school")


def plans_for(kind: str) -> tuple:
    """The org plans offered to a school or an institute (an institute on a school plan from before keeps it)."""
    return tuple(k for k in SCHOOL_PLANS if PLANS[k].get("for", "school") == kind)


def _fits(plan: str, kind: str) -> bool:
    return plan in SCHOOL_PLANS and (kind == "institute" or PLANS[plan].get("for", "school") == "school")
FEATURES = ("teacher", "portfolio")

# roles inside a school: the seats of a plan count the teachers only; the principal and a few staff are outside them
ROLES = {"principal": "مدير المدرسة", "vice": "وكيل", "counselor": "مرشد طلابي", "teacher": "معلم"}
# an institute (معهد أو مركز تدريب) is the same account with its own words: trainers, trainees, courses
KINDS = {"school": "مدرسة", "institute": "معهد"}
INSTITUTE_ROLES = {"principal": "مدير المعهد", "vice": "مشرف التدريب", "counselor": "منسق شؤون المتدربين", "teacher": "مدرب"}
WORDS = {  # what the pages and the messages call things in each kind
    "school": {"org": "المدرسة", "org_a": "مدرسة", "member": "معلم", "members": "المعلمين", "members_n": "المعلمون",
               "plan": "باقة المعلم", "head": "مدير المدرسة", "my": "إدارة المدرسة", "staff": "الوكلاء والمرشدين"},
    "institute": {"org": "المعهد", "org_a": "معهد", "member": "مدرب", "members": "المدربين", "members_n": "المدربون",
                  "plan": "باقة المعلم والمدرب", "head": "مدير المعهد", "my": "إدارة المعهد", "staff": "المشرفين والمنسقين"},
}


def kind_of(s) -> str:
    s = dict(s) if s is not None and not isinstance(s, dict) else s
    return "institute" if s and s.get("kind") == "institute" else "school"


def roles(kind: str) -> dict:
    return INSTITUTE_ROLES if kind == "institute" else ROLES


def plan_name(plan: str, kind: str) -> str:
    name = PLANS.get(plan, {}).get("name", plan)
    return name.replace("المدرسة", "المعهد") if kind == "institute" else name
STAFF_ROLES = ("vice", "counselor")
MAX_STAFF = 4  # vice-principals and counsellors together, besides the seats


class BillingError(ValueError):
    """A refusal worded for the user."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(d: datetime) -> str:
    return d.isoformat(timespec="seconds")


def _parse(v: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(v) if v else None
    except ValueError:
        return None


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def _new_code() -> str:
    raw = "".join(secrets.choice(db.RECOVERY_ALPHABET) for _ in range(16))
    return "-".join(raw[i:i + 4] for i in range(0, 16, 4))


# ---------- switches and the text shown on the pricing page ----------

def paywall_on() -> bool:
    return db.get_setting("paywall", "0") == "1"


def set_paywall(on: bool) -> None:
    db.set_setting("paywall", "1" if on else "0")


def pay_info() -> str:
    return db.get_setting("pay_info", "") or ""


def set_pay_info(text: str) -> None:
    db.set_setting("pay_info", (text or "").strip()[:1500])


def contact_info() -> str:
    """How to reach the platform's management (shown in the privacy policy and the terms)."""
    return db.get_setting("contact_info", "") or ""


def set_contact_info(text: str) -> None:
    db.set_setting("contact_info", (text or "").strip()[:300])


# ---------- the free trial ----------

def start_trial(uid: int) -> None:
    """The first time an account says it is a teacher, its two free weeks begin (once per account)."""
    with db.connect() as conn:
        conn.execute("UPDATE users SET trial_ends=? WHERE id=? AND trial_ends IS NULL", (_iso(_now() + timedelta(days=TRIAL_DAYS)), uid))


# ---------- what an account has ----------

def _school(conn, sid) -> dict | None:
    row = conn.execute("SELECT * FROM schools WHERE id=?", (sid,)).fetchone() if sid else None
    return dict(row) if row else None


def status(uid: int) -> dict:
    """Everything the profile shows: each feature's state, the account's subscriptions and its school."""
    now = _now()
    with db.connect() as conn:
        u = conn.execute("SELECT trial_ends, school_id, school_role FROM users WHERE id=?", (uid,)).fetchone()
        if not u:
            raise LookupError("user not found")
        subs = [dict(r) for r in conn.execute("SELECT id, plan, starts, ends FROM subscriptions WHERE user_id=? ORDER BY ends DESC", (uid,))]
        school = _school(conn, u["school_id"])
        orgs = _orgs(conn, uid)
    # the personal subscription and each school's or institute's are separate: any one that is active opens the features
    live = [o for o in orgs if (_parse(o["ends"]) or now) > now]
    best_org = max(live, key=lambda o: o["ends"]) if live else None
    access = {}
    for feat in FEATURES:
        best = None
        for s in subs:
            ends = _parse(s["ends"])
            if ends and ends > now and feat in PLANS.get(s["plan"], {}).get("covers", ()):
                best = max(best or ends, ends)
        state = {"active": bool(best), "until": _iso(best) if best else None, "via": "plan" if best else None}
        school_ends = _parse(best_org["ends"]) if best_org else None
        if school_ends and school_ends > now and not best:
            state = {"active": True, "until": best_org["ends"], "via": "school"}
        trial = _parse(u["trial_ends"])
        if not state["active"] and trial and trial > now:
            state = {"active": True, "until": u["trial_ends"], "via": "trial"}
        access[feat] = state
    return {
        "paywall": paywall_on(),
        "access": access,
        "trial_ends": u["trial_ends"],
        "subscriptions": [dict(s, name=PLANS.get(s["plan"], {}).get("name", s["plan"]),
                               active=(_parse(s["ends"]) or now) > now) for s in subs],
        "school": {"id": school["id"], "name": school["name"], "ends": school["ends"], "role": u["school_role"],
                   "kind": kind_of(school), "role_name": roles(kind_of(school)).get(u["school_role"], ""),
                   "active": (_parse(school["ends"]) or now) > now} if school else None,
        "orgs": [dict(o, active=(_parse(o["ends"]) or now) > now, current=o["id"] == u["school_id"]) for o in orgs],
    }


def plan_labels() -> dict:
    """For the admin's users table: what opens each account's tools now, as {id: {"name", "via"}}.
    A personal plan first, then a school or institute, then the trial; an account with none has no entry."""
    now = _now()
    out = {}
    with db.connect() as conn:
        for r in conn.execute("SELECT id, trial_ends FROM users"):
            t = _parse(r["trial_ends"])
            if t and t > now:
                out[r["id"]] = {"name": "فترة تجربة", "via": "trial"}
        for r in conn.execute("""SELECT m.user_id, s.name, s.kind, s.ends FROM memberships m
                                 JOIN schools s ON s.id=m.school_id ORDER BY s.ends"""):
            e = _parse(r["ends"])
            if e and e > now:
                out[r["user_id"]] = {"name": r["name"], "via": kind_of(r)}
        for r in conn.execute("SELECT user_id, plan, ends FROM subscriptions ORDER BY ends"):
            e = _parse(r["ends"])
            if e and e > now:
                out[r["user_id"]] = {"name": PLANS.get(r["plan"], {}).get("name", r["plan"]), "via": "plan"}
    return out


def can_use(uid: int | None, feature: str) -> bool:
    """With the paywall off everything is open; with it on, a plan, the school or the trial must cover the feature."""
    if not paywall_on():
        return True
    if not uid:
        return False
    return status(uid)["access"].get(feature, {}).get("active", False)


# ---------- activation codes ----------

def make_codes(plan: str, count: int, note: str = "") -> list[str]:
    """New one-use codes for a plan; the codes are returned once, only their hashes are kept."""
    if plan not in USER_PLANS:
        raise BillingError("اختر باقة المعلم أو ملف الإنجاز.")
    count = max(1, min(MAX_CODES_AT_ONCE, int(count or 1)))
    note = (note or "").strip()[:MAX_NOTE]
    codes = [_new_code() for _ in range(count)]
    with db.connect() as conn:
        for c in codes:
            conn.execute("INSERT INTO activation_codes(code_hash, hint, plan, note, created_at) VALUES(?,?,?,?,?)",
                         (_hash(db._norm_code(c)), c[-4:], plan, note, _iso(_now())))
    log.info("%d activation code(s) issued for plan %s", count, plan)
    return codes


def list_codes(limit: int = 300) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("""SELECT c.id, c.hint, c.plan, c.note, c.created_at, c.used_at, u.username AS used_by
                               FROM activation_codes c LEFT JOIN users u ON u.id = c.used_by
                               ORDER BY c.id DESC LIMIT ?""", (limit,)).fetchall()
    return [dict(r, name=PLANS.get(r["plan"], {}).get("name", r["plan"])) for r in rows]


def delete_code(cid: int) -> bool:
    """Only a code nobody used yet can be withdrawn."""
    with db.connect() as conn:
        return conn.execute("DELETE FROM activation_codes WHERE id=? AND used_at IS NULL", (cid,)).rowcount > 0


def redeem(uid: int, code: str) -> dict:
    """Use a code: a year of its plan, added after any time already left on that plan."""
    norm = db._norm_code(code)
    if len(norm) != 16:
        raise BillingError("رمز التفعيل غير صحيح.")
    now = _now()
    with db.connect() as conn:
        row = conn.execute("SELECT id, plan, used_at FROM activation_codes WHERE code_hash=?", (_hash(norm),)).fetchone()
        if not row:
            raise BillingError("رمز التفعيل غير صحيح.")
        if row["used_at"]:
            raise BillingError("هذا الرمز استُخدم من قبل.")
        last = conn.execute("SELECT MAX(ends) AS e FROM subscriptions WHERE user_id=? AND plan=?", (uid, row["plan"])).fetchone()["e"]
        start = max(now, _parse(last) or now)
        ends = start + timedelta(days=YEAR_DAYS)
        if conn.execute("UPDATE activation_codes SET used_by=?, used_at=? WHERE id=? AND used_at IS NULL",
                        (uid, _iso(now), row["id"])).rowcount == 0:
            raise BillingError("هذا الرمز استُخدم من قبل.")
        conn.execute("INSERT INTO subscriptions(user_id, plan, starts, ends, code_id, created_at) VALUES(?,?,?,?,?,?)",
                     (uid, row["plan"], _iso(start), _iso(ends), row["id"], _iso(now)))
    log.info("activation code used: user id=%s plan=%s", uid, row["plan"])
    return {"plan": row["plan"], "name": PLANS[row["plan"]]["name"], "ends": _iso(ends)}


def list_subscriptions(limit: int = 500) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("""SELECT s.id, s.plan, s.starts, s.ends, u.username, u.full_name
                               FROM subscriptions s JOIN users u ON u.id = s.user_id ORDER BY s.ends DESC LIMIT ?""", (limit,)).fetchall()
    now = _now()
    return [dict(r, name=PLANS.get(r["plan"], {}).get("name", r["plan"]), active=(_parse(r["ends"]) or now) > now) for r in rows]


def cancel_subscription(sid: int) -> bool:
    with db.connect() as conn:
        return conn.execute("DELETE FROM subscriptions WHERE id=?", (sid,)).rowcount > 0


# ---------- school accounts ----------

def _user_by_name(conn, username: str):
    return conn.execute("SELECT id, username, school_id FROM users WHERE username=?", ((username or "").strip(),)).fetchone()


# ---------- memberships: one account can work in several schools and institutes ----------

def _orgs(conn, uid: int) -> list[dict]:
    """The account's schools and institutes, with its role in each (the current one first)."""
    rows = conn.execute("""SELECT s.id, s.name, s.kind, s.ends, m.role FROM memberships m JOIN schools s ON s.id=m.school_id
                           WHERE m.user_id=? ORDER BY s.id=(SELECT school_id FROM users WHERE id=?) DESC, m.joined_at""",
                        (uid, uid)).fetchall()
    out = []
    for r in rows:
        kind = kind_of(r)
        out.append({"id": r["id"], "name": r["name"], "kind": kind, "ends": r["ends"], "role": r["role"],
                    "role_name": roles(kind).get(r["role"], roles(kind)["teacher"]), "words": WORDS[kind]})
    return out


def orgs_of(uid: int) -> list[dict]:
    with db.connect() as conn:
        return _orgs(conn, uid)


def _member(conn, uid: int, sid: int, role: str) -> None:
    conn.execute("INSERT INTO memberships(user_id, school_id, role, joined_at) VALUES(?,?,?,?) "
                 "ON CONFLICT(user_id, school_id) DO UPDATE SET role=excluded.role", (uid, sid, role, _iso(_now())))
    conn.execute("UPDATE users SET school_id=?, school_role=? WHERE id=?", (sid, role, uid))  # the one just joined is current


def _settle(conn, uid: int) -> None:
    """After leaving: the current one stays if the account is still in it, else the next one, else none."""
    u = conn.execute("SELECT school_id FROM users WHERE id=?", (uid,)).fetchone()
    m = conn.execute("SELECT school_id, role FROM memberships WHERE user_id=? ORDER BY school_id=? DESC, joined_at LIMIT 1",
                     (uid, u["school_id"] if u else None)).fetchone()
    conn.execute("UPDATE users SET school_id=?, school_role=? WHERE id=?", (m["school_id"] if m else None, m["role"] if m else None, uid))


def switch_org(uid: int, sid: int) -> dict:
    """Make one of the account's schools or institutes the current one (its words, calendar and pages)."""
    with db.connect() as conn:
        m = conn.execute("SELECT role FROM memberships WHERE user_id=? AND school_id=?", (uid, sid)).fetchone()
        if not m:
            raise BillingError("لست عضوًا في هذه الجهة.")
        conn.execute("UPDATE users SET school_id=?, school_role=? WHERE id=?", (sid, m["role"], uid))
    return status(uid)


def _count(conn, sid: int, roles_: tuple) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM memberships WHERE school_id=? AND role IN ({','.join('?' * len(roles_))})",
                        (sid, *roles_)).fetchone()[0]


def create_school(name: str, plan: str, principal: str, kind: str = "school") -> dict:
    """Made by the admin for a school (or an institute) that paid: a year of the plan, with the given account as its head."""
    kind = kind if kind in KINDS else "school"
    w = WORDS[kind]
    name = " ".join((name or "").split())[:MAX_SCHOOL_NAME]
    if not name:
        raise BillingError(f"اكتب اسم {w['org']}.")
    if not _fits(plan, kind):
        raise BillingError("اختر الباقة.")
    with db.connect() as conn:
        p = _user_by_name(conn, principal)
        if not p:
            raise BillingError("لا يوجد حساب بهذا الاسم للمدير.")
        cur = conn.execute("INSERT INTO schools(name, plan, seats, ends, created_at, kind) VALUES(?,?,?,?,?,?)",
                           (name, plan, PLANS[plan]["seats"], _iso(_now() + timedelta(days=YEAR_DAYS)), _iso(_now()), kind))
        sid = cur.lastrowid
        _member(conn, p["id"], sid, "principal")
    log.info("school id=%s created (plan %s)", sid, plan)
    return get_school(sid)


def get_school(sid: int) -> dict | None:
    with db.connect() as conn:
        s = _school(conn, sid)
        if not s:
            return None
        members = [dict(r) for r in conn.execute("""SELECT u.id, u.username, u.full_name, m.role, u.last_login
                                                    FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.school_id=?
                                                    ORDER BY m.role='principal' DESC, u.full_name, u.username""", (sid,))]
    s.pop("invite_hash", None)
    s.pop("calendar", None)
    s.pop("timetable", None)
    s.pop("sections", None)
    now = _now()
    kind = kind_of(s)
    names = roles(kind)
    for m in members:
        m["role_name"] = names.get(m["role"], names["teacher"])
    return dict(s, kind=kind, words=WORDS[kind], roles=names, name_plan=plan_name(s["plan"], kind), members=members,
                used=sum(m["role"] == "teacher" for m in members), staff=sum(m["role"] in STAFF_ROLES for m in members),
                max_staff=MAX_STAFF,
                active=(_parse(s["ends"]) or now) > now)


def list_schools() -> list[dict]:
    with db.connect() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM schools ORDER BY id DESC")]
    out = []
    for sid in ids:
        s = get_school(sid)
        principal = next((m for m in s["members"] if m["role"] == "principal"), None)
        out.append({k: s[k] for k in ("id", "name", "kind", "plan", "name_plan", "seats", "used", "ends", "active")} | {"principal": principal["username"] if principal else ""})
    return out


def update_school(sid: int, *, plan: str | None = None, extend: bool = False, name: str | None = None) -> dict:
    with db.connect() as conn:
        s = _school(conn, sid)
        if not s:
            raise LookupError("school not found")
        if plan is not None:
            if not _fits(plan, kind_of(s)):
                raise BillingError("اختر باقة المدرسة.")
            conn.execute("UPDATE schools SET plan=?, seats=? WHERE id=?", (plan, PLANS[plan]["seats"], sid))
        if extend:
            start = max(_now(), _parse(s["ends"]) or _now())
            conn.execute("UPDATE schools SET ends=? WHERE id=?", (_iso(start + timedelta(days=YEAR_DAYS)), sid))
        if name is not None and " ".join(name.split()):
            conn.execute("UPDATE schools SET name=? WHERE id=?", (" ".join(name.split())[:MAX_SCHOOL_NAME], sid))
    return get_school(sid)


def delete_school(sid: int) -> bool:
    """The teachers keep their accounts and everything in them; they only leave the school."""
    with db.connect() as conn:
        uids = [r["user_id"] for r in conn.execute("SELECT user_id FROM memberships WHERE school_id=?", (sid,))]
        conn.execute("DELETE FROM memberships WHERE school_id=?", (sid,))
        for uid in uids:
            _settle(conn, uid)
        return conn.execute("DELETE FROM schools WHERE id=?", (sid,)).rowcount > 0


def principal_school(uid: int) -> dict | None:
    """The school or institute this account runs, of its current one (the menu switches between them), or None."""
    with db.connect() as conn:
        u = conn.execute("""SELECT m.school_id FROM users u JOIN memberships m ON m.user_id=u.id AND m.school_id=u.school_id
                            WHERE u.id=? AND m.role='principal'""", (uid,)).fetchone()
    return get_school(u["school_id"]) if u else None


def new_invite(sid: int) -> str:
    """A fresh invite token for the school (the previous link stops working); only its hash is kept."""
    token = secrets.token_urlsafe(18)
    with db.connect() as conn:
        conn.execute("UPDATE schools SET invite_hash=? WHERE id=?", (_hash(token), sid))
    return token


def school_by_invite(token: str) -> dict | None:
    if not token or len(token) > 64:
        return None
    with db.connect() as conn:
        row = conn.execute("SELECT id FROM schools WHERE invite_hash=?", (_hash(token),)).fetchone()
    return get_school(row["id"]) if row else None


def join_school(uid: int, token: str) -> dict:
    s = school_by_invite(token)
    if not s:
        raise BillingError("رابط الدعوة غير صحيح أو تغيّر؛ اطلب رابطًا جديدًا من مدير المدرسة أو المعهد.")
    w = s["words"]
    if not s["active"]:
        raise BillingError("انتهى اشتراك هذا المعهد." if s["kind"] == "institute" else "انتهى اشتراك هذه المدرسة.")
    with db.connect() as conn:
        if conn.execute("SELECT 1 FROM memberships WHERE user_id=? AND school_id=?", (uid, s["id"])).fetchone():
            conn.execute("UPDATE users SET school_id=?, school_role=(SELECT role FROM memberships WHERE user_id=? AND school_id=?) WHERE id=?",
                         (s["id"], uid, s["id"], uid))
            return s
        if _count(conn, s["id"], ("teacher",)) >= s["seats"]:
            raise BillingError(f"اكتمل عدد {w['members']} في باقة {'هذا المعهد' if s['kind'] == 'institute' else 'هذه المدرسة'}.")
        _member(conn, uid, s["id"], "teacher")
    log.info("user id=%s joined school id=%s", uid, s["id"])
    return get_school(s["id"])


def leave_school(uid: int, sid: int | None = None) -> None:
    """Leave one school or institute (the current one when none is named); the others stay."""
    with db.connect() as conn:
        if sid is None:
            u = conn.execute("SELECT school_id FROM users WHERE id=?", (uid,)).fetchone()
            sid = u["school_id"] if u else None
        m = conn.execute("SELECT role FROM memberships WHERE user_id=? AND school_id=?", (uid, sid)).fetchone()
        if not m:
            return
        if m["role"] == "principal":
            w = WORDS[kind_of(_school(conn, sid))]
            raise BillingError(f"{w['head']} لا يخرج من {w['org']}؛ تواصل مع إدارة المنصة.")
        conn.execute("DELETE FROM memberships WHERE user_id=? AND school_id=?", (uid, sid))
        _settle(conn, uid)


def remove_member(sid: int, member_id: int) -> bool:
    with db.connect() as conn:
        gone = conn.execute("DELETE FROM memberships WHERE user_id=? AND school_id=? AND role!='principal'", (member_id, sid)).rowcount > 0
        if gone:
            _settle(conn, member_id)
        return gone


def set_role(sid: int, member_id: int, role: str) -> dict:
    """The principal names a member vice-principal, counsellor or teacher (a teacher needs a free seat)."""
    if role not in ("teacher",) + STAFF_ROLES:
        raise BillingError("دور غير معروف.")
    with db.connect() as conn:
        s = _school(conn, sid)
        m = conn.execute("SELECT role FROM memberships WHERE user_id=? AND school_id=?", (member_id, sid)).fetchone()
        if not s or not m or m["role"] == "principal":
            raise LookupError("member not found")
        w = WORDS[kind_of(s)]
        if m["role"] != role:
            if role == "teacher":
                if _count(conn, sid, ("teacher",)) >= s["seats"]:
                    raise BillingError(f"اكتمل عدد {w['members']} في الباقة.")
            elif m["role"] not in STAFF_ROLES and _count(conn, sid, STAFF_ROLES) >= MAX_STAFF:
                raise BillingError(f"الحد الأعلى لـ{w['staff']} {MAX_STAFF}.")
            conn.execute("UPDATE memberships SET role=? WHERE user_id=? AND school_id=?", (role, member_id, sid))
            conn.execute("UPDATE users SET school_role=? WHERE id=? AND school_id=?", (role, member_id, sid))
    return get_school(sid)


def public_plans() -> dict:
    """What the pricing page shows."""
    return {"plans": PLANS, "trial_days": TRIAL_DAYS, "teacher_features": TEACHER_FEATURES, "free_features": FREE_FEATURES,
            "pay_info": pay_info(), "paywall": paywall_on()}


# ---------- an institute's own year: quarters or semesters, set by its manager ----------

def org_of(uid: int) -> dict | None:
    """The account's current school or institute (id, kind, calendar), or None."""
    with db.connect() as conn:
        row = conn.execute("""SELECT s.id, s.kind, s.calendar, s.ends FROM users u JOIN schools s ON s.id=u.school_id
                              JOIN memberships m ON m.user_id=u.id AND m.school_id=s.id WHERE u.id=?""", (uid,)).fetchone()
    return dict(row) if row else None


def kind_for(uid: int | None) -> str:
    """'school' or 'institute' from the account's current school or institute; for an account in neither, from what it
    chose at sign-up (مدرب: an institute's words, معلم: a school's), else ''."""
    org = org_of(uid) if uid else None
    if org:
        return kind_of(org)
    if not uid:
        return ""
    aud = db.get_prefs(db.get_user(uid)).get("audience")
    return "institute" if aud == "trainer" else "school" if aud == "teacher" else ""


def org_calendar(sid: int) -> str | None:
    with db.connect() as conn:
        row = conn.execute("SELECT calendar FROM schools WHERE id=?", (sid,)).fetchone()
    return row["calendar"] if row else None


def set_org_calendar(sid: int, raw: str) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE schools SET calendar=? WHERE id=?", (raw, sid))
