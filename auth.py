import hashlib
import hmac
import logging
import os
import time
from collections import defaultdict

from fastapi import HTTPException, Request, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

import db
import storage

COOKIE = "admin_session"
USER_COOKIE = "user_session"
MAX_AGE = 8 * 3600
USER_MAX_AGE = 30 * 24 * 3600
MAX_FAILS = 5
LOCK_SECONDS = 300
DEV_PASSCODE = db.DEV_PASSCODE

_fails: dict[tuple[str, str], list[float]] = defaultdict(list)
log = logging.getLogger("platform.auth")


def _serializer(salt: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(storage.load_settings()["secret_key"], salt=salt)


def _secure() -> bool:
    return os.getenv("COOKIE_SECURE", "0") == "1"


def _fp(stored_hash: str) -> str:
    """Short keyed fingerprint of a stored hash: a session dies when the secret behind it changes."""
    key = storage.load_settings()["secret_key"].encode()
    return hmac.new(key, stored_hash.encode(), hashlib.sha256).hexdigest()[:16]


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# ---------- brute-force protection (per IP, per scope) ----------

def locked_out(request: Request, scope: str = "admin") -> bool:
    key = (scope, _client_ip(request))
    now = time.time()
    _fails[key] = [t for t in _fails[key] if now - t < LOCK_SECONDS]
    return len(_fails[key]) >= MAX_FAILS


def _guard(request: Request, scope: str) -> None:
    if locked_out(request, scope):
        raise HTTPException(429, "محاولات كثيرة، حاول بعد 5 دقائق")


def _record(request: Request, scope: str, ok: bool) -> None:
    key = (scope, _client_ip(request))
    if ok:
        _fails.pop(key, None)
    else:
        _fails[key].append(time.time())
        log.warning("failed %s login attempt ip=%s", scope, key[1])


# ---------- admin ----------

def admin_passcode_ready() -> None:
    db.init()  # seeds the hash from ADMIN_PASSCODE on first run and logs a warning when it is missing


def using_default() -> bool:
    return db.admin_passcode_is_default()


def check_passcode(request: Request, passcode: str) -> bool:
    _guard(request, "admin")
    ok = db.check_admin_passcode(passcode.strip())
    _record(request, "admin", ok)
    return ok


def start_session(response: Response) -> None:
    token = _serializer("admin-auth").dumps({"role": "admin", "iat": int(time.time()), "fp": _fp(db.admin_passcode_hash())})
    response.set_cookie(COOKIE, token, max_age=MAX_AGE, httponly=True, samesite="strict", secure=_secure(), path="/")


def logout(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/")


def is_admin(request: Request) -> bool:
    token = request.cookies.get(COOKIE)
    if not token:
        return False
    try:
        data = _serializer("admin-auth").loads(token, max_age=MAX_AGE)
    except (BadSignature, SignatureExpired):
        return False
    return data.get("role") == "admin" and hmac.compare_digest(str(data.get("fp", "")), _fp(db.admin_passcode_hash()))


def require_admin(request: Request) -> None:
    if not is_admin(request):
        raise HTTPException(401, "غير مصرح")


def change_passcode(request: Request, current: str, new: str, confirm: str) -> None:
    _guard(request, "admin")
    if not db.check_admin_passcode(current.strip()):
        _record(request, "admin", False)
        raise HTTPException(400, "الرمز الحالي غير صحيح.")
    new = new.strip()
    try:
        db.validate_password(new, "الرمز الجديد")
    except db.AccountError as exc:
        raise HTTPException(400, str(exc))
    if new != confirm.strip():
        raise HTTPException(400, "تأكيد الرمز الجديد غير مطابق.")
    if new == current.strip():
        raise HTTPException(400, "الرمز الجديد مطابق للرمز الحالي.")
    db.set_admin_passcode(new)


# ---------- users ----------

def user_login(request: Request, username: str, password: str) -> dict | None:
    """Raises db.AccountError for a disabled account (correct password, so not counted as a failure)."""
    _guard(request, "user")
    try:
        user = db.authenticate(username, password)
    except db.AccountError:
        _record(request, "user", True)
        raise
    _record(request, "user", user is not None)
    return user


def start_user_session(response: Response, user: dict) -> None:
    token = _serializer("user-auth").dumps({"uid": user["id"], "fp": _fp(user["password_hash"])})
    response.set_cookie(USER_COOKIE, token, max_age=USER_MAX_AGE, httponly=True, samesite="lax", secure=_secure(), path="/")


def user_logout(response: Response) -> None:
    response.delete_cookie(USER_COOKIE, path="/")


def current_user(request: Request) -> dict | None:
    token = request.cookies.get(USER_COOKIE)
    if not token:
        return None
    try:
        data = _serializer("user-auth").loads(token, max_age=USER_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    user = db.get_user(data.get("uid"))
    if not user or not user["is_active"] or not hmac.compare_digest(str(data.get("fp", "")), _fp(user["password_hash"])):
        return None
    return {"id": user["id"], "username": user["username"], "full_name": user["full_name"],
            "organization": user["organization"], "has_logo": bool(user["logo_file"]), "logo_file": user["logo_file"],
            "prefs": db.get_prefs(user)}


def require_user(request: Request) -> dict:
    user = current_user(request)
    if not user:
        raise HTTPException(401, "يرجى تسجيل الدخول أولًا.")
    return user
