"""What users tell us: tool ratings (seen by all, hidden by the admin when needed), suggestions, and invitations
(a subscriber whose invitee subscribes earns 50% off their own renewal)."""
import secrets
from datetime import datetime, timezone

import db

MIN_SHOWN = 3          # a tool's stars show on its card from this many ratings
MAX_COMMENT = 400
MAX_SUGGESTION = 1500
REF_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
PAID = ("teacher", "portfolio")  # personal plans; a school's plan is not redeemed by its members


class FeedbackError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------- ratings ----------

def ratings_public() -> bool:
    return db.get_setting("ratings_public", "1") == "1"


def set_ratings_public(on: bool) -> None:
    db.set_setting("ratings_public", "1" if on else "0")


def rate(uid: int, tool_id: str, stars, comment: str = "") -> dict:
    try:
        stars = int(stars)
    except (TypeError, ValueError):
        stars = 0
    if not 1 <= stars <= 5:
        raise FeedbackError("اختر من نجمة إلى خمس نجوم.")
    comment = " ".join((comment or "").split())[:MAX_COMMENT]
    now = _now()
    with db.connect() as conn:
        conn.execute("""INSERT INTO tool_ratings(user_id, tool_id, stars, comment, hidden, created_at, updated_at) VALUES(?,?,?,?,0,?,?)
                        ON CONFLICT(user_id, tool_id) DO UPDATE SET stars=excluded.stars, comment=excluded.comment, updated_at=excluded.updated_at""",
                     (uid, tool_id, stars, comment, now, now))
    return mine(uid, tool_id)


