import hashlib
import hmac
import logging
import os
import time
from collections import defaultdict

from fastapi import HTTPException, Request, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

import storage

COOKIE = "admin_session"
MAX_AGE = 8 * 3600
MAX_FAILS = 5
LOCK_SECONDS = 300

DEV_PASSCODE = "admin123"  # local development only; never used when ADMIN_PASSCODE is set

_fails: dict[str, list[float]] = defaultdict(list)
_warned = False
log = logging.getLogger("platform.auth")


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(storage.load_settings()["secret_key"], salt="admin-auth")


def admin_passcode() -> str:
    """ADMIN_PASSCODE, then the older ADMIN_PASSWORD name, then a development-only default (logged loudly)."""
    global _warned
    code = (os.getenv("ADMIN_PASSCODE") or os.getenv("ADMIN_PASSWORD") or "").strip()
    if code:
        return code
    if not _warned:
        log.warning("ADMIN_PASSCODE is not set: using the development passcode. Set ADMIN_PASSCODE before deploying.")
        _warned = True
    return DEV_PASSCODE


def using_default() -> bool:
    return admin_passcode() == DEV_PASSCODE


def _fingerprint() -> str:
    """Ties sessions to the current passcode: changing ADMIN_PASSCODE signs everyone out."""
    return hmac.new(admin_passcode().encode(), b"admin-session", hashlib.sha256).hexdigest()[:16]


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def locked_out(request: Request) -> bool:
    now = time.time()
    hits = [t for t in _fails[_client_ip(request)] if now - t < LOCK_SECONDS]
    _fails[_client_ip(request)] = hits
    return len(hits) >= MAX_FAILS


def check_passcode(request: Request, passcode: str) -> bool:
    """Constant-time check with a per-IP lockout after repeated failures."""
    if locked_out(request):
        raise HTTPException(429, "محاولات كثيرة، حاول بعد 5 دقائق")
    if not hmac.compare_digest(passcode.strip().encode(), admin_passcode().encode()):
        _fails[_client_ip(request)].append(time.time())
        log.warning("failed admin passcode attempt ip=%s", _client_ip(request))
        return False
    _fails.pop(_client_ip(request), None)
    return True


def start_session(response: Response) -> None:
    token = _serializer().dumps({"role": "admin", "iat": int(time.time()), "fp": _fingerprint()})
    response.set_cookie(
        COOKIE, token, max_age=MAX_AGE, httponly=True, samesite="strict",
        secure=os.getenv("COOKIE_SECURE", "0") == "1", path="/",
    )


def logout(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/")


def is_admin(request: Request) -> bool:
    token = request.cookies.get(COOKIE)
    if not token:
        return False
    try:
        data = _serializer().loads(token, max_age=MAX_AGE)
    except (BadSignature, SignatureExpired):
        return False
    return data.get("role") == "admin" and hmac.compare_digest(str(data.get("fp", "")), _fingerprint())


def require_admin(request: Request) -> None:
    if not is_admin(request):
        raise HTTPException(401, "غير مصرح")
