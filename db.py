"""SQLite storage for accounts and security settings (stdlib sqlite3, one short-lived connection per call)."""
import hashlib
import json
import hmac
import logging
import os
import re
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import passwords
import storage

DB_PATH = storage.DATA_DIR / "platform.db"
PBKDF2_ITERATIONS = 240_000
DEV_PASSCODE = "admin123"  # development fallback only, used when ADMIN_PASSCODE is missing on first run
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-؀-ۿ]{3,32}$")
log = logging.getLogger("platform.db")
_init_lock = threading.Lock()
_ready = False

SCHEMA = """
CREATE TABLE IF NOT EXISTS schools (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    plan TEXT NOT NULL,
    seats INTEGER NOT NULL,
    ends TEXT NOT NULL,
    invite_hash TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memberships (
    user_id INTEGER NOT NULL,
    school_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    joined_at TEXT NOT NULL,
    PRIMARY KEY (user_id, school_id)
);
CREATE INDEX IF NOT EXISTS memberships_school ON memberships(school_id);
CREATE TABLE IF NOT EXISTS activation_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code_hash TEXT NOT NULL UNIQUE,
    hint TEXT NOT NULL,
    plan TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    used_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    used_at TEXT
);
CREATE TABLE IF NOT EXISTS subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    plan TEXT NOT NULL,
    starts TEXT NOT NULL,
    ends TEXT NOT NULL,
    code_id INTEGER,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS subscriptions_user ON subscriptions(user_id);
CREATE TABLE IF NOT EXISTS password_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tool_ratings (
    user_id INTEGER NOT NULL,
    tool_id TEXT NOT NULL,
    stars INTEGER NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    hidden INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, tool_id)
);
CREATE TABLE IF NOT EXISTS suggestions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    text TEXT NOT NULL,
    page TEXT NOT NULL DEFAULT '',
    done INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS referral_rewards (
    referred_id INTEGER PRIMARY KEY,
    referrer_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    used_at TEXT
);
CREATE INDEX IF NOT EXISTS referral_rewards_referrer ON referral_rewards(referrer_id);
CREATE TABLE IF NOT EXISTS portfolio_states (
    user_id INTEGER NOT NULL,
    edition TEXT NOT NULL,
    state TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, edition)
);
CREATE TABLE IF NOT EXISTS portfolio_shares (
    user_id INTEGER PRIMARY KEY,
    token TEXT NOT NULL UNIQUE,
    pass_hash TEXT,
    pdf_file TEXT,
    pdf_at TEXT,
    pdf_pages INTEGER,
    created_at TEXT NOT NULL,
    views INTEGER NOT NULL DEFAULT 0,
    last_view TEXT
);
CREATE TABLE IF NOT EXISTS portfolio_reviews (
    user_id INTEGER NOT NULL,
    school_id INTEGER NOT NULL,
    status TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '{}',
    sent_at TEXT NOT NULL,
    reviewed_by INTEGER,
    reviewed_at TEXT,
    PRIMARY KEY (user_id, school_id)
);
CREATE INDEX IF NOT EXISTS portfolio_reviews_school ON portfolio_reviews(school_id);
-- the lesson builder's smart preparation: daily uses and the lessons it prepared (lesson_ai.py)
CREATE TABLE IF NOT EXISTS lesson_ai_uses (
    user_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    lessons INTEGER NOT NULL DEFAULT 0,
    again INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, day)
);
CREATE TABLE IF NOT EXISTS lesson_ai_cache (
    ref TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    pack TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS student_reports (
    user_id INTEGER NOT NULL,
    grade_id INTEGER NOT NULL,
    student_id TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    views INTEGER NOT NULL DEFAULT 0,
    last_view TEXT,
    PRIMARY KEY (grade_id, student_id)
);
CREATE TABLE IF NOT EXISTS deletion_requests (
    user_id INTEGER PRIMARY KEY,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    tool_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    fmt TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    size INTEGER NOT NULL,
    position INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS user_files_owner ON user_files(user_id, position);
CREATE TABLE IF NOT EXISTS user_tool_data (
    user_id INTEGER NOT NULL,
    tool_id TEXT NOT NULL,
    data TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, tool_id)
);
CREATE TABLE IF NOT EXISTS user_drafts (
    user_id INTEGER NOT NULL,
    tool_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    data TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, tool_id)
);
CREATE TABLE IF NOT EXISTS user_pipelines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    definition TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_run TEXT
);
CREATE INDEX IF NOT EXISTS user_pipelines_owner ON user_pipelines(user_id);
CREATE TABLE IF NOT EXISTS user_folders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS user_folders_owner ON user_folders(user_id);
CREATE TABLE IF NOT EXISTS share_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    file_id INTEGER NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    hint TEXT NOT NULL,
    pass_hash TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    downloads INTEGER NOT NULL DEFAULT 0,
    last_access TEXT
);
CREATE INDEX IF NOT EXISTS share_links_owner ON share_links(user_id, file_id);
CREATE TABLE IF NOT EXISTS user_devices (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    ip TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    last_seen TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS user_devices_owner ON user_devices(user_id, last_seen);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    event TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    ip TEXT NOT NULL DEFAULT '',
    agent TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_log_owner ON audit_log(user_id, id);
CREATE TABLE IF NOT EXISTS portfolio_files (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    name TEXT NOT NULL,
    ext TEXT NOT NULL,
    size INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS portfolio_files_owner ON portfolio_files(user_id);
CREATE TABLE IF NOT EXISTS user_forms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    file_name TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    size INTEGER NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS user_forms_owner ON user_forms(user_id, kind);
CREATE TABLE IF NOT EXISTS qb_grades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    position INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS qb_grades_owner ON qb_grades(user_id, position);
CREATE TABLE IF NOT EXISTS qb_subjects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    grade_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    data TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS qb_subjects_owner ON qb_subjects(user_id, grade_id);
-- the shared banks (shared_bank.py): «بنك منجزي» the admin publishes, its drafts, and each school's bank; a subject's JSON
CREATE TABLE IF NOT EXISTS bank_public (
    catalog TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bank_drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    catalog TEXT NOT NULL,
    term TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    data TEXT NOT NULL,
    created_at TEXT NOT NULL
);
-- the ready question files shipped in bank_seed/ that were already added as drafts, so each is added once
CREATE TABLE IF NOT EXISTS bank_seeds (
    name TEXT PRIMARY KEY,
    added_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bank_school (
    school_id INTEGER NOT NULL,
    catalog TEXT NOT NULL,
    data TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (school_id, catalog)
);
CREATE TABLE IF NOT EXISTS class_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    grade_id INTEGER NOT NULL,
    student_id TEXT NOT NULL,
    day TEXT NOT NULL,
    kind TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS class_notes_grade ON class_notes(user_id, grade_id, day);
CREATE TABLE IF NOT EXISTS quizzes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    grade_id INTEGER NOT NULL,
    token TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    questions TEXT NOT NULL,
    show TEXT NOT NULL DEFAULT 'full',
    is_open INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS quizzes_grade ON quizzes(user_id, grade_id);
CREATE TABLE IF NOT EXISTS quiz_answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quiz_id INTEGER NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    answers TEXT NOT NULL,
    essay TEXT NOT NULL DEFAULT '{}',
    student_id TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (quiz_id, name_key)
);
CREATE TABLE IF NOT EXISTS class_docs (
    user_id INTEGER NOT NULL,
    grade_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    data TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (grade_id, kind)
);
CREATE TABLE IF NOT EXISTS class_attendance (
    user_id INTEGER NOT NULL,
    grade_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (grade_id, day)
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
            try:  # accounts and password hashes: owner-only (the -wal/-shm files inherit this mode)
                os.chmod(DB_PATH, 0o600)
            except OSError as exc:
                log.warning("could not restrict database permissions: %s", exc)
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
    "ui_prefs": "TEXT NOT NULL DEFAULT ''",
    "brand_at": "TEXT",  # when the name, organisation or logo last changed (files made before can be re-branded)
    "cleanup_days": "INTEGER NOT NULL DEFAULT 0",  # auto-cleanup of unorganised files and old drafts (0 = off)
    "cleanup_at": "TEXT",  # when the last cleanup ran
    "brand_colors": "TEXT",
    "recovery_hash": "TEXT",
    "name_changes": "TEXT",  # JSON list of when the full name was changed (two a year: one account, one teacher)
    "school_id": "INTEGER",  # the account's current school or institute (of its memberships; the menu switches it)
    "school_role": "TEXT",  # its role there: 'principal', 'vice', 'counselor' or 'teacher' (as in memberships)
    "ref_code": "TEXT",  # the account's invite code (made the first time its invite link is shown)
    "referred_by": "INTEGER",  # who invited this account (from their link, at sign-up)
    "trial_ends": "TEXT",  # end of the free trial of the teacher plan (set when the account first picks «معلم»)  # the hash of the account's recovery code (shown once, used if the password is forgotten)  # colours picked by hand from the logo (JSON {"primary", "secondary"}); NULL: the logo's own
}


SCHOOL_COLUMNS = {"kind": "TEXT", "calendar": "TEXT", "timetable": "TEXT", "sections": "TEXT"}  # 'school' or 'institute'; an institute's own year (JSON, set by its manager)
# the short quizzes: «فصلي بالجوال» (class) or «إلكتروني» (online) and its settings; one student's attempt
QUIZ_COLUMNS = {"mode": "TEXT NOT NULL DEFAULT 'class'", "settings": "TEXT NOT NULL DEFAULT '{}'"}
QUIZ_ANSWER_COLUMNS = {"status": "TEXT NOT NULL DEFAULT 'done'", "session": "TEXT", "started_at": "TEXT", "deadline": "TEXT",
                       "draft": "TEXT NOT NULL DEFAULT '{}'", "leaves": "INTEGER NOT NULL DEFAULT 0",
                       "attempt": "INTEGER NOT NULL DEFAULT 1", "history": "TEXT NOT NULL DEFAULT '[]'", "seed": "INTEGER"}
SUBJECT_COLUMNS = {"catalog": "TEXT NOT NULL DEFAULT ''"}  # the curriculum subject it is tied to (bank_catalog), '' if none
GRADE_COLUMNS = {"archived": "TEXT",
                 # an institute's order: the diploma and the level a section (شعبة) sits under; empty for a short course
                 "diploma": "TEXT NOT NULL DEFAULT ''", "level": "TEXT NOT NULL DEFAULT ''"}


def grade_label(g: dict) -> str:
    """«دبلوم الحاسب · المستوى الأول · شعبة 101» for a section under a diploma, else the name alone."""
    return " · ".join(x for x in ((g.get("diploma") or ""), (g.get("level") or ""), g.get("name") or "") if x)  # the school year a grade was archived in (ترحيل الصفوف); NULL: a grade of this year


def _migrate(conn) -> None:
    """Add columns introduced after the first release to existing tables."""
    for table, columns in (("users", USER_COLUMNS), ("user_files", FILE_COLUMNS), ("qb_grades", GRADE_COLUMNS), ("schools", SCHOOL_COLUMNS),
                           ("qb_subjects", SUBJECT_COLUMNS), ("quizzes", QUIZ_COLUMNS), ("quiz_answers", QUIZ_ANSWER_COLUMNS)):
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        with conn:
            for name, decl in columns.items():
                if name not in have:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
                    log.info("%s table: added column %s", table, name)
    with conn:  # one school per account came first: its membership is carried into the memberships table
        n = conn.execute("""INSERT OR IGNORE INTO memberships(user_id, school_id, role, joined_at)
                            SELECT u.id, u.school_id, COALESCE(u.school_role, 'teacher'), ? FROM users u
                            JOIN schools s ON s.id=u.school_id WHERE u.school_id IS NOT NULL""", (_now(),)).rowcount
        if n:
            log.info("memberships: carried %s from users.school_id", n)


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


# ---------- devices: each sign-in is one; an account is open on a few at most (account sharing) ----------
DEVICES_DEFAULT = 2
DEVICES_MAX = 10


def max_devices() -> int:
    try:
        return max(1, min(int(get_setting("max_devices") or DEVICES_DEFAULT), DEVICES_MAX))
    except ValueError:
        return DEVICES_DEFAULT


def device_add(uid: int, label: str, ip: str) -> tuple[str, int]:
    """A new signed-in device; past the limit the ones used longest ago are signed out. Returns (id, how many were)."""
    did = secrets.token_urlsafe(18)
    now = _now()
    with connect() as conn:
        conn.execute("INSERT INTO user_devices(id, user_id, label, ip, created_at, last_seen) VALUES(?,?,?,?,?,?)",
                     (did, uid, label[:80], ip[:60], now, now))
        extra = [r["id"] for r in conn.execute("SELECT id FROM user_devices WHERE user_id=? ORDER BY last_seen DESC, created_at DESC",
                                               (uid,)).fetchall()][max_devices():]
        for x in extra:
            conn.execute("DELETE FROM user_devices WHERE id=?", (x,))
    return did, len(extra)


def device_ok(uid: int, did: str) -> bool:
    """Still signed in on this device (and its last use, noted at most every ten minutes)."""
    with connect() as conn:
        row = conn.execute("SELECT last_seen FROM user_devices WHERE id=? AND user_id=?", (did, uid)).fetchone()
        if not row:
            return False
        try:
            stale = (datetime.now(timezone.utc) - datetime.fromisoformat(row["last_seen"])).total_seconds() > 600
        except ValueError:
            stale = True
        if stale:
            conn.execute("UPDATE user_devices SET last_seen=? WHERE id=?", (_now(), did))
    return True


def device_drop(uid: int, did: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM user_devices WHERE id=? AND user_id=?", (did, uid))


def devices_of(uid: int) -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute("SELECT id, label, ip, created_at, last_seen FROM user_devices WHERE user_id=? "
                                              "ORDER BY last_seen DESC", (uid,)).fetchall()]


def devices_keep_only(uid: int, did: str) -> int:
    with connect() as conn:
        return conn.execute("DELETE FROM user_devices WHERE user_id=? AND id<>?", (uid, did)).rowcount


def shared_accounts(days: int = 30, at_least: int = 3) -> list[dict]:
    """Accounts whose oldest device was signed out often lately: likely opened by more people than one."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    with connect() as conn:
        rows = conn.execute("""SELECT a.user_id, COUNT(*) AS n, MAX(a.created_at) AS last, COUNT(DISTINCT a.ip) AS places,
                               u.username, u.full_name FROM audit_log a JOIN users u ON u.id=a.user_id
                               WHERE a.event='device_evicted' AND a.created_at>=? GROUP BY a.user_id HAVING n>=?
                               ORDER BY n DESC LIMIT 100""", (since, at_least)).fetchall()
    return [dict(r) for r in rows]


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