def mine(uid: int, tool_id: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT stars, comment FROM tool_ratings WHERE user_id=? AND tool_id=?", (uid, tool_id)).fetchone()
    return dict(row) if row else None


def mine_all(uid: int) -> dict:
    with db.connect() as conn:
        return {r["tool_id"]: r["stars"] for r in conn.execute("SELECT tool_id, stars FROM tool_ratings WHERE user_id=?", (uid,))}


def summary(public_only: bool = True) -> dict:
    """{tool: {"avg", "n"}} from the ratings the admin has not hidden; empty when the admin hides them all."""
    if public_only and not ratings_public():
        return {}
    with db.connect() as conn:
        rows = conn.execute("SELECT tool_id, AVG(stars) AS a, COUNT(*) AS n FROM tool_ratings WHERE hidden=0 GROUP BY tool_id").fetchall()
    return {r["tool_id"]: {"avg": round(r["a"], 1), "n": r["n"]} for r in rows if not public_only or r["n"] >= MIN_SHOWN}


def all_ratings(limit: int = 500) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("""SELECT r.user_id, r.tool_id, r.stars, r.comment, r.hidden, r.updated_at, u.username, u.full_name
                               FROM tool_ratings r JOIN users u ON u.id=r.user_id ORDER BY r.updated_at DESC LIMIT ?""", (limit,)).fetchall()
    return [dict(r) for r in rows]


def hide_rating(uid: int, tool_id: str, hidden: bool) -> bool:
    with db.connect() as conn:
        return conn.execute("UPDATE tool_ratings SET hidden=? WHERE user_id=? AND tool_id=?", (1 if hidden else 0, uid, tool_id)).rowcount > 0


# ---------- suggestions ----------

def suggest(uid: int | None, text: str, page: str = "") -> None:
    text = (text or "").strip()[:MAX_SUGGESTION]
    if len(text) < 3:
        raise FeedbackError("اكتب اقتراحك.")
    with db.connect() as conn:
        conn.execute("INSERT INTO suggestions(user_id, text, page, created_at) VALUES(?,?,?,?)", (uid, text, (page or "")[:120], _now()))
        conn.execute("DELETE FROM suggestions WHERE id NOT IN (SELECT id FROM suggestions ORDER BY id DESC LIMIT 2000)")


def suggestions() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("""SELECT s.id, s.text, s.page, s.done, s.created_at, u.username, u.full_name
                               FROM suggestions s LEFT JOIN users u ON u.id=s.user_id ORDER BY s.done, s.id DESC LIMIT 500""").fetchall()
    return [dict(r) for r in rows]


def mark_suggestion(sid: int, done: bool | None) -> None:
    with db.connect() as conn:
        if done is None:
            conn.execute("DELETE FROM suggestions WHERE id=?", (sid,))
        else:
            conn.execute("UPDATE suggestions SET done=? WHERE id=?", (1 if done else 0, sid))


# ---------- invitations ----------

def ref_code(uid: int) -> str:
    with db.connect() as conn:
        row = conn.execute("SELECT ref_code FROM users WHERE id=?", (uid,)).fetchone()
        if row and row["ref_code"]:
            return row["ref_code"]
        while True:
            code = "".join(secrets.choice(REF_ALPHABET) for _ in range(8))
            if not conn.execute("SELECT 1 FROM users WHERE ref_code=?", (code,)).fetchone():
                break
        conn.execute("UPDATE users SET ref_code=? WHERE id=?", (code, uid))
    return code


def link_invited(uid: int, code: str) -> bool:
    """At sign-up: the new account remembers who invited it (never itself)."""
    code = (code or "").strip().lower()
    if not code or len(code) > 16:
        return False
    with db.connect() as conn:
        row = conn.execute("SELECT id FROM users WHERE ref_code=?", (code,)).fetchone()
        if not row or row["id"] == uid:
            return False
        conn.execute("UPDATE users SET referred_by=? WHERE id=? AND referred_by IS NULL", (row["id"], uid))
    return True


def _paid_ever(conn, uid: int) -> bool:
    return bool(conn.execute(f"SELECT 1 FROM subscriptions WHERE user_id=? AND plan IN ({','.join('?' * len(PAID))}) LIMIT 1",
                             (uid, *PAID)).fetchone())


def on_subscribed(uid: int) -> int | None:
    """After an invited account's first paid activation: its inviter, if a subscriber, earns one 50% renewal discount."""
    with db.connect() as conn:
        row = conn.execute("SELECT referred_by FROM users WHERE id=?", (uid,)).fetchone()
        ref = row["referred_by"] if row else None
        if not ref or not _paid_ever(conn, ref):
            return None
        if conn.execute("INSERT OR IGNORE INTO referral_rewards(referred_id, referrer_id, created_at) VALUES(?,?,?)",
                        (uid, ref, _now())).rowcount == 0:
            return None
    return ref


def invites(uid: int) -> dict:
    with db.connect() as conn:
        joined = conn.execute("SELECT COUNT(*) FROM users WHERE referred_by=?", (uid,)).fetchone()[0]
        subscribed = conn.execute("SELECT COUNT(*) FROM referral_rewards WHERE referrer_id=?", (uid,)).fetchone()[0]
        unused = conn.execute("SELECT COUNT(*) FROM referral_rewards WHERE referrer_id=? AND used_at IS NULL", (uid,)).fetchone()[0]
        eligible = _paid_ever(conn, uid)
    return {"code": ref_code(uid), "joined": joined, "subscribed": subscribed, "discounts": unused, "eligible": eligible}


def discounts_due() -> list[dict]:
    """For the admin: subscribers with 50% renewal discounts earned and not yet used."""
    with db.connect() as conn:
        rows = conn.execute("""SELECT r.referrer_id AS user_id, COUNT(*) AS n, u.username, u.full_name
                               FROM referral_rewards r JOIN users u ON u.id=r.referrer_id WHERE r.used_at IS NULL
                               GROUP BY r.referrer_id ORDER BY MIN(r.created_at)""").fetchall()
    return [dict(r) for r in rows]


def use_discount(uid: int) -> bool:
    with db.connect() as conn:
        row = conn.execute("SELECT referred_id FROM referral_rewards WHERE referrer_id=? AND used_at IS NULL ORDER BY created_at LIMIT 1",
                           (uid,)).fetchone()
        if not row:
            return False
        conn.execute("UPDATE referral_rewards SET used_at=? WHERE referred_id=?", (_now(), row["referred_id"]))
    return True
