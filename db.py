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


def create_user(username: str, password: str, full_name: str = "") -> dict:
    username = (username or "").strip()
    full_name = re.sub(r"\s+", " ", full_name or "").strip()[:80]
    if not USERNAME_RE.match(username):
        raise AccountError("اسم المستخدم يجب أن يكون من 3 إلى 32 حرفًا (حروف أو أرقام أو _ . -) دون مسافات.")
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
    with connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE username=?", ((username or "").strip(),)).fetchone()
        if not row:
            verify_secret(password or "", hash_secret("timing-equaliser"))
            return None
        if not verify_secret(password or "", row["password_hash"]):
            return None
        conn.execute("UPDATE users SET last_login=? WHERE id=?", (_now(), row["id"]))
    return get_user(row["id"])


def get_user(uid) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT id, username, full_name, password_hash, created_at, last_login FROM users WHERE id=?",
                           (uid,)).fetchone()
    return dict(row) if row else None


def list_users(limit: int = 200) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT id, username, full_name, created_at, last_login FROM users ORDER BY id DESC LIMIT ?",
                            (limit,)).fetchall()
    return [dict(r) for r in rows]


def count_users() -> int:
    with connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def delete_user(uid: int) -> bool:
    with connect() as conn:
        return conn.execute("DELETE FROM users WHERE id=?", (uid,)).rowcount > 0