def validate_password(pw: str, label: str = "كلمة المرور", username: str = "") -> None:
    """The strong-password policy (passwords.py); the message names the missing rule, never the password."""
    msg = passwords.problem(pw or "", username, label)
    if msg:
        raise AccountError(msg)


def _clean_name(value: str, limit: int = 80) -> str:
    return re.sub(r"\s+", " ", value or "").strip()[:limit]


def _check_username(username: str) -> str:
    username = (username or "").strip()
    if not USERNAME_RE.match(username):
        raise AccountError("اسم المستخدم يجب أن يكون من 3 إلى 32 حرفًا (حروف أو أرقام أو _ . -) دون مسافات.")
    return username


INACTIVE_MSG = "هذا الحساب معطّل، تواصل مع مسؤول المنصة."
USER_FIELDS = ("id, username, full_name, organization, logo_file, is_active, ui_prefs, brand_at, cleanup_days, cleanup_at, brand_colors, school_id, school_role, "
               "created_at, last_login")


def create_user(username: str, password: str, full_name: str = "") -> dict:
    username = _check_username(username)
    full_name = _clean_name(full_name)
    validate_password(password, username=username)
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
        d.pop("ui_prefs", None)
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


NAME_CHANGES_PER_YEAR = 2


def name_changes_left(uid: int) -> int:
    """How many more times the account can change its full name this year (its portfolio carries that name)."""
    with connect() as conn:
        row = conn.execute("SELECT name_changes FROM users WHERE id=?", (uid,)).fetchone()
    try:
        done = json.loads(row["name_changes"] or "[]") if row else []
    except ValueError:
        done = []
    since = (datetime.now(timezone.utc) - timedelta(days=365)).isoformat(timespec="seconds")
    return max(0, NAME_CHANGES_PER_YEAR - sum(1 for d in done if isinstance(d, str) and d >= since))


def change_full_name(uid: int, full_name: str) -> dict:
    """The profile's own name change: the first name is free, then twice in any year (the admin is not limited)."""
    user = get_user(uid)
    if not user:
        raise LookupError("user not found")
    new = _clean_name(full_name)
    if new == user["full_name"]:
        return user
    if user["full_name"]:
        if name_changes_left(uid) <= 0:
            raise AccountError("الاسم يظهر في ملف الإنجاز، ولذلك يتغيّر مرتين في السنة فقط. للتصحيح تواصل مع إدارة المنصة.")
        with connect() as conn:
            row = conn.execute("SELECT name_changes FROM users WHERE id=?", (uid,)).fetchone()
            try:
                done = json.loads(row["name_changes"] or "[]")
            except ValueError:
                done = []
            done = [d for d in done if isinstance(d, str)][-10:] + [_now()]
            conn.execute("UPDATE users SET name_changes=? WHERE id=?", (json.dumps(done), uid))
    return update_user(uid, full_name=new)


