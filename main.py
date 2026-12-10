import base64
import io
import re
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

import auth
import db
import llm
import storage
import uploads
from analyzer import AnalysisError
from tools import REGISTRY, enabled_tools, get_enabled

BASE = Path(__file__).parent
MAX_FILE_MB = 20
MAX_FILES = 10
MAX_LOGO_MB = 2
MAX_IMAGE_MB = 10
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp")

app = FastAPI(title="منصة أدوات الإنتاجية اليومية", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
templates = Jinja2Templates(directory=BASE / "templates")
auth.admin_passcode_ready()  # creates the database and seeds the admin passcode hash on first run


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    if request.url.path.startswith("/admin"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    storage.log_error(f"http {request.method} {request.url.path}", exc)
    return JSONResponse({"detail": "حدث خطأ غير متوقع، يرجى المحاولة لاحقًا."}, status_code=500)


def _decode_logo(value: str | None) -> bytes | None:
    if not value:
        return None
    m = re.match(r"^data:image/(png|jpe?g|webp|gif);base64,(.+)$", value, re.S)
    if not m:
        raise HTTPException(400, "صيغة الشعار غير مدعومة (PNG أو JPG أو WEBP)")
    data = base64.b64decode(m.group(2), validate=False)
    if len(data) > MAX_LOGO_MB * 1024 * 1024:
        raise HTTPException(400, f"حجم الشعار يتجاوز {MAX_LOGO_MB} ميجابايت")
    from PIL import Image
    try:
        Image.open(io.BytesIO(data)).verify()
    except Exception:
        raise HTTPException(400, "ملف الشعار غير صالح")
    return data


async def _close(files) -> None:
    for f in files or []:
        await f.close()


# ---------- User ----------

def _profile_json(user: dict | None) -> dict | None:
    """What the tools pre-fill from the signed-in user's profile."""
    if not user:
        return None
    return {"full_name": user["full_name"], "organization": user["organization"],
            "logo_url": f"/profile/logo?v={user['logo_file'][-12:-4]}" if user["has_logo"] else None}


@app.get("/", response_class=HTMLResponse)
async def user_page(request: Request):
    storage.track("visits")
    tools = enabled_tools()
    user = auth.current_user(request)
    ctx = {"tools": tools, "max_mb": MAX_FILE_MB, "max_image_mb": MAX_IMAGE_MB,
           "user": user, "profile": _profile_json(user), "is_admin": auth.is_admin(request)}
    for t in tools:
        ctx.update(t.context())
    return templates.TemplateResponse(request, "user.html", ctx)


# ---------- User accounts (optional: every tool works for visitors) ----------

async def _json_body(request: Request) -> dict:
    if not request.headers.get("content-type", "").startswith("application/json"):
        raise HTTPException(415, "طلب غير صالح")
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "طلب غير صالح")
    if not isinstance(body, dict):
        raise HTTPException(400, "طلب غير صالح")
    return body


def _user_json(user: dict) -> dict:
    return {"id": user["id"], "username": user["username"], "full_name": user["full_name"],
            "organization": user.get("organization", "")}


@app.post("/auth/register")
async def user_register(request: Request):
    body = await _json_body(request)
    auth._guard(request, "register")
    try:
        user = await run_in_threadpool(db.create_user, str(body.get("username") or "")[:64],
                                       str(body.get("password") or "")[:200], str(body.get("full_name") or "")[:200])
    except db.AccountError as exc:
        auth._record(request, "register", False)
        raise HTTPException(400, str(exc))
    storage.track("user_register")
    response = JSONResponse({"ok": True, "user": _user_json(user)})
    auth.start_user_session(response, user)
    return response


@app.post("/auth/login")
async def user_login(request: Request):
    body = await _json_body(request)
    username, password = str(body.get("username") or "")[:64], str(body.get("password") or "")[:200]
    if not username or not password:
        raise HTTPException(400, "يرجى إدخال اسم المستخدم وكلمة المرور.")
    try:
        user = await run_in_threadpool(auth.user_login, request, username, password)
    except db.AccountError as exc:
        raise HTTPException(403, str(exc))
    if not user:
        raise HTTPException(401, "اسم المستخدم أو كلمة المرور غير صحيحة.")
    storage.track("user_login")
    response = JSONResponse({"ok": True, "user": _user_json(user)})
    auth.start_user_session(response, user)
    return response


@app.post("/auth/logout")
async def user_logout(request: Request):
    response = JSONResponse({"ok": True})
    auth.user_logout(response)
    auth.logout(response)
    return response


@app.get("/auth/me")
async def whoami(request: Request):
    user = auth.current_user(request)
    return {"user": _user_json(user) if user else None, "profile": _profile_json(user), "is_admin": auth.is_admin(request)}


# ---------- Profile (signed-in users) ----------

@app.get("/profile", response_class=HTMLResponse)
async def profile_page(request: Request):
    user = auth.current_user(request)
    if not user:
        return RedirectResponse("/?login=1&next=profile", status_code=303)
    return templates.TemplateResponse(request, "profile.html", {
        "user": user, "profile": _profile_json(user), "is_admin": auth.is_admin(request)})


@app.post("/profile")
async def profile_save(request: Request):
    user = auth.require_user(request)
    body = await _json_body(request)
    try:
        updated = await run_in_threadpool(db.update_user, user["id"],
                                          full_name=str(body.get("full_name") or "")[:200],
                                          organization=str(body.get("organization") or "")[:300])
    except db.AccountError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "user": _user_json(updated)}


