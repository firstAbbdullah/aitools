"""مراجعة المدير: the teacher sends their school portfolio to their school; the principal or the vice reads it,
writes a note on any element and marks it «معتمد» or «يحتاج استكمال»; the teacher sees both on their page.

Nothing is shown to the school before the teacher sends it, and a teacher who withdraws it, or leaves the school,
is no longer listed. The portfolio read is always the one saved in the account (portfolio_share)."""
import json
from datetime import datetime, timezone

import db
import portfolio_school
import portfolio_share

STATUSES = {"sent": "بانتظار المراجعة", "approved": "معتمد", "needs": "يحتاج استكمال"}
REVIEWERS = ("principal", "vice")
MAX_NOTE = 600


class ReviewError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(text) -> str:
    lines = [" ".join(l.split()) for l in str(text or "").replace("\r", "").split("\n")]
    return "\n".join(l for l in lines if l).strip()[:MAX_NOTE]


def _notes(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    keys = ("general", *portfolio_school.TITLES)
    return {k: v for k in keys if (v := _clean(raw.get(k)))}


def _row(conn, uid: int, sid: int):
    return conn.execute("SELECT * FROM portfolio_reviews WHERE user_id=? AND school_id=?", (uid, sid)).fetchone()


def _member(conn, uid: int, sid: int) -> bool:
    return bool(conn.execute("SELECT 1 FROM memberships WHERE user_id=? AND school_id=?", (uid, sid)).fetchone())


def _out(row, names: dict | None = None) -> dict | None:
    if not row:
        return None
    try:
        notes = json.loads(row["notes"] or "{}")
    except ValueError:
        notes = {}
    return {"status": row["status"], "status_name": STATUSES.get(row["status"], ""), "notes": notes if isinstance(notes, dict) else {},
            "sent_at": row["sent_at"], "reviewed_at": row["reviewed_at"],
            "reviewer": (names or {}).get(row["reviewed_by"], "")}


def _name(conn, uid) -> str:
    if not uid:
        return ""
    r = conn.execute("SELECT full_name, username FROM users WHERE id=?", (uid,)).fetchone()
    return (r["full_name"] or r["username"]) if r else ""


# ---------------------------------------------------------------- the teacher

def mine(uid: int, sid: int | None) -> dict | None:
    if not sid:
        return None
    with db.connect() as conn:
        row = _row(conn, uid, sid)
        return _out(row, {row["reviewed_by"]: _name(conn, row["reviewed_by"])} if row else None)


def send(uid: int, sid: int | None) -> dict:
    """Sent (again): waiting for review; the notes of an earlier review stay for the teacher to follow."""
    if not sid:
        raise ReviewError("حسابك ليس في مدرسة؛ انضم إلى مدرستك أولًا برابط الدعوة من مديرها.")
    got = portfolio_share.get_state(uid)
    if not got or not any((p or {}).get("files") or (p or {}).get("note") for p in (got["state"].get("standards") or {}).values()):
        raise ReviewError("ملف الإنجاز فارغ؛ أضف شواهد أولًا.")
    with db.connect() as conn:
        if not _member(conn, uid, sid):
            raise ReviewError("حسابك ليس في هذه المدرسة.")
        if _row(conn, uid, sid):
            conn.execute("UPDATE portfolio_reviews SET status='sent', sent_at=? WHERE user_id=? AND school_id=?", (_now(), uid, sid))
        else:
            conn.execute("INSERT INTO portfolio_reviews (user_id, school_id, status, sent_at) VALUES (?,?,'sent',?)", (uid, sid, _now()))
    return mine(uid, sid)


def withdraw(uid: int, sid: int | None) -> None:
    if sid:
        with db.connect() as conn:
            conn.execute("DELETE FROM portfolio_reviews WHERE user_id=? AND school_id=?", (uid, sid))


# ---------------------------------------------------------------- the principal or the vice

def listing(sid: int) -> list[dict]:
    """The teachers who sent their portfolio, still members of the school, the ones waiting first."""
    with db.connect() as conn:
        rows = conn.execute("""SELECT r.*, u.full_name, u.username FROM portfolio_reviews r
                               JOIN memberships m ON m.user_id=r.user_id AND m.school_id=r.school_id
                               JOIN users u ON u.id=r.user_id WHERE r.school_id=? AND u.is_active=1
                               ORDER BY r.status='sent' DESC, r.sent_at DESC""", (sid,)).fetchall()
    out = []
    for r in rows:
        c = portfolio_share.counts(r["user_id"])
        out.append({"id": r["user_id"], "name": r["full_name"] or r["username"], "status": r["status"],
                    "status_name": STATUSES.get(r["status"], ""), "sent_at": r["sent_at"], "reviewed_at": r["reviewed_at"],
                    "filled": sum(1 for v in c.values() if v), "files": sum(c.values()), "total": len(c)})
    return out


def opened(sid: int, uid: int) -> dict | None:
    """One sent portfolio for the reviewer: the teacher, the review, and what the link's page would show."""
    with db.connect() as conn:
        row = _row(conn, uid, sid)
        if not row or not _member(conn, uid, sid):
            return None
        teacher = conn.execute("SELECT id, full_name, username, organization FROM users WHERE id=? AND is_active=1", (uid,)).fetchone()
        if not teacher:
            return None
        review = _out(row, {row["reviewed_by"]: _name(conn, row["reviewed_by"])})
    return {"teacher": {"id": uid, "name": teacher["full_name"] or teacher["username"], "organization": teacher["organization"]},
            "review": review, "v": portfolio_share.view(uid)}


def decide(sid: int, uid: int, by: int, status: str, notes) -> dict:
    if status not in ("approved", "needs"):
        raise ReviewError("اختر «معتمد» أو «يحتاج استكمال».")
    clean = _notes(notes)
    if status == "needs" and not clean:
        raise ReviewError("اكتب ملاحظة واحدة على الأقل ليعرف المعلم ما يستكمله.")
    with db.connect() as conn:
        if not _row(conn, uid, sid) or not _member(conn, uid, sid):
            raise ReviewError("لم يُرسَل هذا الملف للمراجعة.")
        conn.execute("UPDATE portfolio_reviews SET status=?, notes=?, reviewed_by=?, reviewed_at=? WHERE user_id=? AND school_id=?",
                     (status, json.dumps(clean, ensure_ascii=False), by, _now(), uid, sid))
    return mine(uid, sid)


def file_allowed(sid: int, uid: int, fid: str) -> dict | None:
    with db.connect() as conn:
        if not _row(conn, uid, sid) or not _member(conn, uid, sid):
            return None
    return portfolio_share.file_allowed(uid, fid)


def waiting(sid: int) -> int:
    with db.connect() as conn:
        return conn.execute("""SELECT COUNT(*) FROM portfolio_reviews r JOIN memberships m ON m.user_id=r.user_id AND m.school_id=r.school_id
                               WHERE r.school_id=? AND r.status='sent'""", (sid,)).fetchone()[0]