def set_password(uid: int, password: str) -> None:
    """Reset a password; the new hash also invalidates the user's existing sessions."""
    user = get_user(uid)
    if not user:
        raise LookupError("user not found")
    validate_password(password, username=user["username"])
    with connect() as conn:
        if conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_secret(password), uid)).rowcount == 0:
            raise LookupError("user not found")
        conn.execute("DELETE FROM password_requests WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM user_devices WHERE user_id=?", (uid,))  # its sessions end, so do its devices
    log.info("password reset for user id=%s", uid)


# ---------- forgotten passwords: a recovery code kept by the user, or a request the admin answers ----------
RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I to misread
MAX_PASSWORD_REQUESTS = 200


def _norm_code(code: str) -> str:
    return "".join(ch for ch in (code or "").upper() if ch in RECOVERY_ALPHABET)


def new_recovery_code(uid: int) -> str:
    """A fresh code (XXXX-XXXX-XXXX-XXXX) for the account; the previous one stops working. Only its hash is kept."""
    raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(16))
    with connect() as conn:
        if conn.execute("UPDATE users SET recovery_hash=? WHERE id=?", (hash_secret(raw), uid)).rowcount == 0:
            raise LookupError("user not found")
    log.info("recovery code issued for user id=%s", uid)
    return "-".join(raw[i:i + 4] for i in range(0, 16, 4))


def has_recovery_code(uid: int) -> bool:
    with connect() as conn:
        row = conn.execute("SELECT recovery_hash FROM users WHERE id=?", (uid,)).fetchone()
    return bool(row and row["recovery_hash"])


def recover_account(username: str, code: str) -> dict | None:
    """The active account whose recovery code this is, or None."""
    with connect() as conn:
        row = conn.execute("SELECT id, recovery_hash, is_active FROM users WHERE username=?", ((username or "").strip(),)).fetchone()
    code = _norm_code(code)
    if not row or not row["recovery_hash"] or len(code) != 16 or not verify_secret(code, row["recovery_hash"]):
        return None
    if not row["is_active"]:
        raise AccountError("هذا الحساب موقوف؛ تواصل مع إدارة المنصة.")
    return get_user(row["id"])


def add_password_request(uid: int, note: str) -> None:
    """One waiting request per account (a second one replaces its note); the list is capped."""
    with connect() as conn:
        conn.execute("DELETE FROM password_requests WHERE user_id=?", (uid,))
        conn.execute("INSERT INTO password_requests (user_id, note, created_at) VALUES (?, ?, ?)", (uid, (note or "")[:300], _now()))
        conn.execute("DELETE FROM password_requests WHERE id NOT IN (SELECT id FROM password_requests ORDER BY id DESC LIMIT ?)",
                     (MAX_PASSWORD_REQUESTS,))


def password_requests() -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT r.id, r.user_id, r.note, r.created_at, u.username, u.full_name, u.organization, u.is_active FROM password_requests r "
                            "JOIN users u ON u.id=r.user_id ORDER BY r.id DESC").fetchall()
    return [dict(r) for r in rows]


def drop_password_requests(uid: int | None = None, rid: int | None = None) -> None:
    with connect() as conn:
        if uid is not None:
            conn.execute("DELETE FROM password_requests WHERE user_id=?", (uid,))
        if rid is not None:
            conn.execute("DELETE FROM password_requests WHERE id=?", (rid,))


def set_logo(uid: int, filename: str | None) -> str | None:
    """Store the logo file name and return the previous one (so the caller can delete it)."""
    with connect() as conn:
        row = conn.execute("SELECT logo_file FROM users WHERE id=?", (uid,)).fetchone()
        if not row:
            raise LookupError("user not found")
        # colours picked from the old logo do not belong to a new one
        conn.execute("UPDATE users SET logo_file=?, brand_colors=NULL WHERE id=?", (filename, uid))
    return row["logo_file"]


def set_brand_colors(uid: int, colors: tuple[str, str | None] | None) -> None:
    """Store the colours picked from the logo (None: use the logo's own colours again)."""
    value = json.dumps({"primary": colors[0], "secondary": colors[1]}) if colors else None
    with connect() as conn:
        conn.execute("UPDATE users SET brand_colors=? WHERE id=?", (value, uid))


def brand_colors(user: dict) -> tuple[str, str | None] | None:
    """The user's picked colours, checked again on the way out (a damaged value means none)."""
    import branding
    try:
        return branding.parse_colors(json.loads(user.get("brand_colors") or "null"))
    except ValueError:
        return None


def delete_user(uid: int) -> tuple[bool, str | None]:
    """Delete a user; returns (deleted, logo file name to remove)."""
    with connect() as conn:
        row = conn.execute("SELECT logo_file FROM users WHERE id=?", (uid,)).fetchone()
        if not row:
            return False, None
        conn.execute("DELETE FROM users WHERE id=?", (uid,))
        conn.execute("DELETE FROM subscriptions WHERE user_id=?", (uid,))
        conn.execute("UPDATE activation_codes SET used_by=NULL WHERE used_by=?", (uid,))
        conn.execute("DELETE FROM user_tool_data WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM user_drafts WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM user_pipelines WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM user_folders WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM share_links WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM audit_log WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM portfolio_files WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM user_forms WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM qb_subjects WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM quiz_answers WHERE quiz_id IN (SELECT id FROM quizzes WHERE user_id=?)", (uid,))
        conn.execute("DELETE FROM quizzes WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM class_notes WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM class_docs WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM class_attendance WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM qb_grades WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM memberships WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM user_devices WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM password_requests WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM deletion_requests WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM portfolio_states WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM portfolio_shares WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM portfolio_reviews WHERE user_id=? OR reviewed_by=?", (uid, uid))
        conn.execute("DELETE FROM student_reports WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM tool_ratings WHERE user_id=?", (uid,))
        conn.execute("UPDATE suggestions SET user_id=NULL WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM referral_rewards WHERE referrer_id=?", (uid,))
        conn.execute("UPDATE users SET referred_by=NULL WHERE referred_by=?", (uid,))
    return True, row["logo_file"]


# ---------- a user asks for their account and data to be deleted; the admin does it (and their principal sees it) ----------

def request_deletion(uid: int, note: str) -> dict:
    with connect() as conn:
        conn.execute("INSERT OR REPLACE INTO deletion_requests(user_id, note, created_at) VALUES(?,?,?)", (uid, (note or "")[:300], _now()))
    return deletion_request(uid)


def deletion_request(uid: int) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT note, created_at FROM deletion_requests WHERE user_id=?", (uid,)).fetchone()
    return dict(row) if row else None


def cancel_deletion(uid: int) -> bool:
    with connect() as conn:
        return conn.execute("DELETE FROM deletion_requests WHERE user_id=?", (uid,)).rowcount > 0


def deletion_requests() -> list[dict]:
    with connect() as conn:
        rows = conn.execute("""SELECT d.user_id, d.note, d.created_at, u.username, u.full_name, u.organization, u.is_active
                               FROM deletion_requests d JOIN users u ON u.id=d.user_id ORDER BY d.created_at""").fetchall()
    return [dict(r) for r in rows]


def deletion_requested(uids) -> set:
    uids = [int(x) for x in uids]
    if not uids:
        return set()
    with connect() as conn:
        return {r[0] for r in conn.execute(f"SELECT user_id FROM deletion_requests WHERE user_id IN ({','.join('?' * len(uids))})", uids)}


# ---------- per-tool saved work (e.g. saved calculations) ----------
# the export request a saved file was made from, so it can be made again or reopened in its tool
# settings: the tool's options when the file was made; brand_at: the owner's brand_at when it was made (or re-branded)
# folder_id: one of the owner's folders (NULL = not in a folder); tags: JSON list of the owner's labels
FILE_COLUMNS = {"recipe": "TEXT", "settings": "TEXT", "brand_at": "TEXT", "folder_id": "INTEGER", "tags": "TEXT"}


MAX_TOOL_DATA = 256 * 1024


def get_tool_data(uid: int, tool_id: str) -> dict | None:
    import json
    with connect() as conn:
        row = conn.execute("SELECT data, updated_at FROM user_tool_data WHERE user_id=? AND tool_id=?", (uid, tool_id)).fetchone()
    if not row:
        return None
    try:
        return {"data": json.loads(row["data"]), "updated_at": row["updated_at"]}
    except ValueError:
        return None