@app.post("/profile/logo")
async def profile_logo_upload(request: Request, file: UploadFile = File(...)):
    user = auth.require_user(request)
    try:
        name = Path(file.filename or "").name.lower()
        if not name.endswith((".png", ".jpg", ".jpeg")):
            raise HTTPException(400, "صيغة الشعار غير مدعومة، استخدم PNG أو JPG.")
        data = await file.read(uploads.MAX_LOGO_BYTES + 1)
    finally:
        await file.close()
    try:
        new = await run_in_threadpool(uploads.save_logo, user["id"], data)
    except uploads.UploadError as exc:
        raise HTTPException(400, str(exc))
    old = await run_in_threadpool(db.set_logo, user["id"], new)
    uploads.delete_logo(old)
    return {"ok": True, "logo_url": _profile_json({**user, "has_logo": True, "logo_file": new})["logo_url"]}


@app.delete("/profile/logo")
async def profile_logo_delete(request: Request):
    user = auth.require_user(request)
    old = await run_in_threadpool(db.set_logo, user["id"], None)
    uploads.delete_logo(old)
    return {"ok": True}


@app.get("/profile/logo")
async def profile_logo(request: Request):
    user = auth.require_user(request)  # each user can only read their own logo
    path = uploads.logo_path(user["logo_file"])
    if not path:
        raise HTTPException(404, "لا يوجد شعار")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@app.get("/tools")
async def list_tools():
    return [t.public() for t in enabled_tools()]


@app.post("/tools/{tool_id}/process")
async def process(tool_id: str, request: Request, files: list[UploadFile] = File(...)):
    tool = get_enabled(tool_id)
    if not tool:
        raise HTTPException(404, "الأداة غير متاحة حاليًا")
    limit_files = min(MAX_FILES, tool.max_files)
    if not files or len(files) > limit_files:
        await _close(files)
        raise HTTPException(400, "يمكن رفع ملف واحد فقط" if limit_files == 1 else f"يمكن رفع من 1 إلى {limit_files} ملفات")
    form = await request.form()
    options = {k: str(v)[:100] for k, v in form.items() if isinstance(v, str)}
    payload = []
    try:
        for f in files:
            name = Path(f.filename or "file").name
            if tool.accept and not name.lower().endswith(tuple(tool.accept)):
                raise HTTPException(400, f"صيغة الملف «{name}» غير مدعومة")
            limit = MAX_IMAGE_MB if name.lower().endswith(IMAGE_EXT) else MAX_FILE_MB
            data = await f.read(limit * 1024 * 1024 + 1)
            if len(data) > limit * 1024 * 1024:
                raise HTTPException(400, f"حجم الملف «{name}» يتجاوز {limit} ميجابايت")
            if not data:
                raise HTTPException(400, f"الملف «{name}» فارغ")
            payload.append((name, data))
        result = await run_in_threadpool(tool.process, payload, options)
    except AnalysisError as exc:
        raise HTTPException(422, str(exc))
    finally:
        await _close(files)
    storage.track("process", tool.id)
    storage.track("files", tool.id, len(payload))
    return result


