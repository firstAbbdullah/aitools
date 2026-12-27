"""The school portfolio kept in the account, evidence added from the phone, and a link (with a QR code) to view it.

* The state of «ملف الإنجاز للمدارس» of a signed-in teacher lives here (it used to stay in the browser tab), so the
  teacher continues it from any device through the year.
* «أضف شاهدًا»: a file uploaded from the phone goes straight into one of the eleven elements.
* The link opens a page with the cover details and the eleven elements, their notes and their evidence, read live
  from the saved state (only files really the owner's), and the last PDF the teacher made for it. It can carry a
  password, and the teacher stops it whenever they like."""
from __future__ import annotations

import io
import json
import secrets
from datetime import datetime, timezone

import db
import portfolio
import portfolio_evidence as ev
import portfolio_school

MAX_STATE = 400_000          # bytes of JSON: eleven elements of 40 files each fit many times over
EDITIONS = ("school",)
TOKEN_LEN = 22
PASS_MAX = 64
PDF_NAME = "share-portfolio.pdf"


class ShareError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- the saved state

def get_state(uid: int, edition: str = "school") -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT state, updated_at FROM portfolio_states WHERE user_id=? AND edition=?",
                           (uid, edition)).fetchone()
    if not row:
        return None
    try:
        state = json.loads(row["state"])
    except ValueError:
        return None
    return {"state": state, "updated_at": row["updated_at"]} if isinstance(state, dict) else None


def put_state(uid: int, state, base: str | None = None, edition: str = "school") -> str:
    """Saves the page's state; returns its new time. `base`, the time the page last read, guards against
    overwriting what another device (the phone) added since: then ShareError('stale')."""
    if edition not in EDITIONS or not isinstance(state, dict) or state.get("edition") != edition:
        raise ShareError("بيانات غير صالحة.")
    raw = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode()) > MAX_STATE:
        raise ShareError("ملف الإنجاز أكبر من المسموح حفظه.")
    with db.connect() as conn:
        row = conn.execute("SELECT updated_at FROM portfolio_states WHERE user_id=? AND edition=?", (uid, edition)).fetchone()
        if row and base is not None and base != row["updated_at"]:
            raise ShareError("stale")
        # a second within the same second still moves forward: the time is what the pages compare
        now = _now()
        if row and now <= row["updated_at"]:
            now = _bump(row["updated_at"])
        conn.execute("INSERT INTO portfolio_states(user_id, edition, state, updated_at) VALUES(?,?,?,?) "
                     "ON CONFLICT(user_id, edition) DO UPDATE SET state=excluded.state, updated_at=excluded.updated_at",
                     (uid, edition, raw, now))
    return now


def _bump(ts: str) -> str:
    from datetime import timedelta
    return (datetime.fromisoformat(ts) + timedelta(seconds=1)).isoformat(timespec="seconds")


def blank_state() -> dict:
    return {"edition": "school", "at": "personal", "personal": [],
            "standards": {k: {"note": "", "files": []} for k in portfolio_school.TITLES},
            "cover": {}, "logo": None, "bundles": ["pdf"]}


def add_evidence(uid: int, key: str, meta: dict, title: str) -> int:
    """A file just uploaded (meta from portfolio_evidence.store) joins element `key`; returns how many it has."""
    if key not in portfolio_school.TITLES:
        raise ShareError("اختر العنصر.")
    got = get_state(uid)
    state = got["state"] if got else blank_state()
    stds = state.setdefault("standards", {})
    part = stds.get(key) if isinstance(stds.get(key), dict) else {"note": "", "files": []}
    files = part.get("files") if isinstance(part.get("files"), list) else []
    if len(files) >= portfolio_school.MAX_PER_STANDARD:
        raise ShareError(f"وصل هذا العنصر إلى الحد ({portfolio_school.MAX_PER_STANDARD} شاهدًا).")
    files.append({"id": meta["id"], "name": meta["name"], "ext": meta["ext"], "size": meta.get("size", 0),
                  "title": portfolio.t(title, 160) or portfolio.t(meta["name"].rsplit(".", 1)[0], 160) or "شاهد"})
    part["files"] = files
    stds[key] = part
    put_state(uid, state)
    return len(files)


def counts(uid: int) -> dict:
    """Evidence per element in the saved state (for the phone page)."""
    got = get_state(uid)
    stds = (got or {}).get("state", {}).get("standards", {}) if got else {}
    return {k: len((stds.get(k) or {}).get("files") or []) for k in portfolio_school.TITLES}


# ---------------------------------------------------------------- the link

