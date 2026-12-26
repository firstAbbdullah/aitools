import hashlib
import hmac
import logging
import os
import re
import secrets
import time
from collections import defaultdict

from fastapi import HTTPException, Request, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

import db
import passwords
import storage

COOKIE = "admin_session"
USER_COOKIE = "user_session"
MAX_AGE = 8 * 3600
USER_MAX_AGE = 30 * 24 * 3600
MAX_FAILS = 5              # per IP and scope
MAX_ACCOUNT_FAILS = 10     # per account (or for the admin passcode overall), whatever IPs they come from
LOCK_SECONDS = 300
MAX_REGISTERS = 10         # new accounts per IP per hour
REGISTER_WINDOW = 3600
DEV_PASSCODE = db.DEV_PASSCODE

_fails: dict[tuple[str, str], list[float]] = defaultdict(list)
_registers: dict[str, list[float]] = defaultdict(list)
log = logging.getLogger("platform.auth")


def _serializer(salt: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(storage.load_settings()["secret_key"], salt=salt)


def _secure(request: Request | None = None) -> bool:
    """Secure cookies when forced by COOKIE_SECURE=1 or when the request reached us over HTTPS (also behind a proxy)."""
    if os.getenv("COOKIE_SECURE", "0") == "1":
        return True
    return bool(request) and is_https(request)


def is_https(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or proto == "https"


def _fp(stored_hash: str) -> str:
    """Short keyed fingerprint of a stored hash: a session dies when the secret behind it changes."""
    key = storage.load_settings()["secret_key"].encode()
    return hmac.new(key, stored_hash.encode(), hashlib.sha256).hexdigest()[:16]


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# ---------- CSRF (synchroniser token: HttpOnly cookie + the same value echoed by the page) ----------

CSRF_COOKIE = "csrf_token"
CSRF_HEADER = "x-csrf-token"
CSRF_FIELD = "csrf_token"
CSRF_MAX_AGE = 30 * 24 * 3600
CSRF_MESSAGE = "انتهت صلاحية الصفحة أو أن الطلب غير موثوق؛ أعد تحميل الصفحة ثم حاول مرة أخرى."
_CSRF_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")


def csrf_cookie(request: Request) -> str | None:
    """The browser's token, only if it has the exact shape we issue."""
    token = request.cookies.get(CSRF_COOKIE, "")
    return token if _CSRF_RE.match(token) else None


def new_csrf() -> str:
    return secrets.token_urlsafe(32)


def csrf_matches(request: Request, sent: str | None) -> bool:
    cookie = csrf_cookie(request)
    return bool(cookie and sent) and hmac.compare_digest(cookie, str(sent))


def set_csrf_cookie(response: Response, token: str, request: Request | None = None) -> None:
    # HttpOnly: page scripts read the token from the page itself, never from the cookie
    response.set_cookie(CSRF_COOKIE, token, max_age=CSRF_MAX_AGE, httponly=True, samesite="strict",
                        secure=_secure(request), path="/")


# ---------- brute-force protection (per IP, per scope) ----------

def _prune(now: float) -> None:
    """Keep the in-memory counters small: drop keys whose attempts have all expired."""
    if len(_fails) > 5000:
        for key in [k for k, v in _fails.items() if not v or now - v[-1] >= LOCK_SECONDS]:
            _fails.pop(key, None)
    if len(_registers) > 5000:
        for key in [k for k, v in _registers.items() if not v or now - v[-1] >= REGISTER_WINDOW]:
            _registers.pop(key, None)


def _recent(key, now: float) -> int:
    if key not in _fails:
        return 0
    _fails[key] = [t for t in _fails[key] if now - t < LOCK_SECONDS]
    if not _fails[key]:
        _fails.pop(key, None)
        return 0
    return len(_fails[key])


def _account_key(scope: str, account: str | None):
    return (f"{scope}:account", (account or "").strip().lower()) if account is not None else None


def locked_out(request: Request, scope: str = "admin", account: str | None = None) -> bool:
    now = time.time()
    _prune(now)
    if _recent((scope, _client_ip(request)), now) >= MAX_FAILS:
        return True
    key = _account_key(scope, account)
    return bool(key) and _recent(key, now) >= MAX_ACCOUNT_FAILS


def _guard(request: Request, scope: str, account: str | None = None) -> None:
    if locked_out(request, scope, account):
        raise HTTPException(429, "محاولات كثيرة، حاول بعد 5 دقائق")


def _record(request: Request, scope: str, ok: bool, account: str | None = None) -> None:
    key = (scope, _client_ip(request))
    acct = _account_key(scope, account)
    if ok:
        _fails.pop(key, None)
        if acct:
            _fails.pop(acct, None)
    else:
        now = time.time()
        _fails[key].append(now)
        if acct:
            _fails[acct].append(now)
        log.warning("failed %s login attempt ip=%s", scope, key[1])


def guard_register(request: Request) -> None:
    """Failed sign-ups count like failed logins; successful ones are capped per IP per hour."""
    _guard(request, "register")
    now, ip = time.time(), _client_ip(request)
    _registers[ip] = [t for t in _registers.get(ip, []) if now - t < REGISTER_WINDOW]
    if len(_registers[ip]) >= MAX_REGISTERS:
        raise HTTPException(429, "تم إنشاء حسابات كثيرة من هذا الجهاز، حاول لاحقًا.")


def record_register(request: Request) -> None:
    _registers[_client_ip(request)].append(time.time())


# ---------- admin ----------

def admin_passcode_ready() -> None:
    db.init()  # seeds the hash from ADMIN_PASSCODE on first run and logs a warning when it is missing


def using_default() -> bool:
    return db.admin_passcode_is_default()


def check_passcode(request: Request, passcode: str) -> bool:
    _guard(request, "admin", "admin")  # the passcode is one secret: also limited across all IPs
    if db.admin_passcode_is_default() and is_https(request) and os.getenv("ALLOW_DEV_PASSCODE", "0") != "1":
        # the public development passcode must never open a deployed (HTTPS) admin panel
        raise HTTPException(403, "رمز التطوير الافتراضي غير مسموح على الخادم المنشور؛ اضبط ADMIN_PASSCODE_RESET ثم أعد التشغيل.")
    ok = db.check_admin_passcode(passcode.strip())
    _record(request, "admin", ok, "admin")
    return ok


def start_session(response: Response, request: Request | None = None) -> None:
    token = _serializer("admin-auth").dumps({"role": "admin", "iat": int(time.time()), "fp": _fp(db.admin_passcode_hash())})
    response.set_cookie(COOKIE, token, max_age=MAX_AGE, httponly=True, samesite="strict", secure=_secure(request), path="/")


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
    _guard(request, "admin", "admin")
    if not db.check_admin_passcode(current.strip()):
        _record(request, "admin", False, "admin")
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
    _guard(request, "user", username)
    try:
        user = db.authenticate(username, password)
    except db.AccountError:
        _record(request, "user", True, username)
        raise
    _record(request, "user", user is not None, username)
    return user


def change_user_password(request: Request, user: dict, current: str, new: str, confirm: str) -> None:
    """A signed-in user changes their own password: the current one is checked (and wrong guesses count like
    failed logins), then the new one must meet the password policy. Neither is ever logged."""
    _guard(request, "user", user["username"])
    row = db.get_user(user["id"])
    if not row or not db.verify_secret(current or "", row["password_hash"]):
        _record(request, "user", False, user["username"])
        raise HTTPException(400, "كلمة المرور الحالية غير صحيحة.")
    _record(request, "user", True, user["username"])
    if new == current:
        raise HTTPException(400, "كلمة المرور الجديدة مطابقة للحالية؛ اختر كلمة مرور مختلفة.")
    msg = passwords.problem(new, user["username"])
    if msg:
        raise HTTPException(400, msg)
    if new != confirm:
        raise HTTPException(400, "تأكيد كلمة المرور الجديدة غير مطابق.")
    try:
        db.set_password(user["id"], new)
    except db.AccountError as exc:
        raise HTTPException(400, str(exc))
    log.info("password changed by user id=%s", user["id"])


def start_user_session(response: Response, user: dict, request: Request | None = None) -> str:
    """A sign-in is a device of the account; past the limit (db.max_devices) the one used longest ago is signed out."""
    import activity
    agent = request.headers.get("user-agent", "") if request is not None else ""
    ip = activity.mask_ip(_client_ip(request)) if request is not None else ""
    did, evicted = db.device_add(user["id"], activity.device(agent), ip)
    for _ in range(evicted):
        activity.record(request, user["id"], "device_evicted")
    token = _serializer("user-auth").dumps({"uid": user["id"], "fp": _fp(user["password_hash"]), "did": did})
    response.set_cookie(USER_COOKIE, token, max_age=USER_MAX_AGE, httponly=True, samesite="lax", secure=_secure(request), path="/")
    return did


def device_id(request: Request) -> str:
    """This browser's device of the signed-in account ("" for an older session)."""
    try:
        return str(_serializer("user-auth").loads(request.cookies.get(USER_COOKIE, ""), max_age=USER_MAX_AGE).get("did") or "")
    except (BadSignature, SignatureExpired):
        return ""


def user_logout(response: Response, request: Request | None = None, uid: int | None = None) -> None:
    if request is not None and uid:
        did = device_id(request)
        if did:
            db.device_drop(uid, did)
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
    # a session from before devices were kept carries none and stays valid until it ends (30 days at most)
    if data.get("did") and not db.device_ok(user["id"], str(data["did"])):
        return None  # signed out: the account was opened on newer devices, or «الخروج من الأجهزة الأخرى»
    return {"id": user["id"], "username": user["username"], "full_name": user["full_name"],
            "organization": user["organization"], "has_logo": bool(user["logo_file"]), "logo_file": user["logo_file"],
            "brand_at": user.get("brand_at"), "cleanup_days": int(user.get("cleanup_days") or 0),
            "cleanup_at": user.get("cleanup_at"), "prefs": db.get_prefs(user),
            "brand_colors": db.brand_colors(user), "school_role": user.get("school_role"), "school_id": user.get("school_id"),
            **_terms_seen(user["id"])}


def _terms_seen(uid: int) -> dict:
    """This request is this account's: the words of the pages and files follow its school or institute (terms.py)."""
    import terms
    terms.UID.set(uid)
    return {}


class LoginRequired(HTTPException):
    """No valid user session. Page navigations are redirected to the sign-in page (main.py turns this into a
    303 with ?next=), requests from scripts get a 401 JSON answer."""

    def __init__(self):
        super().__init__(401, "يرجى تسجيل الدخول أولًا.")


def require_user(request: Request) -> dict:
    user = current_user(request)
    if not user:
        raise LoginRequired()
    return user