def set_tool_data(uid: int, tool_id: str, data) -> str:
    import json
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode()) > MAX_TOOL_DATA:
        raise AccountError("حجم البيانات المحفوظة كبير جدًا؛ احذف بعض الحسابات القديمة.")
    now = _now()
    with connect() as conn:
        conn.execute("INSERT INTO user_tool_data (user_id, tool_id, data, updated_at) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT(user_id, tool_id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                     (uid, tool_id, raw, now))
    return now


# ---------- drafts: work in progress inside a tool, one per tool ----------

MAX_DRAFT = 1536 * 1024


def get_draft(uid: int, tool_id: str) -> dict | None:
    import json
    with connect() as conn:
        row = conn.execute("SELECT title, data, updated_at FROM user_drafts WHERE user_id=? AND tool_id=?", (uid, tool_id)).fetchone()
    if not row:
        return None
    try:
        return {"tool_id": tool_id, "title": row["title"], "data": json.loads(row["data"]), "updated_at": row["updated_at"]}
    except ValueError:
        return None


def list_drafts(uid: int) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT tool_id, title, updated_at, LENGTH(data) AS size FROM user_drafts WHERE user_id=? "
                            "ORDER BY updated_at DESC", (uid,)).fetchall()
    return [dict(r) for r in rows]


def set_draft(uid: int, tool_id: str, title: str, data) -> str:
    import json
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode()) > MAX_DRAFT:
        raise AccountError("المسودة أكبر من الحد المسموح (1.5 ميجابايت)؛ احذف بعض المحتوى أو صدّر الملف مباشرة.")
    now = _now()
    with connect() as conn:
        conn.execute("INSERT INTO user_drafts (user_id, tool_id, title, data, updated_at) VALUES (?, ?, ?, ?, ?) "
                     "ON CONFLICT(user_id, tool_id) DO UPDATE SET title=excluded.title, data=excluded.data, updated_at=excluded.updated_at",
                     (uid, tool_id, title, raw, now))
    return now


def delete_draft(uid: int, tool_id: str) -> bool:
    with connect() as conn:
        return conn.execute("DELETE FROM user_drafts WHERE user_id=? AND tool_id=?", (uid, tool_id)).rowcount > 0


# ---------- saved outputs ("ملفاتي وتنزيلاتي") ----------

FILE_FIELDS = ("id, name, tool_id, tool_name, fmt, size, position, created_at, recipe IS NOT NULL AS has_recipe, "
               "settings IS NOT NULL AS has_settings, brand_at, folder_id, tags")
MAX_SETTINGS = 8 * 1024
MAX_RECIPE = 1024 * 1024


def add_file(uid: int, name: str, tool_id: str, tool_name: str, fmt: str, stored_name: str, size: int,
             recipe: dict | None = None, settings: dict | None = None) -> dict:
    """New files go to the top of the user's list. `recipe` is the export request (kept only when small enough)."""
    import json
    raw = json.dumps(recipe, ensure_ascii=False, separators=(",", ":")) if recipe else None
    if raw and len(raw.encode()) > MAX_RECIPE:
        raw = None
    opts = json.dumps(settings, ensure_ascii=False, separators=(",", ":")) if settings else None
    if opts and len(opts.encode()) > MAX_SETTINGS:
        opts = None
    with connect() as conn:
        top = conn.execute("SELECT MIN(position) FROM user_files WHERE user_id=?", (uid,)).fetchone()[0]
        brand = conn.execute("SELECT brand_at FROM users WHERE id=?", (uid,)).fetchone()
        cur = conn.execute("INSERT INTO user_files(user_id, name, tool_id, tool_name, fmt, stored_name, size, position, created_at, recipe, settings, brand_at) "
                           "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           (uid, name, tool_id, tool_name, fmt, stored_name, size, (top if top is not None else 1) - 1, _now(), raw, opts,
                            brand[0] if brand else None))
        fid = cur.lastrowid
    return get_file(uid, fid)


def _file(row) -> dict:
    d = dict(row)
    d["has_recipe"] = bool(d.get("has_recipe"))
    d["has_settings"] = bool(d.get("has_settings"))
    if "tags" in d:
        d["tags"] = _tags(d["tags"])
    return d


def _tags(raw) -> list[str]:
    import json
    try:
        data = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    return [t for t in data if isinstance(t, str)] if isinstance(data, list) else []


def list_files(uid: int) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(f"SELECT {FILE_FIELDS} FROM user_files WHERE user_id=? ORDER BY position, id DESC", (uid,)).fetchall()
    return [_file(r) for r in rows]


def get_recipe(uid: int, fid: int) -> tuple[dict, dict] | None:
    """(file record, recipe) for the owner's file, or None when missing or made without a recipe."""
    import json
    rec = get_file(uid, fid)
    if not rec or not rec["has_recipe"]:
        return None
    with connect() as conn:
        raw = conn.execute("SELECT recipe FROM user_files WHERE id=? AND user_id=?", (fid, uid)).fetchone()[0]
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return (rec, data) if isinstance(data, dict) else None


def get_settings(uid: int, fid: int) -> dict | None:
    """The tool options saved with the owner's file, or None."""
    import json
    with connect() as conn:
        row = conn.execute("SELECT settings FROM user_files WHERE id=? AND user_id=?", (fid, uid)).fetchone()
    try:
        data = json.loads(row[0]) if row and row[0] else None
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def count_files(uid: int) -> tuple[int, int]:
    with connect() as conn:
        n, size = conn.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM user_files WHERE user_id=?", (uid,)).fetchone()
    return n, size


def get_file(uid: int, fid: int, with_path: bool = False) -> dict | None:
    """Always scoped to the owner: another user's id reads as missing."""
    cols = FILE_FIELDS + (", stored_name, user_id" if with_path else "")
    with connect() as conn:
        row = conn.execute(f"SELECT {cols} FROM user_files WHERE id=? AND user_id=?", (fid, uid)).fetchone()
    return _file(row) if row else None


def get_files(uid: int, ids: list[int]) -> list[dict]:
    """The owner's files for the given ids, in the user's saved order."""
    order = {r["id"]: i for i, r in enumerate(list_files(uid))}
    found = [get_file(uid, i, with_path=True) for i in dict.fromkeys(ids)]
    return sorted((f for f in found if f), key=lambda f: order.get(f["id"], 0))


def rename_file(uid: int, fid: int, name: str) -> dict | None:
    with connect() as conn:
        if conn.execute("UPDATE user_files SET name=? WHERE id=? AND user_id=?", (name, fid, uid)).rowcount == 0:
            return None
    return get_file(uid, fid)


def delete_file(uid: int, fid: int) -> str | None:
    """Delete the record; returns its stored file name (None when missing)."""
    with connect() as conn:
        row = conn.execute("SELECT stored_name FROM user_files WHERE id=? AND user_id=?", (fid, uid)).fetchone()
        if not row:
            return None
        conn.execute("DELETE FROM user_files WHERE id=?", (fid,))
        conn.execute("DELETE FROM share_links WHERE file_id=? AND user_id=?", (fid, uid))  # its links die with it
    return row["stored_name"]


def reorder_files(uid: int, ids: list[int]) -> None:
    """Persist a new order; ids not listed keep their relative order after the listed ones."""
    current = [f["id"] for f in list_files(uid)]
    wanted = [i for i in dict.fromkeys(ids) if i in set(current)]
    final = wanted + [i for i in current if i not in set(wanted)]
    with connect() as conn:
        conn.executemany("UPDATE user_files SET position=? WHERE id=? AND user_id=?",
                         [(pos, fid, uid) for pos, fid in enumerate(final)])


def touch_brand(uid: int) -> str:
    """The user's identity (name, organisation or logo) changed: files made before now carry the old one."""
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    with connect() as conn:
        conn.execute("UPDATE users SET brand_at=? WHERE id=?", (now, uid))
    return now


def replace_file(uid: int, fid: int, stored_name: str, size: int) -> str | None:
    """Put a newly made copy in place of the owner's file (same id, name and place in the list), marked with the
    owner's current identity. Returns the old stored name to delete, or None when the file is not the owner's."""
    with connect() as conn:
        row = conn.execute("SELECT stored_name FROM user_files WHERE id=? AND user_id=?", (fid, uid)).fetchone()
        if not row:
            return None
        brand = conn.execute("SELECT brand_at FROM users WHERE id=?", (uid,)).fetchone()
        conn.execute("UPDATE user_files SET stored_name=?, size=?, brand_at=? WHERE id=? AND user_id=?",
                     (stored_name, size, brand[0] if brand else None, fid, uid))
    return row["stored_name"]


# ---------- folders and tags (labels only: a folder is a row in the database, never a path on disk) ----------

MAX_FOLDERS = 50
MAX_TAGS = 10
KEEP = object()  # organize_files: leave the folder as it is


def list_folders(uid: int) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT f.id, f.name, f.created_at, COUNT(u.id) AS count, COALESCE(SUM(u.size), 0) AS size "
                            "FROM user_folders f LEFT JOIN user_files u ON u.folder_id=f.id AND u.user_id=f.user_id "
                            "WHERE f.user_id=? GROUP BY f.id ORDER BY f.name COLLATE NOCASE, f.id", (uid,)).fetchall()
    return [dict(r) for r in rows]


