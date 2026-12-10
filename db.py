"""SQLite storage for accounts and security settings (stdlib sqlite3, one short-lived connection per call)."""
import hashlib
import hmac
import logging
import os
import re
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

import storage

DB_PATH = storage.DATA_DIR / "platform.db"
PBKDF2_ITERATIONS = 240_000
DEV_PASSCODE = "admin123"  # development fallback only, used when ADMIN_PASSCODE is missing on first run
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-؀-ۿ]{3,32}$")
log = logging.getLogger("platform.db")
_init_lock = threading.Lock()
_ready = False

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_login TEXT
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    init()
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


# ---------- hashing ----------

def hash_secret(secret: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", secret.encode(), bytes.fromhex(salt), PBKDF2_ITERATIONS).hex()
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${digest}"


def verify_secret(secret: str, stored: str) -> bool:
    try:
        algo, iterations, salt, digest = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        calc = hashlib.pbkdf2_hmac("sha256", secret.encode(), bytes.fromhex(salt), int(iterations)).hex()
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(calc, digest)


# ---------- schema & settings ----------

def init() -> None:
    """Create tables and seed the admin passcode hash on first run."""
    global _ready
    if _ready:
        return
    with _init_lock:
        if _ready:
            return
        conn = sqlite3.connect(DB_PATH, timeout=10)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            _migrate(conn)
            reset = (os.getenv("ADMIN_PASSCODE_RESET") or "").strip()
            row = conn.execute("SELECT value FROM settings WHERE key='admin_passcode_hash'").fetchone()
            if row is None or reset:
                code = reset or (os.getenv("ADMIN_PASSCODE") or os.getenv("ADMIN_PASSWORD") or "").strip()
                is_default = not code
                if is_default:
                    code = DEV_PASSCODE
                    log.warning("ADMIN_PASSCODE is not set: seeded the development passcode. "
                                "Change it from the admin page or set ADMIN_PASSCODE before first deploy.")
                with conn:
                    _put(conn, "admin_passcode_hash", hash_secret(code))
                    _put(conn, "admin_passcode_default", "1" if is_default else "0")
                log.info("admin passcode %s from %s", "reset" if row is not None else "initialised",
                         "ADMIN_PASSCODE_RESET" if reset else "environment" if not is_default else "development default")
        finally:
            conn.close()
        _ready = True


USER_COLUMNS = {
    "organization": "TEXT NOT NULL DEFAULT ''",
    "logo_file": "TEXT",
    "is_active": "INTEGER NOT NULL DEFAULT 1",
}


def _migrate(conn) -> None:
    """Add columns introduced after the first release to an existing users table."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    with conn:
        for name, decl in USER_COLUMNS.items():
            if name not in have:
                conn.execute(f"ALTER TABLE users ADD COLUMN {name} {decl}")
                log.info("users table: added column %s", name)


def _put(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO settings(key, value, updated_at) VALUES(?,?,?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                 (key, value, _now()))


def get_setting(key: str, default: str | None = None) -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with connect() as conn:
        _put(conn, key, value)


# ---------- admin passcode ----------

def admin_passcode_hash() -> str:
    return get_setting("admin_passcode_hash") or ""


def check_admin_passcode(code: str) -> bool:
    return bool(code) and verify_secret(code, admin_passcode_hash())


def set_admin_passcode(code: str) -> None:
    with connect() as conn:
        _put(conn, "admin_passcode_hash", hash_secret(code))
        _put(conn, "admin_passcode_default", "0")
    log.info("admin passcode changed")


def admin_passcode_is_default() -> bool:
    return get_setting("admin_passcode_default", "0") == "1"


# ---------- users ----------

class AccountError(ValueError):
    pass


def validate_password(pw: str, label: str = "كلمة المرور") -> None:
    if len(pw) < 8:
        raise AccountError(f"يجب ألا يقل طول {label} عن 8 أحرف.")
    if len(pw) > 128:
        raise AccountError(f"طول {label} أكبر من المسموح.")


def _clean_name(value: str, limit: int = 80) -> str:
    return re.sub(r"\s+", " ", value or "").strip()[:limit]


def _check_username(username: str) -> str:
    username = (username or "").strip()
    if not USERNAME_RE.match(username):
        raise AccountError("اسم المستخدم يجب أن يكون من 3 إلى 32 حرفًا (حروف أو أرقام أو _ . -) دون مسافات.")
    return username


INACTIVE_MSG = "هذا الحساب معطّل، تواصل مع مسؤول المنصة."
USER_FIELDS = "id, username, full_name, organization, logo_file, is_active, created_at, last_login"


def create_user(username: str, password: str, full_name: str = "") -> dict:
    username = _check_username(username)
    full_name = _clean_name(full_name)
    validate_password(password)
    try:
        with connect() as conn:
            cur = conn.execute("INSERT INTO users(username, full_name, password_hash, created_at, last_login) VALUES(?,?,?,?,?)",
                               (username, full_name, hash_secret(password), _now(), _now()))
            uid = cur.lastrowid
    except sqlite3.IntegrityError:
        raise AccountError("اسم المستخدم مستخدم بالفعل، اختر اسمًا آخر.")
    log.info("user registered id=%s", uid)
    return get_user(uid)


def authenticate(username: str, password: str) -> dict | None:
    """Return the user on a correct password; raise AccountError when the account is disabled."""
    with connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE username=?", ((username or "").strip(),)).fetchone()
        if not row:
            verify_secret(password or "", hash_secret("timing-equaliser"))
            return None
        if not verify_secret(password or "", row["password_hash"]):
            return None
        if not row["is_active"]:
            raise AccountError(INACTIVE_MSG)
        conn.execute("UPDATE users SET last_login=? WHERE id=?", (_now(), row["id"]))
    return get_user(row["id"])


def get_user(uid) -> dict | None:
    with connect() as conn:
        row = conn.execute(f"SELECT {USER_FIELDS}, password_hash FROM users WHERE id=?", (uid,)).fetchone()
    return dict(row) if row else None


def list_users(limit: int = 1000) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(f"SELECT {USER_FIELDS} FROM users ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["has_logo"] = bool(d.pop("logo_file"))
        d["is_active"] = bool(d["is_active"])
        out.append(d)
    return out


def count_users() -> int:
    with connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def update_user(uid: int, *, username: str | None = None, full_name: str | None = None,
                organization: str | None = None, is_active: bool | None = None) -> dict:
    """Admin/profile edit: only the given fields change."""
    sets, args = [], []
    if username is not None:
        sets.append("username=?"); args.append(_check_username(username))
    if full_name is not None:
        sets.append("full_name=?"); args.append(_clean_name(full_name))
    if organization is not None:
        sets.append("organization=?"); args.append(_clean_name(organization, 120))
    if is_active is not None:
        sets.append("is_active=?"); args.append(1 if is_active else 0)
    if not get_user(uid):
        raise LookupError("user not found")
    if sets:
        try:
            with connect() as conn:
                conn.execute(f"UPDATE users SET {', '.join(sets)} WHERE id=?", (*args, uid))
        except sqlite3.IntegrityError:
            raise AccountError("اسم المستخدم مستخدم بالفعل، اختر اسمًا آخر.")
        log.info("user id=%s updated: %s", uid, ", ".join(x.split("=")[0] for x in sets))
    return get_user(uid)


def set_password(uid: int, password: str) -> None:
    """Reset a password; the new hash also invalidates the user's existing sessions."""
    validate_password(password)
    with connect() as conn:
        if conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_secret(password), uid)).rowcount == 0:
            raise LookupError("user not found")
    log.info("password reset for user id=%s", uid)


def set_logo(uid: int, filename: str | None) -> str | None:
    """Store the logo file name and return the previous one (so the caller can delete it)."""
    with connect() as conn:
        row = conn.execute("SELECT logo_file FROM users WHERE id=?", (uid,)).fetchone()
        if not row:
            raise LookupError("user not found")
        conn.execute("UPDATE users SET logo_file=? WHERE id=?", (filename, uid))
    return row["logo_file"]


def delete_user(uid: int) -> tuple[bool, str | None]:
    """Delete a user; returns (deleted, logo file name to remove)."""
    with connect() as conn:
        row = conn.execute("SELECT logo_file FROM users WHERE id=?", (uid,)).fetchone()
        if not row:
            return False, None
        conn.execute("DELETE FROM users WHERE id=?", (uid,))
    return True, row["logo_file"]
