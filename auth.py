import hmac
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

_fails: dict[str, list[float]] = defaultdict(list)


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(storage.load_settings()["secret_key"], salt="admin-auth")


def admin_password() -> str:
    return os.getenv("ADMIN_PASSWORD", "admin123")


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def locked_out(request: Request) -> bool:
    now = time.time()
    hits = [t for t in _fails[_client_ip(request)] if now - t < LOCK_SECONDS]
    _fails[_client_ip(request)] = hits
    return len(hits) >= MAX_FAILS


def login(request: Request, response: Response, password: str) -> bool:
    if locked_out(request):
        raise HTTPException(429, "محاولات كثيرة، حاول بعد 5 دقائق")
    if not hmac.compare_digest(password.encode(), admin_password().encode()):
        _fails[_client_ip(request)].append(time.time())
        return False
    _fails.pop(_client_ip(request), None)
    token = _serializer().dumps({"role": "admin", "iat": int(time.time())})
    response.set_cookie(
        COOKIE, token, max_age=MAX_AGE, httponly=True, samesite="strict",
        secure=os.getenv("COOKIE_SECURE", "0") == "1", path="/",
    )
    return True


def logout(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/")


def is_admin(request: Request) -> bool:
    token = request.cookies.get(COOKIE)
    if not token:
        return False
    try:
        return _serializer().loads(token, max_age=MAX_AGE).get("role") == "admin"
    except (BadSignature, SignatureExpired):
        return False


def require_admin(request: Request) -> None:
    if not is_admin(request):
        raise HTTPException(401, "غير مصرح")