def share_of(uid: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM portfolio_shares WHERE user_id=?", (uid,)).fetchone()
    return dict(row) if row else None


def create_share(uid: int, password: str | None) -> dict:
    """The teacher's link (one per account): a new token each time it is made, so an old link stops."""
    password = (password or "").strip()
    if len(password) > PASS_MAX:
        raise ShareError("رمز المرور طويل.")
    if password and len(password) < 4:
        raise ShareError("رمز المرور 4 أحرف على الأقل.")
    token = secrets.token_urlsafe(16)[:TOKEN_LEN]
    with db.connect() as conn:
        conn.execute("INSERT INTO portfolio_shares(user_id, token, pass_hash, created_at) VALUES(?,?,?,?) "
                     "ON CONFLICT(user_id) DO UPDATE SET token=excluded.token, pass_hash=excluded.pass_hash, "
                     "created_at=excluded.created_at, views=0, last_view=NULL",
                     (uid, token, db.hash_secret(password) if password else None, _now()))
    return share_of(uid)


def set_password(uid: int, password: str | None) -> dict | None:
    password = (password or "").strip()
    if password and not 4 <= len(password) <= PASS_MAX:
        raise ShareError("رمز المرور من 4 إلى 64 حرفًا.")
    with db.connect() as conn:
        conn.execute("UPDATE portfolio_shares SET pass_hash=? WHERE user_id=?",
                     (db.hash_secret(password) if password else None, uid))
    return share_of(uid)


def stop_share(uid: int) -> None:
    pdf = pdf_path(uid)
    with db.connect() as conn:
        conn.execute("DELETE FROM portfolio_shares WHERE user_id=?", (uid,))
    if pdf:
        pdf.unlink(missing_ok=True)


def pdf_path(uid: int):
    base = ev.PORTFOLIO_DIR / f"u{int(uid)}"
    p = base / PDF_NAME
    return p if p.is_file() and not p.is_symlink() else None


def save_pdf(uid: int, content: bytes, pages: int | None) -> None:
    import tempfiles
    base = ev.PORTFOLIO_DIR / f"u{int(uid)}"
    base.mkdir(parents=True, exist_ok=True)
    tempfiles.write_atomic(base / PDF_NAME, content)
    with db.connect() as conn:
        conn.execute("UPDATE portfolio_shares SET pdf_file=?, pdf_at=?, pdf_pages=? WHERE user_id=?",
                     (PDF_NAME, _now(), pages, uid))


def find(token: str) -> dict | None:
    if not isinstance(token, str) or not 10 <= len(token) <= 40 or not token.replace("-", "").replace("_", "").isalnum():
        return None
    with db.connect() as conn:
        row = conn.execute("SELECT s.*, u.is_active, u.full_name, u.organization, u.username FROM portfolio_shares s "
                           "JOIN users u ON u.id=s.user_id WHERE s.token=?", (token,)).fetchone()
    if not row or not row["is_active"]:
        return None
    return dict(row)


def mark_view(uid: int) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE portfolio_shares SET views=views+1, last_view=? WHERE user_id=?", (_now(), uid))


def view(uid: int) -> dict:
    """What the link's page shows: the cover, the personal files and each element with evidence, only files that are
    really the owner's (the saved list is checked against their storage, as at build)."""
    owner = ev.Owner.user(uid)
    got = get_state(uid)
    state = got["state"] if got else blank_state()
    stds = portfolio_school.standards(state.get("standards"), owner)
    personal = portfolio._owned(state.get("personal"), owner, "personal", portfolio.MAX_PERSONAL)
    cover = state.get("cover") if isinstance(state.get("cover"), dict) else {}
    parts = []
    for i, (key, title, about, _h) in enumerate(portfolio_school.STANDARDS, 1):
        part = stds[key]
        parts.append({"n": i, "key": key, "title": title, "about": about, "note": part["note"],
                      "files": [dict(f, kind=ev.kind_of(f["ext"])) for f in part["files"]]})
    return {"cover": {k: portfolio.t(cover.get(k), 90) for k in ("specialty", "school", "stage", "office", "year")},
            "personal": [dict(f, kind=ev.kind_of(f["ext"])) for f in personal], "parts": parts,
            "updated_at": got["updated_at"] if got else None,
            "filled": sum(1 for p in parts if p["files"] or p["note"])}


def file_allowed(uid: int, fid: str) -> dict | None:
    """A file the link's page may serve: listed in the saved portfolio and really the owner's."""
    v = view(uid)
    for f in v["personal"] + [f for p in v["parts"] for f in p["files"]]:
        if f["id"] == fid:
            return ev.info(ev.Owner.user(uid), fid)
    return None


def qr_svg(url: str) -> str:
    import segno
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=6, border=2, dark="#14261c", xmldecl=False, svgns=True)
    return buf.getvalue().decode()


def qr_png(url: str) -> bytes:
    import segno
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="png", scale=12, border=3, dark="#14261c")
    return buf.getvalue()