def get_folder(uid: int, folder_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT id, name, created_at FROM user_folders WHERE id=? AND user_id=?", (folder_id, uid)).fetchone()
    return dict(row) if row else None


def _folder_taken(conn, uid: int, name: str, skip: int | None = None) -> bool:
    rows = conn.execute("SELECT id, name FROM user_folders WHERE user_id=?", (uid,)).fetchall()
    return any(r["name"].casefold() == name.casefold() and r["id"] != skip for r in rows)


def create_folder(uid: int, name: str) -> dict:
    with connect() as conn:
        if conn.execute("SELECT COUNT(*) FROM user_folders WHERE user_id=?", (uid,)).fetchone()[0] >= MAX_FOLDERS:
            raise AccountError(f"الحد الأقصى {MAX_FOLDERS} مجلدًا؛ احذف مجلدًا لا تحتاجه أولًا.")
        if _folder_taken(conn, uid, name):
            raise AccountError(f"لديك مجلد باسم «{name}» بالفعل.")
        fid = conn.execute("INSERT INTO user_folders(user_id, name, created_at) VALUES(?,?,?)", (uid, name, _now())).lastrowid
    return get_folder(uid, fid)


def rename_folder(uid: int, folder_id: int, name: str) -> dict | None:
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM user_folders WHERE id=? AND user_id=?", (folder_id, uid)).fetchone():
            return None
        if _folder_taken(conn, uid, name, skip=folder_id):
            raise AccountError(f"لديك مجلد باسم «{name}» بالفعل.")
        conn.execute("UPDATE user_folders SET name=? WHERE id=? AND user_id=?", (name, folder_id, uid))
    return get_folder(uid, folder_id)


def delete_folder(uid: int, folder_id: int) -> int | None:
    """Delete the owner's folder; its files stay, outside any folder. Returns how many files it held (None: not found)."""
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM user_folders WHERE id=? AND user_id=?", (folder_id, uid)).fetchone():
            return None
        moved = conn.execute("UPDATE user_files SET folder_id=NULL WHERE user_id=? AND folder_id=?", (uid, folder_id)).rowcount
        conn.execute("DELETE FROM user_folders WHERE id=? AND user_id=?", (folder_id, uid))
    return moved


def organize_files(uid: int, ids: list[int], folder=KEEP, tags: list[str] | None = None,
                   add_tags: list[str] | None = None, remove_tags: list[str] | None = None) -> int:
    """Move the owner's files to one of the owner's folders (None = out of any folder) and/or set, add or remove
    tags. Ids that are not the owner's are ignored; a folder that is not the owner's is refused."""
    import json
    ids = [int(i) for i in dict.fromkeys(ids)]
    if not ids:
        return 0
    with connect() as conn:
        if folder is not KEEP and folder is not None and \
                not conn.execute("SELECT 1 FROM user_folders WHERE id=? AND user_id=?", (folder, uid)).fetchone():
            raise LookupError("folder not found")
        marks = ",".join("?" * len(ids))
        rows = conn.execute(f"SELECT id, tags FROM user_files WHERE user_id=? AND id IN ({marks})", (uid, *ids)).fetchall()
        for row in rows:
            sets, args = [], []
            if folder is not KEEP:
                sets.append("folder_id=?"); args.append(folder)
            if tags is not None or add_tags or remove_tags:
                current = list(tags) if tags is not None else _tags(row["tags"])
                for t in add_tags or []:
                    if t.casefold() not in {c.casefold() for c in current}:
                        current.append(t)
                gone = {t.casefold() for t in remove_tags or []}
                current = [t for t in current if t.casefold() not in gone][:MAX_TAGS]
                sets.append("tags=?"); args.append(json.dumps(current, ensure_ascii=False) if current else None)
            if sets:
                conn.execute(f"UPDATE user_files SET {', '.join(sets)} WHERE id=? AND user_id=?", (*args, row["id"], uid))
    return len(rows)


# ---------- storage: auto-cleanup of unorganised files and old drafts ----------

CLEANUP_CHOICES = (0, 7, 30, 60, 90)


def _cutoff(days: int) -> str:
    from datetime import timedelta
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


def cleanup_candidates(uid: int, days: int) -> tuple[list[dict], list[dict]]:
    """What a cleanup after `days` days would remove: files outside every folder and without tags made before the
    cut-off, and drafts not touched since. Files in a folder or with a tag are the user's way of keeping them."""
    if days <= 0:
        return [], []
    cut = _cutoff(days)
    with connect() as conn:
        files = conn.execute("SELECT id, name, fmt, size, created_at, stored_name FROM user_files WHERE user_id=? "
                             "AND folder_id IS NULL AND (tags IS NULL OR tags='' OR tags='[]') AND created_at < ? "
                             "ORDER BY created_at", (uid, cut)).fetchall()
        drafts = conn.execute("SELECT tool_id, title, updated_at, LENGTH(data) AS size FROM user_drafts "
                              "WHERE user_id=? AND updated_at < ?", (uid, cut)).fetchall()
    return [dict(r) for r in files], [dict(r) for r in drafts]


def delete_files_by_ids(uid: int, ids: list[int]) -> list[str]:
    """Delete the owner's files; returns their stored names (to remove from disk)."""
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    with connect() as conn:
        names = [r[0] for r in conn.execute(f"SELECT stored_name FROM user_files WHERE user_id=? AND id IN ({marks})", (uid, *ids))]
        conn.execute(f"DELETE FROM user_files WHERE user_id=? AND id IN ({marks})", (uid, *ids))
        conn.execute(f"DELETE FROM share_links WHERE user_id=? AND file_id IN ({marks})", (uid, *ids))
    return names


def delete_old_drafts(uid: int, days: int) -> int:
    with connect() as conn:
        return conn.execute("DELETE FROM user_drafts WHERE user_id=? AND updated_at < ?", (uid, _cutoff(days))).rowcount


def set_cleanup(uid: int, days: int) -> None:
    with connect() as conn:
        conn.execute("UPDATE users SET cleanup_days=? WHERE id=?", (int(days), uid))


def mark_cleanup(uid: int) -> None:
    with connect() as conn:
        conn.execute("UPDATE users SET cleanup_at=? WHERE id=?", (_now(), uid))


def users_with_cleanup() -> list[tuple[int, int]]:
    with connect() as conn:
        return [(r[0], r[1]) for r in conn.execute("SELECT id, cleanup_days FROM users WHERE cleanup_days > 0")]


def storage_breakdown(uid: int) -> dict:
    with connect() as conn:
        kinds = {r[0]: {"count": r[1], "size": r[2]} for r in conn.execute(
            "SELECT fmt, COUNT(*), COALESCE(SUM(size), 0) FROM user_files WHERE user_id=? GROUP BY fmt", (uid,))}
        drafts = conn.execute("SELECT COUNT(*), COALESCE(SUM(LENGTH(data)), 0) FROM user_drafts WHERE user_id=?", (uid,)).fetchone()
    return {"kinds": kinds, "drafts": {"count": drafts[0], "size": drafts[1]}}


# ---------- what an account archive may hold (never password hashes, sessions or internal names) ----------

def list_tool_data(uid: int) -> list[dict]:
    import json
    with connect() as conn:
        rows = conn.execute("SELECT tool_id, data, updated_at FROM user_tool_data WHERE user_id=?", (uid,)).fetchall()
    out = []
    for r in rows:
        try:
            out.append({"tool_id": r["tool_id"], "data": json.loads(r["data"]), "updated_at": r["updated_at"]})
        except ValueError:
            continue
    return out


def export_drafts(uid: int) -> list[dict]:
    return [d for d in (get_draft(uid, r["tool_id"]) for r in list_drafts(uid)) if d]


# ---------- saved pipelines (each one belongs to one user; every query is scoped to the owner) ----------

MAX_PIPELINES = 30


def _pipeline(row) -> dict:
    import json
    d = dict(row)
    try:
        d["definition"] = json.loads(d["definition"])
    except (TypeError, ValueError):
        d["definition"] = {}
    return d


def list_pipelines(uid: int) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM user_pipelines WHERE user_id=? ORDER BY updated_at DESC, id DESC", (uid,)).fetchall()
    return [_pipeline(r) for r in rows]


def get_pipeline(uid: int, pid: int) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM user_pipelines WHERE id=? AND user_id=?", (pid, uid)).fetchone()
    return _pipeline(row) if row else None


def save_pipeline(uid: int, name: str, definition: dict, pid: int | None = None) -> dict | None:
    """Create (pid None) or update the owner's pipeline. None when `pid` is not the owner's."""
    import json
    raw = json.dumps(definition, ensure_ascii=False, separators=(",", ":"))
    with connect() as conn:
        if pid is None:
            n = conn.execute("SELECT COUNT(*) FROM user_pipelines WHERE user_id=?", (uid,)).fetchone()[0]
            if n >= MAX_PIPELINES:
                raise AccountError(f"الحد الأقصى {MAX_PIPELINES} مسار عمل؛ احذف مسارًا لا تحتاجه أولًا.")
            pid = conn.execute("INSERT INTO user_pipelines(user_id, name, definition, created_at, updated_at) VALUES(?,?,?,?,?)",
                               (uid, name, raw, _now(), _now())).lastrowid
        else:
            cur = conn.execute("UPDATE user_pipelines SET name=?, definition=?, updated_at=? WHERE id=? AND user_id=?",
                               (name, raw, _now(), pid, uid))
            if not cur.rowcount:
                return None
    return get_pipeline(uid, pid)


def mark_pipeline_run(uid: int, pid: int) -> None:
    with connect() as conn:
        conn.execute("UPDATE user_pipelines SET last_run=? WHERE id=? AND user_id=?", (_now(), pid, uid))


def delete_pipeline(uid: int, pid: int) -> bool:
    with connect() as conn:
        return bool(conn.execute("DELETE FROM user_pipelines WHERE id=? AND user_id=?", (pid, uid)).rowcount)


def delete_user_files(uid: int) -> list[str]:
    with connect() as conn:
        names = [r[0] for r in conn.execute("SELECT stored_name FROM user_files WHERE user_id=?", (uid,))]
        conn.execute("DELETE FROM user_files WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM share_links WHERE user_id=?", (uid,))
    return names


# ---------- interface preferences ----------

UI_PREFS = {"theme": ("light", "dark"), "accent": ("green", "teal", "ink", "clay"), "density": ("comfortable", "compact"), "size": ("s", "m", "l"),
            "audience": ("teacher", "trainer"), "tour": ("done",)}


def clean_prefs(raw) -> dict:
    """Keep only known keys with allowed values."""
    raw = raw if isinstance(raw, dict) else {}
    return {k: raw[k] for k, allowed in UI_PREFS.items() if raw.get(k) in allowed}


def get_prefs(user: dict | None) -> dict:
    if not user or not user.get("ui_prefs"):
        return {}
    import json
    try:
        return clean_prefs(json.loads(user["ui_prefs"]))
    except ValueError:
        return {}


def set_prefs(uid: int, prefs: dict) -> dict:
    """Merge the given preferences into the saved ones (appearance and the kind of use are saved apart)."""
    import json
    with connect() as conn:
        row = conn.execute("SELECT ui_prefs FROM users WHERE id=?", (uid,)).fetchone()
        try:
            saved = clean_prefs(json.loads(row["ui_prefs"])) if row and row["ui_prefs"] else {}
        except ValueError:
            saved = {}
        prefs = {**saved, **clean_prefs(prefs)}
        conn.execute("UPDATE users SET ui_prefs=? WHERE id=?", (json.dumps(prefs), uid))
    return prefs


# ---------- expiring share links (only a hash of the token is kept; every owner query is scoped by user_id) ----------

MAX_ACTIVE_SHARES = 50          # live links per account
SHARE_KEEP_DAYS = 30            # expired or disabled links stay listed this long, then go


def _share_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _share(row) -> dict:
    d = dict(row)
    d["protected"] = bool(d.pop("pass_hash", None))
    d.pop("token_hash", None)
    return d


SHARE_FIELDS = ("s.id, s.user_id, s.file_id, s.hint, s.pass_hash, s.created_at, s.expires_at, s.revoked_at, "
                "s.downloads, s.last_access, f.name AS file_name, f.fmt AS file_fmt, f.size AS file_size")


def count_active_shares(uid: int) -> int:
    with connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM share_links WHERE user_id=? AND revoked_at IS NULL AND expires_at>?",
                            (uid, _now())).fetchone()[0]