@app.post("/tools/{tool_id}/export/{fmt}")
async def export(tool_id: str, fmt: str, request: Request):
    tool = get_enabled(tool_id)
    if not tool:
        raise HTTPException(404, "الأداة غير متاحة حاليًا")
    body = await request.json()
    logo = _decode_logo(body.get("logo"))
    try:
        res = await run_in_threadpool(tool.export, body, fmt, logo)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    storage.track(f"export_{fmt}", tool.id)
    return Response(res.content, media_type=res.media_type, headers={
        "Content-Disposition": f"attachment; filename=\"{res.filename}\"; filename*=UTF-8''{quote(res.filename)}"})


@app.post("/tools/{tool_id}/action/{name}")
async def tool_action(tool_id: str, name: str, request: Request):
    tool = get_enabled(tool_id)
    if not tool:
        raise HTTPException(404, "الأداة غير متاحة حاليًا")
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "طلب غير صالح")
    if not isinstance(body, dict):
        raise HTTPException(400, "طلب غير صالح")
    try:
        return await run_in_threadpool(tool.action, name, body)
    except (ValueError, AnalysisError) as exc:
        raise HTTPException(400, str(exc))


# ---------- Admin ----------

def _admin_view(request: Request, error: str = "", status: int = 200):
    return templates.TemplateResponse(request, "admin.html", {"logged_in": auth.is_admin(request), "error": error},
                                      status_code=status)


@app.get("/admin", response_class=HTMLResponse)
async def admin_page(request: Request):
    return _admin_view(request)


async def _read_passcode(request: Request) -> tuple[str, bool]:
    """Returns (passcode, is_html_form). Accepts the HTML form or a JSON body."""
    ctype = request.headers.get("content-type", "")
    if ctype.startswith(("application/x-www-form-urlencoded", "multipart/form-data")):
        form = await request.form()
        return str(form.get("passcode") or form.get("password") or "")[:200], True
    try:
        body = await request.json()
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    return str(body.get("passcode") or body.get("password") or "")[:200], False


@app.post("/admin/login")
async def admin_login(request: Request):
    passcode, is_form = await _read_passcode(request)
    try:
        ok = bool(passcode) and await run_in_threadpool(auth.check_passcode, request, passcode)
    except HTTPException as exc:  # lockout
        if is_form:
            return _admin_view(request, exc.detail, exc.status_code)
        raise
    if not ok:
        storage.log_error("admin.login", "Failed admin login attempt", {"ip": request.client.host if request.client else ""})
        message = "الرمز السري غير صحيح، حاول مرة أخرى." if passcode else "يرجى إدخال الرمز السري."
        if is_form:
            return _admin_view(request, message, 401)
        raise HTTPException(401, message)
    response = RedirectResponse("/admin", status_code=303) if is_form else JSONResponse({"ok": True})
    auth.start_session(response)
    return response


@app.post("/admin/logout")
async def admin_logout(request: Request):
    is_json = request.headers.get("content-type", "").startswith("application/json")
    response = JSONResponse({"ok": True}) if is_json else RedirectResponse("/admin", status_code=303)
    auth.logout(response)
    return response


def _mask(key: str) -> str:
    return f"{key[:4]}…{key[-4:]}" if len(key) > 10 else ("••••" if key else "")


@app.get("/admin/api/overview", dependencies=[Depends(auth.require_admin)])
async def admin_overview():
    key, source = storage.gemini_key()
    disabled = set(storage.load_settings()["disabled_tools"])
    return {
        "api_key": {"masked": _mask(key), "source": source, "model": llm.MODEL},
        "tools": [{**t.public(), "enabled": t.id not in disabled} for t in REGISTRY.values()],
        "stats": storage.stats(),
        "errors": storage.errors(100),
        "default_password": auth.using_default(),
        "users": {"count": db.count_users(), "recent": db.list_users()},
    }


@app.post("/admin/api/key", dependencies=[Depends(auth.require_admin)])
async def admin_set_key(request: Request):
    key = str((await request.json()).get("key", "")).strip()
    if key and not re.fullmatch(r"[A-Za-z0-9_\-]{20,200}", key):
        raise HTTPException(400, "صيغة المفتاح غير صحيحة")
    storage.update_settings(gemini_api_key=key)
    return {"ok": True}


@app.post("/admin/api/key/test", dependencies=[Depends(auth.require_admin)])
async def admin_test_key():
    try:
        reply = await run_in_threadpool(llm.test_key)
    except Exception as exc:
        storage.log_error("admin.key_test", exc)
        raise HTTPException(400, f"فشل الاختبار: {type(exc).__name__}: {str(exc)[:200]}")
    return {"ok": True, "reply": reply[:100]}


@app.post("/admin/api/tools/{tool_id}", dependencies=[Depends(auth.require_admin)])
async def admin_toggle_tool(tool_id: str, request: Request):
    if tool_id not in REGISTRY:
        raise HTTPException(404, "أداة غير معروفة")
    enabled = bool((await request.json()).get("enabled"))
    disabled = set(storage.load_settings()["disabled_tools"])
    (disabled.discard if enabled else disabled.add)(tool_id)
    storage.update_settings(disabled_tools=sorted(disabled))
    return {"ok": True}


@app.post("/admin/api/passcode", dependencies=[Depends(auth.require_admin)])
async def admin_change_passcode(request: Request):
    body = await _json_body(request)
    await run_in_threadpool(auth.change_passcode, request, str(body.get("current") or "")[:200],
                            str(body.get("new") or "")[:200], str(body.get("confirm") or "")[:200])
    response = JSONResponse({"ok": True})
    auth.start_session(response)  # keep this admin signed in; other admin sessions end with the old passcode
    return response


@app.delete("/admin/api/users/{user_id}", dependencies=[Depends(auth.require_admin)])
async def admin_delete_user(user_id: int):
    deleted, logo = await run_in_threadpool(db.delete_user, user_id)
    if not deleted:
        raise HTTPException(404, "المستخدم غير موجود")
    uploads.delete_logo(logo)
    return {"ok": True}


@app.post("/admin/api/users/{user_id}", dependencies=[Depends(auth.require_admin)])
async def admin_update_user(user_id: int, request: Request):
    body = await _json_body(request)
    fields = {}
    for key, limit in (("username", 64), ("full_name", 200), ("organization", 300)):
        if key in body:
            fields[key] = str(body.get(key) or "")[:limit]
    if "is_active" in body:
        fields["is_active"] = bool(body["is_active"])
    try:
        user = await run_in_threadpool(lambda: db.update_user(user_id, **fields))
    except LookupError:
        raise HTTPException(404, "المستخدم غير موجود")
    except db.AccountError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "user": {**_user_json(user), "is_active": bool(user["is_active"])}}


@app.post("/admin/api/users/{user_id}/password", dependencies=[Depends(auth.require_admin)])
async def admin_reset_password(user_id: int, request: Request):
    body = await _json_body(request)
    password, confirm = str(body.get("password") or "")[:200], str(body.get("confirm") or "")[:200]
    if password != confirm:
        raise HTTPException(400, "تأكيد كلمة المرور غير مطابق.")
    try:
        await run_in_threadpool(db.set_password, user_id, password)
    except LookupError:
        raise HTTPException(404, "المستخدم غير موجود")
    except db.AccountError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True}


@app.delete("/admin/api/errors", dependencies=[Depends(auth.require_admin)])
async def admin_clear_errors():
    storage.clear_errors()
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000)