def create_share(uid: int, fid: int, hours: int, password: str | None = None) -> tuple[dict, str] | None:
    """A new link for one of the owner's files (None when the file is not theirs). Returns (link, token):
    the token is shown once and never stored."""
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = (now + timedelta(hours=int(hours))).isoformat(timespec="seconds")
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM user_files WHERE id=? AND user_id=?", (fid, uid)).fetchone():
            return None
        cur = conn.execute("INSERT INTO share_links(user_id, file_id, token_hash, hint, pass_hash, created_at, expires_at) "
                           "VALUES(?,?,?,?,?,?,?)", (uid, fid, _share_hash(token), token[-4:],
                                                     hash_secret(password) if password else None,
                                                     now.isoformat(timespec="seconds"), expires))
        sid = cur.lastrowid
    return get_share(uid, sid), token


def get_share(uid: int, sid: int) -> dict | None:
    with connect() as conn:
        row = conn.execute(f"SELECT {SHARE_FIELDS} FROM share_links s JOIN user_files f ON f.id=s.file_id AND f.user_id=s.user_id "
                           "WHERE s.id=? AND s.user_id=?", (sid, uid)).fetchone()
    return _share(row) if row else None


def list_shares(uid: int, fid: int | None = None) -> list[dict]:
    """The owner's links (live first, then the recently ended), with their file's name."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=SHARE_KEEP_DAYS)).isoformat(timespec="seconds")
    with connect() as conn:
        conn.execute("DELETE FROM share_links WHERE user_id=? AND COALESCE(revoked_at, expires_at)<?", (uid, cutoff))
        q = (f"SELECT {SHARE_FIELDS} FROM share_links s JOIN user_files f ON f.id=s.file_id AND f.user_id=s.user_id "
             "WHERE s.user_id=?" + (" AND s.file_id=?" if fid is not None else "") + " ORDER BY s.id DESC LIMIT 200")
        rows = conn.execute(q, (uid, fid) if fid is not None else (uid,)).fetchall()
    return [_share(r) for r in rows]


def revoke_share(uid: int, sid: int) -> dict | None:
    with connect() as conn:
        n = conn.execute("UPDATE share_links SET revoked_at=? WHERE id=? AND user_id=? AND revoked_at IS NULL",
                         (_now(), sid, uid)).rowcount
    return get_share(uid, sid) if n else None


def find_share(token: str) -> dict | None:
    """The link behind a token, with what is needed to serve it: its file's stored name and the owner's state.
    Callers check expiry, revocation and the password."""
    with connect() as conn:
        row = conn.execute(
            "SELECT s.id, s.user_id, s.file_id, s.pass_hash, s.created_at, s.expires_at, s.revoked_at, s.downloads, "
            "f.name AS file_name, f.fmt AS file_fmt, f.size AS file_size, f.stored_name, u.is_active, "
            "COALESCE(NULLIF(u.full_name, ''), u.username) AS owner_name "
            "FROM share_links s JOIN user_files f ON f.id=s.file_id AND f.user_id=s.user_id "
            "JOIN users u ON u.id=s.user_id WHERE s.token_hash=?", (_share_hash(token),)).fetchone()
    return dict(row) if row else None


def mark_share_download(sid: int) -> None:
    with connect() as conn:
        conn.execute("UPDATE share_links SET downloads=downloads+1, last_access=? WHERE id=?", (_now(), sid))


# ---------- activity log (what happened to an account; never passwords, tokens or file contents) ----------

AUDIT_KEEP = 500        # newest events kept per account
AUDIT_DAYS = 180        # and none older than this


def audit(uid: int, event: str, detail: str = "", ip: str = "", agent: str = "") -> None:
    try:
        with connect() as conn:
            conn.execute("INSERT INTO audit_log(user_id, event, detail, ip, agent, created_at) VALUES(?,?,?,?,?,?)",
                         (int(uid), event[:40], detail[:300], ip[:64], agent[:80], _now()))
            conn.execute("DELETE FROM audit_log WHERE user_id=? AND id NOT IN "
                         "(SELECT id FROM audit_log WHERE user_id=? ORDER BY id DESC LIMIT ?)", (uid, uid, AUDIT_KEEP))
            conn.execute("DELETE FROM audit_log WHERE user_id=? AND created_at<?",
                         (uid, (datetime.now(timezone.utc) - timedelta(days=AUDIT_DAYS)).isoformat(timespec="seconds")))
    except sqlite3.Error as exc:  # the log must never break the action it records
        log.warning("activity log: %s", exc)


def list_audit(uid: int, before: int | None = None, limit: int = 30, events: tuple[str, ...] = ()) -> list[dict]:
    q, args = "SELECT id, event, detail, ip, agent, created_at FROM audit_log WHERE user_id=?", [uid]
    if before:
        q += " AND id<?"; args.append(int(before))
    if events:
        q += f" AND event IN ({','.join('?' * len(events))})"; args.extend(events)
    q += " ORDER BY id DESC LIMIT ?"; args.append(max(1, min(100, int(limit))))
    with connect() as conn:
        return [dict(r) for r in conn.execute(q, args)]


def user_id_by_name(username: str) -> int | None:
    with connect() as conn:
        row = conn.execute("SELECT id FROM users WHERE username=?", ((username or "").strip(),)).fetchone()
    return row["id"] if row else None


# ---------- portfolio wizard ("مسار ملف الإنجاز"): the files its steps use, always scoped by user_id ----------

MAX_PORTFOLIO_FILES = 160                   # source files kept for one account


def add_portfolio_file(uid: int, fid: str, role: str, name: str, ext: str, size: int) -> None:
    with connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM portfolio_files WHERE user_id=?", (uid,)).fetchone()[0]
        if n >= MAX_PORTFOLIO_FILES:
            raise AccountError("وصلت إلى الحد الأقصى لملفات المسار؛ احذف ملفات لم تعد تحتاجها.")
        conn.execute("INSERT INTO portfolio_files(id, user_id, role, name, ext, size, created_at) VALUES(?,?,?,?,?,?,?)",
                     (fid, uid, role, name, ext, size, _now()))


def get_portfolio_file(uid: int, fid: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM portfolio_files WHERE id=? AND user_id=?", (fid, uid)).fetchone()
    return dict(row) if row else None


def delete_portfolio_file(uid: int, fid: str) -> dict | None:
    rec = get_portfolio_file(uid, fid)
    if rec:
        with connect() as conn:
            conn.execute("DELETE FROM portfolio_files WHERE id=? AND user_id=?", (fid, uid))
    return rec


def portfolio_usage(uid: int) -> tuple[int, int]:
    with connect() as conn:
        n, size = conn.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM portfolio_files WHERE user_id=?", (uid,)).fetchone()
    return n, size


def accounts_near_quota(table: str, limit: int, share: float = 0.9) -> int:
    """How many accounts use at least `share` of `limit` bytes in `table` (user_files or portfolio_files)."""
    if table not in ("user_files", "portfolio_files"):
        raise ValueError(table)
    with connect() as conn:
        row = conn.execute(f"SELECT COUNT(*) FROM (SELECT user_id FROM {table} GROUP BY user_id "
                           "HAVING COALESCE(SUM(size), 0) >= ?)", (int(limit * share),)).fetchone()
    return int(row[0])


# ---------- «نماذجي»: the user's saved forms and templates ----------

def _form(row) -> dict:
    return dict(row)


def list_forms(uid: int, kind: str | None = None) -> list[dict]:
    q = "SELECT * FROM user_forms WHERE user_id=?" + (" AND kind=?" if kind else "") + " ORDER BY is_default DESC, id DESC"
    with connect() as conn:
        return [_form(r) for r in conn.execute(q, (uid, kind) if kind else (uid,))]


def get_form(uid: int, form_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM user_forms WHERE user_id=? AND id=?", (uid, form_id)).fetchone()
    return _form(row) if row else None


def forms_usage(uid: int) -> tuple[int, int]:
    with connect() as conn:
        row = conn.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM user_forms WHERE user_id=?", (uid,)).fetchone()
    return row[0], row[1]


def add_form(uid: int, kind: str, name: str, file_name: str, stored_name: str, size: int, default: bool) -> dict:
    """A new form; the first of its kind (or one asked to be) becomes the default."""
    with connect() as conn:
        first = conn.execute("SELECT COUNT(*) FROM user_forms WHERE user_id=? AND kind=?", (uid, kind)).fetchone()[0] == 0
        if default and not first:
            conn.execute("UPDATE user_forms SET is_default=0 WHERE user_id=? AND kind=?", (uid, kind))
        cur = conn.execute("INSERT INTO user_forms (user_id, kind, name, file_name, stored_name, size, is_default, created_at) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (uid, kind, name, file_name, stored_name, size,
                                                              1 if (default or first) else 0, _now()))
        row = conn.execute("SELECT * FROM user_forms WHERE id=?", (cur.lastrowid,)).fetchone()
    return _form(row)


def update_form(uid: int, form_id: int, name: str | None = None, default: bool | None = None) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM user_forms WHERE user_id=? AND id=?", (uid, form_id)).fetchone()
        if not row:
            return None
        if name:
            conn.execute("UPDATE user_forms SET name=? WHERE id=?", (name, form_id))
        if default:
            conn.execute("UPDATE user_forms SET is_default=0 WHERE user_id=? AND kind=?", (uid, row["kind"]))
            conn.execute("UPDATE user_forms SET is_default=1 WHERE id=?", (form_id,))
        row = conn.execute("SELECT * FROM user_forms WHERE id=?", (form_id,)).fetchone()
    return _form(row)


def delete_form(uid: int, form_id: int) -> str | None:
    """Delete a form; returns its stored name. The newest left of its kind becomes the default if it was."""
    with connect() as conn:
        row = conn.execute("SELECT * FROM user_forms WHERE user_id=? AND id=?", (uid, form_id)).fetchone()
        if not row:
            return None
        conn.execute("DELETE FROM user_forms WHERE id=?", (form_id,))
        if row["is_default"]:
            conn.execute("UPDATE user_forms SET is_default=1 WHERE id=(SELECT MAX(id) FROM user_forms WHERE user_id=? AND kind=?)",
                         (uid, row["kind"]))
    return row["stored_name"]


# ---------- بنك الأسئلة: the teacher's grades, the subjects of each (their terms, units, lessons and questions as JSON) ----------

def bank_tree(uid: int) -> list[dict]:
    """The grades in order, each with its subjects (without their questions, but with the data for counting)."""
    with connect() as conn:
        grades = [dict(r) for r in conn.execute("SELECT id, name, position, archived, diploma, level FROM qb_grades WHERE user_id=? ORDER BY position, id", (uid,))]
        subs = conn.execute("SELECT id, grade_id, name, data, updated_at, catalog FROM qb_subjects WHERE user_id=? ORDER BY id", (uid,)).fetchall()
    by = {g["id"]: g for g in grades}
    for g in grades:
        g["subjects"] = []
    for r in subs:
        if r["grade_id"] in by:
            by[r["grade_id"]]["subjects"].append({"id": r["id"], "name": r["name"], "data": json.loads(r["data"]),
                                                   "updated_at": r["updated_at"], "catalog": r["catalog"] or ""})
    return grades


def add_grade(uid: int, name: str, limit: int, diploma: str = "", level: str = "") -> dict:
    with connect() as conn:
        if conn.execute("SELECT 1 FROM qb_grades WHERE user_id=? AND name=?", (uid, name)).fetchone():
            raise ValueError("taken")
        if conn.execute("SELECT COUNT(*) FROM qb_grades WHERE user_id=? AND archived IS NULL", (uid,)).fetchone()[0] >= limit:
            raise ValueError("full")
        pos = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM qb_grades WHERE user_id=?", (uid,)).fetchone()[0]
        cur = conn.execute("INSERT INTO qb_grades (user_id, name, position, created_at, diploma, level) VALUES (?, ?, ?, ?, ?, ?)",
                           (uid, name, pos, _now(), diploma, level))
        return {"id": cur.lastrowid, "name": name, "position": pos, "subjects": [], "diploma": diploma, "level": level}


def place_grade(uid: int, gid: int, diploma: str, level: str) -> bool:
    """Put a section under a diploma and a level (both empty: a course on its own)."""
    with connect() as conn:
        return conn.execute("UPDATE qb_grades SET diploma=?, level=? WHERE user_id=? AND id=?",
                            (diploma, level if diploma else "", uid, gid)).rowcount > 0


def rename_grade(uid: int, gid: int, name: str) -> bool:
    with connect() as conn:
        if conn.execute("SELECT 1 FROM qb_grades WHERE user_id=? AND name=? AND id<>?", (uid, name, gid)).fetchone():
            raise ValueError("taken")
        return conn.execute("UPDATE qb_grades SET name=? WHERE user_id=? AND id=?", (name, uid, gid)).rowcount > 0


def delete_grade(uid: int, gid: int) -> bool:
    with connect() as conn:
        if not conn.execute("DELETE FROM qb_grades WHERE user_id=? AND id=?", (uid, gid)).rowcount:
            return False
        conn.execute("DELETE FROM qb_subjects WHERE user_id=? AND grade_id=?", (uid, gid))
        conn.execute("DELETE FROM quiz_answers WHERE quiz_id IN (SELECT id FROM quizzes WHERE user_id=? AND grade_id=?)", (uid, gid))
        conn.execute("DELETE FROM quizzes WHERE user_id=? AND grade_id=?", (uid, gid))
        conn.execute("DELETE FROM class_notes WHERE user_id=? AND grade_id=?", (uid, gid))
        conn.execute("DELETE FROM class_docs WHERE user_id=? AND grade_id=?", (uid, gid))
        conn.execute("DELETE FROM class_attendance WHERE user_id=? AND grade_id=?", (uid, gid))
        conn.execute("DELETE FROM student_reports WHERE user_id=? AND grade_id=?", (uid, gid))
    return True


# ---------- صفوفي: per grade, its students and marks (one document each) and attendance (one row a day) ----------

def own_grade(uid: int, gid: int) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT id, name, archived, diploma, level FROM qb_grades WHERE user_id=? AND id=?", (uid, gid)).fetchone()
    return dict(row, label=grade_label(dict(row))) if row else None


def _free_name(conn, uid: int, name: str, gid: int | None = None) -> str:
    base, n, out = name, 2, name
    while conn.execute("SELECT 1 FROM qb_grades WHERE user_id=? AND name=? AND id IS NOT ?", (uid, out, gid)).fetchone():
        out = f"{base} ({n})"
        n += 1
    return out


def archive_grade(uid: int, gid: int, label: str) -> str:
    """Moves a grade to the archive of a school year; its name gets the year so a new grade can take the old name."""
    with connect() as conn:
        row = conn.execute("SELECT name FROM qb_grades WHERE user_id=? AND id=? AND archived IS NULL", (uid, gid)).fetchone()
        if not row:
            raise ValueError("missing")
        name = _free_name(conn, uid, f"{row['name']} — {label}"[:120], gid)
        conn.execute("UPDATE qb_grades SET archived=?, name=? WHERE id=?", (label, name, gid))
        return name


def restore_grade(uid: int, gid: int, limit: int) -> str:
    """Back from the archive, under its old name when it is free."""
    with connect() as conn:
        row = conn.execute("SELECT name, archived FROM qb_grades WHERE user_id=? AND id=? AND archived IS NOT NULL", (uid, gid)).fetchone()
        if not row:
            raise ValueError("missing")
        if conn.execute("SELECT COUNT(*) FROM qb_grades WHERE user_id=? AND archived IS NULL", (uid,)).fetchone()[0] >= limit:
            raise ValueError("full")
        old = row["name"]
        suffix = f" — {row['archived']}"
        base = old[: -len(suffix)] if old.endswith(suffix) else old
        name = _free_name(conn, uid, base, gid)
        conn.execute("UPDATE qb_grades SET archived=NULL, name=? WHERE id=?", (name, gid))
        return name


def class_doc(uid: int, gid: int, kind: str):
    with connect() as conn:
        row = conn.execute("SELECT data FROM class_docs WHERE user_id=? AND grade_id=? AND kind=?", (uid, gid, kind)).fetchone()
    return json.loads(row["data"]) if row else None


def save_class_doc(uid: int, gid: int, kind: str, data) -> None:
    with connect() as conn:
        conn.execute("INSERT INTO class_docs (user_id, grade_id, kind, data, updated_at) VALUES (?, ?, ?, ?, ?) "
                     "ON CONFLICT(grade_id, kind) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                     (uid, gid, kind, json.dumps(data, ensure_ascii=False), _now()))


def class_sizes(uid: int) -> dict[int, int]:
    """How many students each grade has."""
    with connect() as conn:
        rows = conn.execute("SELECT grade_id, data FROM class_docs WHERE user_id=? AND kind='students'", (uid,)).fetchall()
    return {r["grade_id"]: len(json.loads(r["data"])) for r in rows}


def class_glance(uid: int, today: str, since: str) -> dict[int, dict]:
    """Per grade, for its card on «صفوفي»: absent today, the attendance rate since `since`, its quizzes and the answers sent."""
    out: dict[int, dict] = {}
    with connect() as conn:
        for r in conn.execute("SELECT grade_id, day, data FROM class_attendance WHERE user_id=? AND day BETWEEN ? AND ?",
                              (uid, since, today)):
            g = out.setdefault(r["grade_id"], {"absent": 0, "seen": 0, "here": 0, "quizzes": 0, "answers": 0, "marked": False})
            marks = json.loads(r["data"])
            g["seen"] += len(marks)
            g["here"] += sum(1 for v in marks.values() if v in ("p", "l"))
            if r["day"] == today:
                g["absent"] = sum(1 for v in marks.values() if v in ("a", "e"))
                g["marked"] = True
        for r in conn.execute("""SELECT q.grade_id, COUNT(DISTINCT q.id) AS n,
                                        (SELECT COUNT(*) FROM quiz_answers a JOIN quizzes z ON z.id=a.quiz_id
                                         WHERE z.user_id=? AND z.grade_id=q.grade_id AND a.status='done') AS answers
                                 FROM quizzes q WHERE q.user_id=? GROUP BY q.grade_id""", (uid, uid)):
            g = out.setdefault(r["grade_id"], {"absent": 0, "seen": 0, "here": 0, "quizzes": 0, "answers": 0, "marked": False})
            g["quizzes"], g["answers"] = r["n"], r["answers"]
    return {k: {"absent": v["absent"], "marked": v["marked"], "rate": round(100 * v["here"] / v["seen"]) if v["seen"] else None,
                "quizzes": v["quizzes"], "answers": v["answers"]} for k, v in out.items()}


def attendance(uid: int, gid: int, start: str, end: str) -> dict[str, dict]:
    with connect() as conn:
        rows = conn.execute("SELECT day, data FROM class_attendance WHERE user_id=? AND grade_id=? AND day BETWEEN ? AND ? "
                            "ORDER BY day", (uid, gid, start, end)).fetchall()
    return {r["day"]: json.loads(r["data"]) for r in rows}


def save_attendance(uid: int, gid: int, day: str, marks: dict, max_days: int) -> None:
    with connect() as conn:
        if not marks:
            conn.execute("DELETE FROM class_attendance WHERE user_id=? AND grade_id=? AND day=?", (uid, gid, day))
            return
        known = conn.execute("SELECT 1 FROM class_attendance WHERE grade_id=? AND day=?", (gid, day)).fetchone()
        if not known and conn.execute("SELECT COUNT(*) FROM class_attendance WHERE user_id=? AND grade_id=?",
                                      (uid, gid)).fetchone()[0] >= max_days:
            raise ValueError("full")
        conn.execute("INSERT INTO class_attendance (user_id, grade_id, day, data) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT(grade_id, day) DO UPDATE SET data=excluded.data",
                     (uid, gid, day, json.dumps(marks, ensure_ascii=False)))


def _subject(row) -> dict:
    return {"id": row["id"], "grade_id": row["grade_id"], "name": row["name"], "data": json.loads(row["data"]),
            "updated_at": row["updated_at"], "catalog": row["catalog"] or ""}


def set_subject_catalog(uid: int, sid: int, catalog: str) -> bool:
    with connect() as conn:
        return conn.execute("UPDATE qb_subjects SET catalog=? WHERE user_id=? AND id=?", (catalog, uid, sid)).rowcount > 0


def add_subject(uid: int, gid: int, name: str, data: dict, per_grade: int, in_all: int, catalog: str = "") -> dict | None:
    now = _now()
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM qb_grades WHERE user_id=? AND id=?", (uid, gid)).fetchone():
            return None
        if conn.execute("SELECT 1 FROM qb_subjects WHERE user_id=? AND grade_id=? AND name=?", (uid, gid, name)).fetchone():
            raise ValueError("taken")
        if (conn.execute("SELECT COUNT(*) FROM qb_subjects WHERE user_id=? AND grade_id=?", (uid, gid)).fetchone()[0] >= per_grade
                or conn.execute("SELECT COUNT(*) FROM qb_subjects WHERE user_id=?", (uid,)).fetchone()[0] >= in_all):
            raise ValueError("full")
        cur = conn.execute("INSERT INTO qb_subjects (user_id, grade_id, name, data, created_at, updated_at, catalog) VALUES (?, ?, ?, ?, ?, ?, ?)",
                           (uid, gid, name, json.dumps(data, ensure_ascii=False), now, now, catalog))
        row = conn.execute("SELECT * FROM qb_subjects WHERE id=?", (cur.lastrowid,)).fetchone()
    return _subject(row)


def get_subject(uid: int, sid: int) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM qb_subjects WHERE user_id=? AND id=?", (uid, sid)).fetchone()
    return _subject(row) if row else None


def save_subject(uid: int, sid: int, name: str | None, data: dict | None) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM qb_subjects WHERE user_id=? AND id=?", (uid, sid)).fetchone()
        if not row:
            return None
        if name and conn.execute("SELECT 1 FROM qb_subjects WHERE user_id=? AND grade_id=? AND name=? AND id<>?",
                                 (uid, row["grade_id"], name, sid)).fetchone():
            raise ValueError("taken")
        conn.execute("UPDATE qb_subjects SET name=?, data=?, updated_at=? WHERE id=?",
                     (name or row["name"], json.dumps(data, ensure_ascii=False) if data is not None else row["data"], _now(), sid))
        row = conn.execute("SELECT * FROM qb_subjects WHERE id=?", (sid,)).fetchone()
    return _subject(row)


def delete_subject(uid: int, sid: int) -> bool:
    with connect() as conn:
        return conn.execute("DELETE FROM qb_subjects WHERE user_id=? AND id=?", (uid, sid)).rowcount > 0
