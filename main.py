import functools
import base64
import io
import json
import re
import secrets
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

import safety  # noqa: F401  (sets the image decompression limits before anything opens an image)
import activity
import auth
import backups
import batch
import branding
import previews
import db
import llm
import feedback
import passwords
import pipelines
import portfolio
import portfolio_evidence
import portfolio_exporters
import samples
import storage
import storage_health
import audience
import billing
import tempfiles
import uploads
import user_files
import user_forms
import question_bank
import classes
import quizzes
import quiz_stats
import behaviour
import paper_exams
import remedial
import timetable
import org_timetable
import org_classes
import portfolio_school
import portfolio_share
import portfolio_review
import lesson_ai
import bank_catalog
import shared_bank
import portfolio_designs
import mathtext
import pdf_text
import class_activities
import lesson_builder
import student_report
import school_calendar
import monthly
import terms
import certificates
from analyzer import AnalysisError
from reportlab.platypus.doctemplate import LayoutError
from tools import REGISTRY, enabled_tools, get_enabled

BASE = Path(__file__).parent
MAX_FILE_MB = 50  # one uploaded file; tools that hold a whole sheet in memory keep a lower limit of their own
MAX_BOOK_MB = 100  # a whole textbook, uploaded by the admin for «بنك منجزي»
MAX_FILES = 10
MAX_LOGO_MB = 5
MAX_IMAGE_MB = 20
MAX_JSON_MB = 16  # exports carry the page data plus an optional 2 MB logo as base64
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp")

@asynccontextmanager
async def lifespan(_app):
    # working files of the tools: swept at start-up (leftovers of the previous run) and every 15 minutes after
    tempfiles.start_background()
    user_files.start_cleanup_background()  # accounts that turned on auto-cleanup: checked every hour
    backups.start_background()  # the automatic database backup, when the admin turned it on
    try:  # ready question files (bank_seed/) join the admin's drafts once, for review before publishing
        shared_bank.add_seeds()
    except Exception as exc:
        storage.log_error("bank.seed", exc, {})
    yield


app = FastAPI(title="منجزي", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
class _Static(StaticFiles):
    """The platform's own files: a link with ?v= (static_url) is kept a year; fonts and pictures a week; anything else is
    checked again on each visit (its ETag makes that a short 304)."""
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            if b"v=" in scope.get("query_string", b""):
                response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            elif path.endswith((".woff2", ".woff", ".ttf", ".png", ".jpg", ".svg", ".ico", ".webp")):
                response.headers["Cache-Control"] = "public, max-age=604800"
            else:
                response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", _Static(directory=BASE / "static"), name="static")
templates = Jinja2Templates(directory=BASE / "templates")
# every page gets the tool list for the quick-jump palette (Ctrl+K)
templates.env.filters["math"] = mathtext.html  # a question's «$…$» drawn as an equation (mathtext.py)
templates.env.globals["csrf_token"] = lambda request: getattr(getattr(request, "state", None), "csrf", "")

_static_versions: dict[str, str] = {}


def static_url(path: str) -> str:
    """/static/<path>?v=<the file's change time>: the browser keeps it for a year and fetches it again only once it
    changes (a new deploy)."""
    v = _static_versions.get(path)
    if v is None:
        try:
            v = format(int((BASE / "static" / path).stat().st_mtime), "x")
        except OSError:
            v = "0"
        _static_versions[path] = v
    return f"/static/{path}?v={v}"


templates.env.globals["static_url"] = static_url


def _terms_config(kind: str | None = None) -> dict | None:
    """The words of the page (terms.py) for the signed-in account's school or institute; None: the general words."""
    kind = terms.current() if kind is None else kind
    return {"kind": kind, "rules": terms.for_js()} if kind else None


templates.env.globals["terms_config"] = _terms_config
templates.env.globals["smart_on"] = lambda: lesson_ai.switched_on() and llm.available()
templates.env.globals["pf_waiting"] = lambda sid: portfolio_review.waiting(sid)  # the management tab's count
templates.env.globals["password_policy"] = passwords.policy
templates.env.globals["orgs_of"] = lambda user: billing.orgs_of(user["id"]) if user and user.get("id") and user.get("school_id") else []
templates.env.globals["nav_tools"] = lambda: [{"id": t.id, "name": t.name, "description": t.description, "accept": t.accept,
                                                "max_files": t.max_files, "sample": samples.info(t.id),
                                                "max_mb": t.max_mb or MAX_FILE_MB}
                                               for t in enabled_tools()]
storage.check_secret_key()
auth.admin_passcode_ready()  # creates the database and seeds the admin passcode hash on first run


class BodyLimit:
    """Caps request bodies before they are read into memory or spooled to disk: by Content-Length up front,
    and while streaming for chunked uploads that send no length."""

    def __init__(self, app):
        self.app = app

    @staticmethod
    def limit(path: str) -> int:
        mb = 1024 * 1024
        parts = path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "tools" and parts[2] == "process":
            tool = REGISTRY.get(parts[1])
            per_file = (tool.max_mb if tool and tool.max_mb else MAX_FILE_MB) * mb
            return max(1, tool.max_files if tool else 1) * per_file + mb
        if len(parts) == 4 and parts[:2] == ["profile", "pipelines"] and parts[3] == "run":
            return MAX_FILE_MB * mb + mb  # one file, like a tool upload
        if path == "/admin/api/bank/draft":
            return MAX_BOOK_MB * mb + mb
        if path == "/profile/logo":
            return MAX_LOGO_MB * mb + 64 * 1024
        if path == "/profile/forms":
            return max(k["max_mb"] for k in user_forms.KINDS.values()) * mb + mb
        if path.startswith("/profile/tool-data/"):
            return db.MAX_TOOL_DATA + 4096
        if path.startswith("/profile/drafts/"):
            return db.MAX_DRAFT + 8192
        if path == "/portfolio/api/files":
            return max(portfolio_evidence.MAX_BYTES.values()) + mb
        return MAX_JSON_MB * mb

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in UNSAFE_METHODS:
            return await self.app(scope, receive, send)
        limit = self.limit(scope["path"])
        length = dict(scope["headers"]).get(b"content-length")
        if length is not None:
            try:
                too_big = int(length) > limit
            except ValueError:
                too_big = True
            if too_big:
                response = JSONResponse({"detail": TOO_LARGE}, status_code=413)
                return await response(scope, receive, send)
        seen = 0

        async def limited():
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    raise HTTPException(413, TOO_LARGE)
            return message

        await self.app(scope, limited, send)


TOO_LARGE = "حجم الطلب أكبر من المسموح."
app.add_middleware(BodyLimit)  # added before the headers middleware, so its 413 replies get the headers too


class _Compress:
    """gzip for text only: the pages, their scripts and styles, and JSON replies. Files the tools make (PDF, Word,
    Excel, ZIP, pictures) are already compressed and go out as they are."""
    TEXT = (".js", ".css", ".svg", ".json", ".webmanifest", ".txt", ".xml")

    def __init__(self, app):
        from starlette.middleware.gzip import GZipMiddleware
        from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES
        done = ("application/pdf", "application/zip", "application/octet-stream", "image/png", "image/jpeg", "image/webp",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "application/vnd.openxmlformats-officedocument.presentationml.presentation")
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=1024, compresslevel=6, exclude_content_types=DEFAULT_EXCLUDED_CONTENT_TYPES + done)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            last = path.rsplit("/", 1)[-1]
            if (path.startswith("/static/") and path.endswith(self.TEXT)) or (not path.startswith("/static/") and "." not in last) \
                    or path.endswith((".webmanifest", ".xml", ".txt")):
                headers = dict(scope.get("headers") or [])
                if b"text/event-stream" not in headers.get(b"accept", b""):
                    return await self.gzip(scope, receive, send)
        return await self.app(scope, receive, send)


app.add_middleware(_Compress)


CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
       "font-src 'self' data:; img-src 'self' data: blob:; media-src 'self' data: blob:; "
       "connect-src 'self'; frame-src 'self' blob:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'")
PRIVATE_PREFIXES = ("/admin", "/profile", "/auth")
SHARE_PREFIX = "/s/"
CSRF_PREFIXES = PRIVATE_PREFIXES + ("/portfolio",)  # sign-in, account, files, every admin action, the portfolio wizard
NATIVE_FORMS = {"/admin/login", "/admin/logout"}  # plain HTML forms: their hidden field is checked by the handler
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _same_origin(request: Request) -> bool:
    """Defence in depth against CSRF: a browser always sends Origin on cross-site POST/PUT/DELETE, and
    Sec-Fetch-Site where supported. Requests without them (scripts, older browsers) rely on SameSite cookies."""
    if request.headers.get("sec-fetch-site", "") == "cross-site":
        return False
    origin = request.headers.get("origin")
    if not origin:
        return True
    if origin == "null":
        return False
    hosts = {request.headers.get("host", "")} | {h.strip() for h in request.headers.get("x-forwarded-host", "").split(",") if h.strip()}
    return urlsplit(origin).netloc in hosts


def _csrf_rejected(request: Request) -> bool:
    if request.method not in UNSAFE_METHODS or not request.url.path.startswith(CSRF_PREFIXES):
        return False
    sent = request.headers.get(auth.CSRF_HEADER)
    if sent is None and request.url.path in NATIVE_FORMS and \
            request.headers.get("content-type", "").startswith(("application/x-www-form-urlencoded", "multipart/form-data")):
        return False  # the handler reads the form and checks its csrf_token field
    return not auth.csrf_matches(request, sent)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    cookie_token = auth.csrf_cookie(request)
    request.state.csrf = cookie_token or auth.new_csrf()
    if request.method in UNSAFE_METHODS and not _same_origin(request):
        response = JSONResponse({"detail": "طلب مرفوض من مصدر خارجي."}, status_code=403)
    elif _csrf_rejected(request):
        # server log only: a flood of forged requests must not push real errors out of the admin's error list
        storage.logger.warning("csrf: rejected %s %s ip=%s", request.method, request.url.path,
                               request.client.host if request.client else "")
        response = JSONResponse({"detail": auth.CSRF_MESSAGE}, status_code=403)
    else:
        response = await call_next(request)
    if not cookie_token:  # first visit (or a malformed cookie): issue the token the page was rendered with
        auth.set_csrf_cookie(response, request.state.csrf, request)
    h = response.headers
    h["X-Content-Type-Options"] = "nosniff"
    h["X-Frame-Options"] = "SAMEORIGIN"
    h["Referrer-Policy"] = "strict-origin-when-cross-origin"
    h["Content-Security-Policy"] = CSP
    h["Permissions-Policy"] = "camera=(), microphone=(self), geolocation=(), payment=(), usb=()"  # the mic: dictation in معد الأسئلة
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    h["Cross-Origin-Resource-Policy"] = "same-origin"
    if auth.is_https(request):
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.url.path.startswith(SHARE_PREFIX):  # the link is the key: never leaked to other sites, kept or indexed
        h["Referrer-Policy"] = "same-origin"  # never sent to other sites; "no-referrer" would make forms send Origin: null
        h["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        h["Cache-Control"] = "no-store"
    if request.url.path.startswith(PRIVATE_PREFIXES) and "cache-control" not in h:
        h["Cache-Control"] = "no-store"  # account pages and data never end up in shared caches
    return response


# where a visitor may be sent back after signing in: our own account pages only, never another site
_NEXT_RE = re.compile(r"^/(?:profile(?:/[A-Za-z0-9_\-/]*)?|my-files|pipelines|classes|school(?:/join/[A-Za-z0-9_\-]{8,64})?)(?:#[a-z\-]{1,30})?$")


def safe_next(value) -> str:
    value = str(value or "").strip()[:200]
    if value == "profile":  # the older form of the link
        return "/profile"
    return value if _NEXT_RE.match(value) and "//" not in value else "/profile"


def login_redirect(next_path: str) -> RedirectResponse:
    return RedirectResponse(f"/login?next={quote(safe_next(next_path), safe='')}", status_code=303)


def _wants_page(request: Request) -> bool:
    return request.method == "GET" and "text/html" in request.headers.get("accept", "")


@app.exception_handler(auth.LoginRequired)
async def login_required(request: Request, exc: auth.LoginRequired):
    if _wants_page(request):  # a link or the address bar: show the sign-in page, then come back here
        return login_redirect(request.url.path)
    return JSONResponse({"detail": exc.detail}, status_code=401, headers={"Cache-Control": "no-store"})


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    """A wrong link opened in the browser gets a page in Arabic; the tools' own requests keep their JSON reply."""
    if exc.status_code == 404 and _wants_page(request):
        user = auth.current_user(request)
        return templates.TemplateResponse(request, "404.html", {"user": user, "is_admin": auth.is_admin(request), "page": "404"},
                                          status_code=404)
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return FileResponse(BASE / "static" / "favicon.ico", media_type="image/x-icon", headers={"Cache-Control": "public, max-age=604800"})


_health_log = __import__("logging").getLogger("platform.health")


def _health() -> tuple[bool, dict]:
    """Is the site able to serve: the database answers and the data folder can still be written."""
    import shutil
    checks = {}
    try:
        with db.connect() as conn:
            conn.execute("SELECT 1").fetchone()
        checks["database"] = "ok"
    except Exception:  # noqa: BLE001 - any failure means unhealthy; the reason stays in the server log
        _health_log.exception("health check: database")
        checks["database"] = "fail"
    try:
        probe = storage.DATA_DIR / ".health"
        probe.write_text("ok")
        probe.unlink()
        free = shutil.disk_usage(storage.DATA_DIR).free
        checks["disk"] = "ok" if free > 200 * 1024 * 1024 else "low"
    except OSError:
        _health_log.exception("health check: disk")
        checks["disk"] = "fail"
    return all(v == "ok" for v in checks.values()), checks


@app.api_route("/healthz", methods=["GET", "HEAD"], include_in_schema=False)
async def healthz():
    """For an outside monitor (UptimeRobot): 200 when healthy, 503 otherwise. Says nothing private."""
    ok, checks = await run_in_threadpool(_health)
    return JSONResponse({"ok": ok, **checks}, status_code=200 if ok else 503, headers={"Cache-Control": "no-store"})


@app.get("/robots.txt", include_in_schema=False)
async def robots(request: Request):
    return PlainTextResponse(f"User-agent: *\nDisallow: /admin\nDisallow: /healthz\nDisallow: /profile\nDisallow: /my-files\nDisallow: /share/\nDisallow: /q/\nDisallow: /p/\nDisallow: /r/\n"
                             f"Sitemap: {request.base_url}sitemap.xml\n")


@app.get("/sitemap.xml", include_in_schema=False)
async def sitemap(request: Request):
    base = str(request.base_url).rstrip("/")
    urls = "".join(f"<url><loc>{base}{p}</loc></url>" for p in ("/", "/pricing", "/portfolio", "/classes", "/pipelines", "/privacy", "/terms"))
    return Response(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>',
                    media_type="application/xml")


# ---------- plans, activation codes and school accounts (billing.py; nothing is locked until the admin turns it on) ----------

LEGAL_UPDATED = "2026-12-26"


@app.get("/privacy", response_class=HTMLResponse)
@app.get("/terms", response_class=HTMLResponse)
async def legal_page(request: Request):
    doc = "privacy" if request.url.path == "/privacy" else "terms"
    return templates.TemplateResponse(request, "legal.html", {
        "user": auth.current_user(request), "is_admin": auth.is_admin(request), "page": doc, "doc": doc,
        "contact": await run_in_threadpool(billing.contact_info), "updated": LEGAL_UPDATED,
        "external_reader": await run_in_threadpool(llm.available)})


@app.get("/pricing", response_class=HTMLResponse)
async def pricing_page(request: Request):
    return templates.TemplateResponse(request, "pricing.html", {
        "user": auth.current_user(request), "is_admin": auth.is_admin(request), "page": "pricing", "b": billing.public_plans()})


@app.get("/profile/plan")
async def my_plan(request: Request):
    user = auth.require_user(request)
    return await run_in_threadpool(billing.status, user["id"])


@app.post("/profile/plan/activate")
async def activate_plan(request: Request):
    user = auth.require_user(request)
    auth._guard(request, "activate", user["username"])
    try:
        done = await run_in_threadpool(billing.redeem, user["id"], str((await _json_body(request)).get("code") or "")[:64])
    except billing.BillingError as exc:
        auth._record(request, "activate", False, user["username"])
        raise HTTPException(400, str(exc))
    auth._record(request, "activate", True, user["username"])
    await run_in_threadpool(activity.record, request, user["id"], "plan_activated", done["name"])
    if done["plan"] in feedback.PAID:
        await run_in_threadpool(feedback.on_subscribed, user["id"])
    return {"ok": True, **done, "status": await run_in_threadpool(billing.status, user["id"])}


@app.post("/profile/plan/leave-school")
async def leave_school(request: Request):
    user = auth.require_user(request)
    body = await _json_body(request)
    sid = body.get("school") if isinstance(body, dict) and isinstance(body.get("school"), int) else None
    try:
        await run_in_threadpool(billing.leave_school, user["id"], sid)
    except billing.BillingError as exc:
        raise HTTPException(400, str(exc))
    await run_in_threadpool(activity.record, request, user["id"], "school_left")
    return {"ok": True, "status": await run_in_threadpool(billing.status, user["id"])}


@app.post("/profile/org/switch")
async def org_switch(request: Request):
    """The account's current school or institute: its words, calendar and pages follow it."""
    user = auth.require_user(request)
    body = await _json_body(request)
    try:
        st = await run_in_threadpool(billing.switch_org, user["id"], int(body.get("school") or 0))
    except (billing.BillingError, ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc) if isinstance(exc, billing.BillingError) else "طلب غير صالح")
    return {"ok": True, "status": st}


def _principal(request: Request) -> tuple[dict, dict]:
    user = auth.require_user(request)
    school = billing.principal_school(user["id"])
    if not school:
        raise HTTPException(403, "هذه الصفحة لمدير المدرسة أو المعهد.")
    return user, school


def _scheduler(request: Request) -> tuple[dict, dict]:
    """The manager or the vice (مشرف التدريب): the ones who set the members' timetables."""
    user = auth.require_user(request)
    org = billing.org_of(user["id"])
    if not org or user.get("school_role") not in org_timetable.EDITORS:
        raise HTTPException(403, "جداول الأعضاء يضعها المدير أو الوكيل أو مشرف التدريب.")
    return user, billing.get_school(org["id"])


@app.get("/school/timetables", response_class=HTMLResponse)
async def org_timetables_page(request: Request):
    user = auth.current_user(request)
    if not user:
        return login_redirect("/school/timetables")
    org = await run_in_threadpool(billing.org_of, user["id"])
    school = await run_in_threadpool(billing.get_school, org["id"]) if org and user.get("school_role") in org_timetable.EDITORS else None
    return templates.TemplateResponse(request, "org_timetable.html", {
        "user": user, "is_admin": auth.is_admin(request), "page": "org-timetable", "school": school})


@app.get("/school/api/timetables")
async def org_timetables_get(request: Request):
    _, school = await run_in_threadpool(_scheduler, request)
    return await run_in_threadpool(org_timetable.state, school["id"])


@app.put("/school/api/timetables/setup")
async def org_timetables_setup(request: Request):
    _, school = await run_in_threadpool(_scheduler, request)
    body = await _json_body(request)
    try:
        return await run_in_threadpool(org_timetable.set_setup, school["id"], body.get("rooms"), body.get("periods"))
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))


@app.get("/school/api/timetables/{member_id}/courses")
async def org_timetables_courses(member_id: int, request: Request):
    _, school = await run_in_threadpool(_scheduler, request)
    if member_id not in {m["id"] for m in school["members"]}:
        raise HTTPException(404, "هذا الحساب ليس من الأعضاء.")
    own = [g["name"] for g in await run_in_threadpool(db.bank_tree, member_id) if not g["archived"]]
    prepared = await run_in_threadpool(org_classes.names_for, school["id"], member_id)
    return {"courses": list(dict.fromkeys(prepared + own))}


@app.put("/school/api/timetables/{member_id}")
async def org_timetables_send(member_id: int, request: Request):
    user, school = await run_in_threadpool(_scheduler, request)
    by = f"{user.get('full_name') or user['username']}"
    try:
        return await run_in_threadpool(org_timetable.send, school["id"], member_id, (await _json_body(request)).get("cells"), by)
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))


@app.get("/school/sections", response_class=HTMLResponse)
async def org_sections_page(request: Request):
    """The supervisor's or the vice's prepared sections: name, diploma and level, students, and who teaches each subject."""
    user = auth.current_user(request)
    if not user:
        return login_redirect("/school/sections")
    org = await run_in_threadpool(billing.org_of, user["id"])
    school = await run_in_threadpool(billing.get_school, org["id"]) if org and user.get("school_role") in org_timetable.EDITORS else None
    return templates.TemplateResponse(request, "org_classes.html", {
        "user": user, "is_admin": auth.is_admin(request), "page": "org-sections", "school": school,
        "limits": {"sections": org_classes.MAX_SECTIONS, "subjects": org_classes.MAX_SUBJECTS, "students": classes.MAX_STUDENTS,
                   "name": question_bank.MAX_NAME}})


@app.get("/school/api/sections")
async def org_sections_get(request: Request):
    _, school = await run_in_threadpool(_scheduler, request)
    return await run_in_threadpool(org_classes.state, school["id"])


async def _section_save(request: Request, sec_id: str | None):
    _, school = await run_in_threadpool(_scheduler, request)
    try:
        sec = await run_in_threadpool(org_classes.save, school["id"], sec_id, (await _json_body(request)).get("section"),
                                      school["kind"] == "institute")
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "section": sec}


@app.post("/school/api/sections")
async def org_sections_add(request: Request):
    return await _section_save(request, None)


@app.put("/school/api/sections/{sec_id}")
async def org_sections_edit(sec_id: str, request: Request):
    return await _section_save(request, sec_id[:16])


@app.delete("/school/api/sections/{sec_id}")
async def org_sections_delete(sec_id: str, request: Request):
    _, school = await run_in_threadpool(_scheduler, request)
    if not await run_in_threadpool(org_classes.delete, school["id"], sec_id[:16]):
        raise HTTPException(404, "غير موجود.")
    return {"ok": True}


@app.post("/school/api/sections/{sec_id}/send")
async def org_sections_send(sec_id: str, request: Request):
    user, school = await run_in_threadpool(_scheduler, request)
    try:
        return await run_in_threadpool(org_classes.send, school["id"], sec_id[:16], user.get("full_name") or user["username"])
    except LookupError:
        raise HTTPException(404, "غير موجود.")
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))


@app.post("/school/api/sections/import")
async def org_sections_import(request: Request, file: UploadFile = File(...)):
    """Names from an Excel or CSV file (كشف نور), for the section's students."""
    await run_in_threadpool(_scheduler, request)
    try:
        data = await file.read(classes.MAX_IMPORT_BYTES + 1)
        filename = Path(file.filename or "").name
    finally:
        await file.close()
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext in ("xlsx", "xls", "csv") and not safety.signature_ok(filename, data):
        raise HTTPException(400, safety.signature_message(filename))
    try:
        names = await run_in_threadpool(classes.roster_from_file, filename, data)
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    if not names:
        raise HTTPException(400, "لم أجد أسماء في الملف؛ تأكد أن الأسماء في عمود واحد.")
    return {"names": names}


async def _school_page(request: Request, tab: str):
    user = auth.current_user(request)
    if not user:
        return login_redirect(request.url.path)
    school = await run_in_threadpool(billing.principal_school, user["id"])
    if not school and user.get("school_role") in org_timetable.EDITORS and await run_in_threadpool(billing.org_of, user["id"]):
        return RedirectResponse("/school/sections", status_code=303)  # the vice's management starts at its sections
    if school and tab == "calendar" and school["kind"] != "institute":
        return RedirectResponse("/school", status_code=303)
    return templates.TemplateResponse(request, "school.html", {
        "user": user, "is_admin": auth.is_admin(request), "page": "school", "school": school, "tab": tab,
        "roles": school["roles"] if school else billing.ROLES, "systems": school_calendar.SYSTEMS})


@app.get("/school", response_class=HTMLResponse)
async def school_page(request: Request):
    return await _school_page(request, "members")


@app.get("/school/calendar", response_class=HTMLResponse)
async def school_calendar_page(request: Request):
    """The institute's calendar, a tab of its management."""
    return await _school_page(request, "calendar")


@app.get("/school/api/calendar")
async def school_calendar_of_institute(request: Request):
    _, school = await run_in_threadpool(_principal, request)
    if school["kind"] != "institute":
        raise HTTPException(400, "المدارس تتبع التقويم الدراسي الرسمي.")
    return {"calendar": await run_in_threadpool(school_calendar.institute, school["id"]), "kinds": school_calendar.KINDS,
            "systems": school_calendar.SYSTEMS}


@app.get("/school/api/calendar/template")
async def school_calendar_template(request: Request, system: str, start: str):
    """A ready year for the institute (not saved): its manager checks it, changes what differs, then saves."""
    _, school = await run_in_threadpool(_principal, request)
    if school["kind"] != "institute":
        raise HTTPException(400, "المدارس تتبع التقويم الدراسي الرسمي.")
    try:
        return {"calendar": await run_in_threadpool(school_calendar.template, system[:20], start[:10])}
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))


@app.put("/school/api/calendar")
async def school_calendar_of_institute_save(request: Request):
    _, school = await run_in_threadpool(_principal, request)
    if school["kind"] != "institute":
        raise HTTPException(400, "المدارس تتبع التقويم الدراسي الرسمي.")
    try:
        cal = await run_in_threadpool(school_calendar.set_institute, school["id"], (await _json_body(request)).get("calendar"))
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "calendar": cal}


def _with_timetables(school: dict) -> dict:
    """Each member with when their timetable was last sent (for the members table), and whether they asked
    for their account to be deleted (the admin deletes it; the principal sees the request)."""
    sent = {uid: m.get("sent_at") or "" for uid, m in org_timetable.state(school["id"])["members"].items()}
    asked = db.deletion_requested(m["id"] for m in school["members"])
    return dict(school, members=[dict(m, tt_sent=sent.get(str(m["id"]), ""), delete_asked=m["id"] in asked) for m in school["members"]])


@app.get("/school/api")
async def school_data(request: Request):
    _, school = await run_in_threadpool(_principal, request)
    return await run_in_threadpool(_with_timetables, school)


@app.post("/school/api/invite")
async def school_invite(request: Request):
    _, school = await run_in_threadpool(_principal, request)
    token = await run_in_threadpool(billing.new_invite, school["id"])
    return {"ok": True, "link": str(request.base_url).rstrip("/") + "/school/join/" + token}


@app.post("/school/api/members/{member_id}")
async def school_member_role(member_id: int, request: Request):
    _, school = await run_in_threadpool(_principal, request)
    try:
        return await run_in_threadpool(billing.set_role, school["id"], member_id, str((await _json_body(request)).get("role") or ""))
    except billing.BillingError as exc:
        raise HTTPException(400, str(exc))
    except LookupError:
        raise HTTPException(404, "العضو غير موجود")


@app.delete("/school/api/members/{member_id}")
async def school_member_remove(member_id: int, request: Request):
    _, school = await run_in_threadpool(_principal, request)
    if not await run_in_threadpool(billing.remove_member, school["id"], member_id):
        raise HTTPException(404, "العضو غير موجود")
    return await run_in_threadpool(billing.get_school, school["id"])


@app.get("/school/join/{token}", response_class=HTMLResponse)
async def school_join_page(token: str, request: Request):
    user = auth.current_user(request)
    school = await run_in_threadpool(billing.school_by_invite, token)
    mine = (await run_in_threadpool(billing.status, user["id"]))["school"] if user else None
    return templates.TemplateResponse(request, "school_join.html", {
        "user": user, "is_admin": auth.is_admin(request), "page": "school", "school": school, "token": token, "mine": mine,
        "full": bool(school and school["used"] >= school["seats"]), "terms_kind": school["kind"] if school else None})


@app.post("/school/join/{token}")
async def school_join(token: str, request: Request):
    user = auth.require_user(request)
    auth._guard(request, "join", user["username"])
    try:
        school = await run_in_threadpool(billing.join_school, user["id"], token)
    except billing.BillingError as exc:
        auth._record(request, "join", False, user["username"])
        raise HTTPException(400, str(exc))
    await run_in_threadpool(activity.record, request, user["id"], "school_joined", school["name"])
    return {"ok": True, "school": school["name"]}


@app.get("/admin/api/billing", dependencies=[Depends(auth.require_admin)])
async def admin_billing():
    def load():
        return {"paywall": billing.paywall_on(), "pay_info": billing.pay_info(), "contact_info": billing.contact_info(), "codes": billing.list_codes(),
                "subscriptions": billing.list_subscriptions(), "schools": billing.list_schools(),
                "plans": {k: {"name": v["name"], "price": v["price"], "kind": v["kind"], "seats": v.get("seats")} for k, v in billing.PLANS.items()},
                "org_plans": {k: list(billing.plans_for(k)) for k in billing.KINDS}}
    return await run_in_threadpool(load)


@app.post("/admin/api/billing/settings", dependencies=[Depends(auth.require_admin)])
async def admin_billing_settings(request: Request):
    body = await _json_body(request)
    if "pay_info" in body:
        await run_in_threadpool(billing.set_pay_info, str(body.get("pay_info") or ""))
    if "contact_info" in body:
        await run_in_threadpool(billing.set_contact_info, str(body.get("contact_info") or ""))
    if "paywall" in body:
        await run_in_threadpool(billing.set_paywall, bool(body.get("paywall")))
    return {"ok": True, "paywall": billing.paywall_on()}


@app.post("/admin/api/billing/codes", dependencies=[Depends(auth.require_admin)])
async def admin_make_codes(request: Request):
    body = await _json_body(request)
    try:
        codes = await run_in_threadpool(billing.make_codes, str(body.get("plan") or ""), int(body.get("count") or 1), str(body.get("note") or ""))
    except (billing.BillingError, ValueError) as exc:
        raise HTTPException(400, str(exc) if isinstance(exc, billing.BillingError) else "عدد غير صحيح")
    return {"ok": True, "codes": codes}


@app.delete("/admin/api/billing/codes/{cid}", dependencies=[Depends(auth.require_admin)])
async def admin_delete_code(cid: int):
    if not await run_in_threadpool(billing.delete_code, cid):
        raise HTTPException(400, "لا يُحذف رمز مستخدم.")
    return {"ok": True}


@app.delete("/admin/api/billing/subscriptions/{sid}", dependencies=[Depends(auth.require_admin)])
async def admin_cancel_subscription(sid: int):
    if not await run_in_threadpool(billing.cancel_subscription, sid):
        raise HTTPException(404, "الاشتراك غير موجود")
    return {"ok": True}


@app.post("/admin/api/billing/schools", dependencies=[Depends(auth.require_admin)])
async def admin_create_school(request: Request):
    body = await _json_body(request)
    try:
        return await run_in_threadpool(billing.create_school, str(body.get("name") or ""), str(body.get("plan") or ""),
                                       str(body.get("principal") or "")[:64], str(body.get("kind") or "school"))
    except billing.BillingError as exc:
        raise HTTPException(400, str(exc))


@app.post("/admin/api/billing/schools/{sid}", dependencies=[Depends(auth.require_admin)])
async def admin_update_school(sid: int, request: Request):
    body = await _json_body(request)
    try:
        return await run_in_threadpool(lambda: billing.update_school(sid, plan=body.get("plan"), extend=bool(body.get("extend"))))
    except billing.BillingError as exc:
        raise HTTPException(400, str(exc))
    except LookupError:
        raise HTTPException(404, "المدرسة غير موجودة")


@app.delete("/admin/api/billing/schools/{sid}", dependencies=[Depends(auth.require_admin)])
async def admin_delete_school(sid: int):
    if not await run_in_threadpool(billing.delete_school, sid):
        raise HTTPException(404, "المدرسة غير موجودة")
    return {"ok": True}


@app.get("/sw.js", include_in_schema=False)
async def service_worker():
    """At the root so it may keep every page; never kept by the browser, so a new version is picked up at once."""
    return FileResponse(BASE / "static" / "js" / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@app.get("/manifest.webmanifest", include_in_schema=False)
async def manifest():
    return JSONResponse({"name": "منجزي", "short_name": "منجزي", "description": "أدوات المعلم والمتدرب في مكان واحد", "lang": "ar", "dir": "rtl",
                         "id": "/", "scope": "/", "start_url": "/", "display": "standalone", "orientation": "any", "background_color": "#F7F5F0", "theme_color": "#164E3B",
                         "shortcuts": [{"name": "أضف شاهدًا", "url": "/portfolio/add"}, {"name": "صفوفي", "url": "/classes"}],
                         "icons": [{"src": "/static/img/icon-192.png", "sizes": "192x192", "type": "image/png"},
                                   {"src": "/static/img/icon-512.png", "sizes": "512x512", "type": "image/png"}]},
                        media_type="application/manifest+json")


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    storage.log_error(f"http {request.method} {request.url.path}", exc)
    return JSONResponse({"detail": "حدث خطأ غير متوقع، يرجى المحاولة لاحقًا."}, status_code=500)


def _profile_logo(user: dict | None) -> bytes | None:
    """The logo saved in the signed-in user's profile, read from disk (never from the request)."""
    path = uploads.logo_path(user.get("logo_file")) if user and user.get("has_logo") else None
    try:
        data = path.read_bytes() if path else None
    except OSError:
        return None
    if data:  # a file damaged on disk means "no logo" (platform colours, no picture), never a failed export
        from PIL import Image
        try:
            with Image.open(io.BytesIO(data)) as img:
                img.verify()
        except Exception:
            storage.log_error("profile logo", "saved logo is unreadable; exported without it", {"user_id": user.get("id")})
            return None
    # the colours the user picked from it in the profile go with the logo into every export
    picked = user.get("brand_colors") if user else None
    if isinstance(picked, str):  # a user row straight from the database: the stored JSON
        picked = db.brand_colors(user)
    return branding.with_colors(data, picked)


def _brand_colors(logo: bytes | None) -> dict:
    """The colours new PDFs take from the logo (already adjusted for readable text), for the profile page.
    Worked out here once when a logo is saved; exports reuse the cached result."""
    pal = branding.logo_palette(logo)
    return {"primary": pal.primary, "secondary": pal.secondary, "from_logo": pal.from_logo, "has_logo": bool(logo),
            "chosen": bool(getattr(logo, "colors", None))}


def _with_profile(body: dict, user: dict | None) -> dict:
    """Exports fall back to the profile's identity for fields a request leaves out. The value is set here
    from the session only: whatever a client sends under "profile" is dropped."""
    body.pop("profile", None)
    if user:
        body["profile"] = {"full_name": user.get("full_name") or "", "organization": user.get("organization") or ""}
    return body


def _decode_logo(value) -> bytes | None:
    if not value:
        return None
    m = re.match(r"^data:image/(png|jpe?g|webp|gif);base64,(.+)$", value, re.S) if isinstance(value, str) else None
    if not m:
        raise HTTPException(400, "صيغة الشعار غير مدعومة (PNG أو JPG أو WEBP)")
    if len(m.group(2)) > MAX_LOGO_MB * 1024 * 1024 * 4 // 3 + 16:
        raise HTTPException(400, f"حجم الشعار يتجاوز {MAX_LOGO_MB} ميجابايت")
    try:
        data = base64.b64decode(m.group(2), validate=False)
    except ValueError:
        raise HTTPException(400, "ملف الشعار غير صالح")
    if len(data) > MAX_LOGO_MB * 1024 * 1024:
        raise HTTPException(400, f"حجم الشعار يتجاوز {MAX_LOGO_MB} ميجابايت")
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format not in ("PNG", "JPEG", "WEBP", "GIF"):
                raise ValueError(img.format)
            img.verify()
    except Exception:
        raise HTTPException(400, "ملف الشعار غير صالح")
    return data


_ARABIC = re.compile(r"[\u0600-\u06FF]")


def _safe_detail(exc: Exception, source: str) -> str:
    """Messages written for users (all in Arabic) are shown as they are; anything else came from a library
    or a bug, so it is logged for the admin and the user gets a generic sentence instead of Python text."""
    text = str(exc)
    if _ARABIC.search(text):
        return text
    storage.log_error(source, exc)
    return "تعذر إتمام الطلب؛ تحقق من البيانات المدخلة ثم أعد المحاولة."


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
    ctx = {"tools": tools, "max_mb": MAX_FILE_MB, "max_image_mb": MAX_IMAGE_MB, "page": "home",
           "aud_of": lambda t: audience.of(t, terms.current()), "pf_institute": terms.current() == "institute", "audiences": audience.AUDIENCES, "cat_of": audience.cats, "job_of": audience.job, "categories": audience.CATEGORIES,
           "user": user, "profile": _profile_json(user), "is_admin": auth.is_admin(request),
           "files_count": (await run_in_threadpool(db.count_files, user["id"]))[0] if user else 0,
           "ratings": await run_in_threadpool(feedback.summary), "my_ratings": await run_in_threadpool(feedback.mine_all, user["id"]) if user else {},
           "tour": bool(user) and (user.get("prefs") or {}).get("tour") != "done"}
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


async def _any_json_dict(request: Request) -> dict:
    """JSON object body for tool endpoints (older clients may omit the content type)."""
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
    auth.guard_register(request)
    if body.get("accept") is not True:  # the box under the form: the terms and the privacy policy, read and accepted
        raise HTTPException(400, "وافق على شروط الاستخدام وسياسة الخصوصية لإنشاء الحساب.")
    # a password the policy refuses is a typing matter: answered at once, not counted as a failed sign-up
    weak = passwords.problem(str(body.get("password") or "")[:200], str(body.get("username") or "")[:64])
    if weak:
        raise HTTPException(400, weak)
    try:
        user = await run_in_threadpool(db.create_user, str(body.get("username") or "")[:64],
                                       str(body.get("password") or "")[:200], str(body.get("full_name") or "")[:200])
    except db.AccountError as exc:
        auth._record(request, "register", False)
        raise HTTPException(400, str(exc))
    auth.record_register(request)
    if body.get("audience") in audience.CHOICES:  # asked once at sign-up; changed later from the profile
        user = dict(user, prefs=await run_in_threadpool(db.set_prefs, user["id"], {"audience": body["audience"]}))
        if body["audience"] in audience.TEACHING:
            await run_in_threadpool(billing.start_trial, user["id"])
    if body.get("ref"):  # from an invite link: remembered so the inviter's discount can follow
        await run_in_threadpool(feedback.link_invited, user["id"], str(body["ref"])[:16])
    storage.track("user_register")
    await run_in_threadpool(activity.record, request, user["id"], "register",
                            f"الموافقة على شروط الاستخدام وسياسة الخصوصية (نسخة {LEGAL_UPDATED})")
    code = await run_in_threadpool(db.new_recovery_code, user["id"])
    response = JSONResponse({"ok": True, "user": _user_json(user), "recovery_code": code})
    auth.start_user_session(response, user, request)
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
    if not user:  # the owner of an existing account sees the attempt in their activity log
        uid = await run_in_threadpool(db.user_id_by_name, username)
        await run_in_threadpool(activity.record, request, uid, "login_failed")
        raise HTTPException(401, "اسم المستخدم أو كلمة المرور غير صحيحة.")
    storage.track("user_login")
    await run_in_threadpool(activity.record, request, user["id"], "login")
    # an account made before the policy: signing in still works, the page suggests a stronger password
    response = JSONResponse({"ok": True, "user": _user_json(user), "weak_password": not passwords.check(password, username)["ok"]})
    auth.start_user_session(response, user, request)
    return response


@app.post("/auth/recover")
async def user_recover(request: Request):
    """A forgotten password: the account's recovery code sets a new one (and a new code replaces the used one)."""
    body = await _json_body(request)
    username = str(body.get("username") or "")[:64].strip()
    password, confirm = str(body.get("password") or "")[:200], str(body.get("confirm") or "")[:200]
    if not username or not body.get("code"):
        raise HTTPException(400, "اكتب اسم المستخدم ورمز الاسترداد.")
    auth._guard(request, "recover", username)
    try:
        user = await run_in_threadpool(db.recover_account, username, str(body.get("code"))[:64])
    except db.AccountError as exc:
        raise HTTPException(403, str(exc))
    if not user:
        auth._record(request, "recover", False, username)
        raise HTTPException(400, "اسم المستخدم أو رمز الاسترداد غير صحيح.")
    weak = passwords.problem(password, user["username"])
    if weak:
        raise HTTPException(400, weak)
    if password != confirm:
        raise HTTPException(400, "تأكيد كلمة المرور غير مطابق.")
    auth._record(request, "recover", True, username)
    try:
        await run_in_threadpool(db.set_password, user["id"], password)
    except db.AccountError as exc:
        raise HTTPException(400, str(exc))
    code = await run_in_threadpool(db.new_recovery_code, user["id"])
    await run_in_threadpool(activity.record, request, user["id"], "password_recovered")
    user = await run_in_threadpool(db.get_user, user["id"])
    response = JSONResponse({"ok": True, "user": _user_json(user), "recovery_code": code})
    auth.start_user_session(response, user, request)
    return response


@app.post("/auth/reset-request")
async def user_reset_request(request: Request):
    """No recovery code: a request reaches the admin, who sets a new password. The reply never says whether the
    account exists."""
    body = await _json_body(request)
    username = str(body.get("username") or "")[:64].strip()
    if not username:
        raise HTTPException(400, "اكتب اسم المستخدم.")
    auth._guard(request, "reset-request")
    auth._record(request, "reset-request", False)  # counted, so one device cannot fill the list
    uid = await run_in_threadpool(db.user_id_by_name, username)
    if uid:
        await run_in_threadpool(db.add_password_request, uid, classes.text(body.get("note"), 300))
        await run_in_threadpool(activity.record, request, uid, "password_request")
    return {"ok": True}


@app.get("/profile/recovery-code")
async def recovery_code_state(request: Request):
    user = auth.require_user(request)
    return {"has": await run_in_threadpool(db.has_recovery_code, user["id"])}


@app.post("/profile/recovery-code")
async def recovery_code_new(request: Request):
    """A new recovery code, after the current password is checked (the old code stops working)."""
    user = auth.require_user(request)
    body = await _json_body(request)
    auth._guard(request, "user", user["username"])
    row = await run_in_threadpool(db.get_user, user["id"])
    if not row or not db.verify_secret(str(body.get("password") or "")[:200], row["password_hash"]):
        auth._record(request, "user", False, user["username"])
        raise HTTPException(400, "كلمة المرور الحالية غير صحيحة.")
    auth._record(request, "user", True, user["username"])
    code = await run_in_threadpool(db.new_recovery_code, user["id"])
    await run_in_threadpool(activity.record, request, user["id"], "recovery_code")
    return {"ok": True, "recovery_code": code}


# ---------- ratings, suggestions, invitations (feedback.py) ----------
_suggest_times: dict[str, list[float]] = {}


@app.get("/api/ratings/{tool_id}")
async def rating_mine(request: Request, tool_id: str):
    user = auth.current_user(request)
    return {"mine": await run_in_threadpool(feedback.mine, user["id"], tool_id) if user else None,
            "summary": (await run_in_threadpool(feedback.summary)).get(tool_id)}


@app.post("/api/ratings/{tool_id}")
async def rating_save(request: Request, tool_id: str):
    user = auth.require_user(request)
    if tool_id not in REGISTRY and tool_id != "portfolio":
        raise HTTPException(404, "الأداة غير موجودة.")
    body = await _json_body(request)
    try:
        mine = await run_in_threadpool(feedback.rate, user["id"], tool_id, body.get("stars"), str(body.get("comment") or ""))
    except feedback.FeedbackError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "mine": mine, "summary": (await run_in_threadpool(feedback.summary)).get(tool_id)}


@app.post("/api/suggestions")
async def suggestion_send(request: Request):
    import time
    ip = request.client.host if request.client else ""
    now = time.time()
    recent = [t for t in _suggest_times.get(ip, []) if now - t < 3600]
    if len(recent) >= 10:
        raise HTTPException(429, "أرسلت اقتراحات كثيرة، حاول بعد قليل.")
    body = await _json_body(request)
    user = auth.current_user(request)
    try:
        await run_in_threadpool(feedback.suggest, user["id"] if user else None, str(body.get("text") or ""), str(body.get("page") or ""))
    except feedback.FeedbackError as exc:
        raise HTTPException(400, str(exc))
    _suggest_times[ip] = recent + [now]
    if len(_suggest_times) > 5000:
        _suggest_times.clear()
    return {"ok": True}


_bg_times: dict[str, list[float]] = {}


@app.post("/api/logo/remove-background")
async def logo_remove_background(request: Request, file: UploadFile = File(...)):
    """A logo with its plain background taken away, for the choice shown before a logo is saved.
    Nothing is stored: the page uploads the version the user picks, through the usual upload."""
    import time
    import logo_bg
    ip = request.client.host if request.client else ""
    now = time.time()
    recent = [t for t in _bg_times.get(ip, []) if now - t < 600]
    if len(recent) >= 30:
        raise HTTPException(429, "محاولات كثيرة، حاول بعد قليل.")
    _bg_times[ip] = recent + [now]
    if len(_bg_times) > 5000:
        _bg_times.clear()
    try:
        data = await file.read(uploads.MAX_LOGO_BYTES + 1)
    finally:
        await file.close()
    if len(data) > uploads.MAX_LOGO_BYTES:
        raise HTTPException(400, "حجم الشعار يتجاوز 5 ميجابايت.")
    try:
        png = await run_in_threadpool(logo_bg.remove_background, data)
    except logo_bg.BackgroundError as exc:
        raise HTTPException(422, str(exc))
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/profile/invites")
async def profile_invites(request: Request):
    user = auth.require_user(request)
    d = await run_in_threadpool(feedback.invites, user["id"])
    return dict(d, link=f"{str(request.base_url).rstrip('/')}/?ref={d['code']}")


@app.post("/profile/tour-done")
async def profile_tour_done(request: Request):
    user = auth.require_user(request)
    await run_in_threadpool(db.set_prefs, user["id"], {"tour": "done"})
    return {"ok": True}


@app.get("/admin/api/feedback", dependencies=[Depends(auth.require_admin)])
async def admin_feedback():
    def load():
        names = {t.id: t.name for t in REGISTRY.values()} | {"portfolio": "ملف الإنجاز"}
        return {"public": feedback.ratings_public(), "min_shown": feedback.MIN_SHOWN,
                "summary": [{"tool": k, "name": names.get(k, k), **v} for k, v in sorted(feedback.summary(False).items(), key=lambda x: -x[1]["n"])],
                "ratings": [dict(r, name=names.get(r["tool_id"], r["tool_id"])) for r in feedback.all_ratings()],
                "suggestions": feedback.suggestions(), "discounts": feedback.discounts_due()}
    return await run_in_threadpool(load)


@app.post("/admin/api/feedback", dependencies=[Depends(auth.require_admin)])
async def admin_feedback_act(request: Request):
    body = await _json_body(request)
    if "public" in body:
        await run_in_threadpool(feedback.set_ratings_public, bool(body["public"]))
    if "hide" in body:
        h = body["hide"] or {}
        await run_in_threadpool(feedback.hide_rating, int(h.get("user_id") or 0), str(h.get("tool_id") or ""), bool(h.get("hidden")))
    if "suggestion" in body:
        x = body["suggestion"] or {}
        await run_in_threadpool(feedback.mark_suggestion, int(x.get("id") or 0), None if x.get("delete") else bool(x.get("done")))
    if "use_discount" in body:
        if not await run_in_threadpool(feedback.use_discount, int(body["use_discount"] or 0)):
            raise HTTPException(400, "لا يوجد خصم متاح لهذا الحساب.")
    return {"ok": True}


@app.get("/profile/delete-request")
async def profile_delete_state(request: Request):
    user = auth.require_user(request)
    orgs = await run_in_threadpool(billing.orgs_of, user["id"]) if user.get("school_id") else []
    heads = [o["name"] for o in orgs if o.get("role") != "principal"]
    led = [o["name"] for o in orgs if o.get("role") == "principal"]
    st = await run_in_threadpool(billing.status, user["id"])
    subscribed = any(a.get("via") == "plan" for a in st["access"].values())
    return {"request": await run_in_threadpool(db.deletion_request, user["id"]), "orgs": heads, "leads": led,
            "subscribed": subscribed}


@app.post("/profile/delete-request")
async def profile_delete_ask(request: Request):
    """The account and its data are deleted by the admin; the user asks, with their password."""
    user = auth.require_user(request)
    body = await _json_body(request)
    auth._guard(request, "user", user["username"])
    row = await run_in_threadpool(db.get_user, user["id"])
    if str(body.get("username") or "").strip().lower() != user["username"].lower():
        raise HTTPException(400, "اكتب اسم المستخدم كما هو للتأكيد.")
    if not row or not db.verify_secret(str(body.get("password") or "")[:200], row["password_hash"]):
        auth._record(request, "user", False, user["username"])
        raise HTTPException(400, "كلمة المرور غير صحيحة.")
    auth._record(request, "user", True, user["username"])
    req = await run_in_threadpool(db.request_deletion, user["id"], str(body.get("note") or "")[:300])
    await run_in_threadpool(activity.record, request, user["id"], "deletion_requested")
    return {"ok": True, "request": req}


@app.delete("/profile/delete-request")
async def profile_delete_cancel(request: Request):
    user = auth.require_user(request)
    if await run_in_threadpool(db.cancel_deletion, user["id"]):
        await run_in_threadpool(activity.record, request, user["id"], "deletion_cancelled")
    return {"ok": True}


@app.get("/admin/api/deletion-requests", dependencies=[Depends(auth.require_admin)])
async def admin_deletion_requests():
    def load():
        out = []
        for r in db.deletion_requests():
            orgs = [o["name"] for o in billing.orgs_of(r["user_id"])]
            out.append(dict(r, orgs=orgs))
        return out
    return {"requests": await run_in_threadpool(load)}


@app.delete("/admin/api/deletion-requests/{user_id}", dependencies=[Depends(auth.require_admin)])
async def admin_deletion_dismiss(user_id: int):
    await run_in_threadpool(db.cancel_deletion, user_id)
    return {"ok": True}


@app.get("/profile/devices")
async def profile_devices(request: Request):
    """The devices this account is signed in on, this one marked."""
    user = auth.require_user(request)
    here = auth.device_id(request)
    rows = await run_in_threadpool(db.devices_of, user["id"])
    return {"max": await run_in_threadpool(db.max_devices),
            "devices": [{"label": r["label"] or "جهاز", "ip": r["ip"], "since": r["created_at"], "seen": r["last_seen"],
                         "current": r["id"] == here} for r in rows]}


@app.post("/profile/devices/sign-out-others")
async def profile_devices_out(request: Request):
    user = auth.require_user(request)
    here = auth.device_id(request)
    response = JSONResponse({"ok": True})
    if here:
        n = await run_in_threadpool(db.devices_keep_only, user["id"], here)
    else:  # a session from before devices were kept: it becomes a device of its own, the only one
        did = await run_in_threadpool(auth.start_user_session, response, await run_in_threadpool(db.get_user, user["id"]), request)
        n = await run_in_threadpool(db.devices_keep_only, user["id"], did)
    await run_in_threadpool(activity.record, request, user["id"], "devices_signed_out", f"{n} جهاز" if n else "")
    return response


@app.get("/admin/api/insights", dependencies=[Depends(auth.require_admin)])
async def admin_insights():
    import insights
    names = {t.id: t.name for t in REGISTRY.values()}
    return await run_in_threadpool(insights.report, names)


@app.get("/admin/api/devices", dependencies=[Depends(auth.require_admin)])
async def admin_devices():
    return {"max": await run_in_threadpool(db.max_devices), "limit": db.DEVICES_MAX,
            "shared": await run_in_threadpool(db.shared_accounts)}


@app.post("/admin/api/devices", dependencies=[Depends(auth.require_admin)])
async def admin_devices_set(request: Request):
    try:
        n = max(1, min(int((await _json_body(request)).get("max")), db.DEVICES_MAX))
    except (TypeError, ValueError):
        raise HTTPException(400, "اكتب عدد الأجهزة.")
    await run_in_threadpool(db.set_setting, "max_devices", str(n))
    return {"ok": True, "max": n}


@app.post("/auth/logout")
async def user_logout(request: Request):
    user = auth.current_user(request)
    if user:
        await run_in_threadpool(activity.record, request, user["id"], "logout")
    response = JSONResponse({"ok": True})
    auth.user_logout(response, request, user["id"] if user else None)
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
        return login_redirect("/profile")
    colors = await run_in_threadpool(_brand_colors, await run_in_threadpool(_profile_logo, user))
    return templates.TemplateResponse(request, "profile.html", {
        "user": user, "profile": _profile_json(user), "is_admin": auth.is_admin(request), "page": "profile",
        "brand_colors": colors, "name_changes_left": await run_in_threadpool(db.name_changes_left, user["id"])})


@app.get("/my-files")
async def my_files_page(request: Request):
    """"ملفاتي": the files section of the profile page, behind sign-in like the profile itself."""
    user = auth.current_user(request)
    if not user:
        return login_redirect("/my-files")
    colors = await run_in_threadpool(_brand_colors, await run_in_threadpool(_profile_logo, user))
    return templates.TemplateResponse(request, "profile.html", {
        "user": user, "profile": _profile_json(user), "is_admin": auth.is_admin(request), "page": "files", "files_page": True,
        "brand_colors": colors, "name_changes_left": await run_in_threadpool(db.name_changes_left, user["id"])})


@app.get("/login")
async def login_page(request: Request, next: str = "/profile"):
    """The sign-in page: the home page with the sign-in dialog open; after signing in the browser goes to `next`."""
    target = safe_next(next)
    if auth.current_user(request):
        return RedirectResponse(target, status_code=303)
    return RedirectResponse(f"/?login=1&next={quote(target, safe='')}", status_code=303)


@app.post("/profile/prefs")
async def profile_prefs(request: Request):
    """Interface preferences (accent, density, text size); visitors keep them in localStorage only."""
    user = auth.require_user(request)
    prefs = await run_in_threadpool(db.set_prefs, user["id"], await _json_body(request))
    if prefs.get("audience") in audience.TEACHING:
        await run_in_threadpool(billing.start_trial, user["id"])
    return {"ok": True, "prefs": prefs}


@app.get("/profile/tool-data/{tool_id}")
async def tool_data_get(tool_id: str, request: Request):
    """Work a signed-in user saved inside a tool (e.g. the calculator's saved calculations)."""
    user = auth.require_user(request)
    if tool_id not in REGISTRY:
        raise HTTPException(404, "الأداة غير موجودة")
    return await run_in_threadpool(db.get_tool_data, user["id"], tool_id) or {"data": None, "updated_at": None}


@app.put("/profile/tool-data/{tool_id}")
async def tool_data_put(tool_id: str, request: Request):
    user = auth.require_user(request)
    if tool_id not in REGISTRY:
        raise HTTPException(404, "الأداة غير موجودة")
    if int(request.headers.get("content-length") or 0) > db.MAX_TOOL_DATA + 4096:
        raise HTTPException(413, "حجم البيانات المحفوظة كبير جدًا؛ احذف بعض الحسابات القديمة.")
    body = await _json_body(request)
    try:
        updated = await run_in_threadpool(db.set_tool_data, user["id"], tool_id, body.get("data"))
    except db.AccountError as exc:
        raise HTTPException(413, str(exc))
    return {"ok": True, "updated_at": updated}


# ---------- drafts: unfinished work inside a tool, kept per signed-in user ----------

def _draft_tool(tool_id: str):
    if tool_id not in REGISTRY:
        raise HTTPException(404, "الأداة غير موجودة")
    return REGISTRY[tool_id]


@app.get("/profile/drafts")
async def drafts_list(request: Request):
    user = auth.require_user(request)
    rows = await run_in_threadpool(db.list_drafts, user["id"])
    return {"drafts": [{**r, "tool_name": REGISTRY[r["tool_id"]].name} for r in rows if r["tool_id"] in REGISTRY]}


@app.get("/profile/drafts/{tool_id}")
async def draft_get(tool_id: str, request: Request):
    user = auth.require_user(request)
    _draft_tool(tool_id)
    return await run_in_threadpool(db.get_draft, user["id"], tool_id) or {"tool_id": tool_id, "data": None, "updated_at": None}


@app.put("/profile/drafts/{tool_id}")
async def draft_put(tool_id: str, request: Request):
    user = auth.require_user(request)
    _draft_tool(tool_id)
    if int(request.headers.get("content-length") or 0) > db.MAX_DRAFT + 8192:
        raise HTTPException(413, "المسودة أكبر من الحد المسموح (1.5 ميجابايت)؛ احذف بعض المحتوى أو صدّر الملف مباشرة.")
    body = await _json_body(request)
    data = body.get("data")
    if not isinstance(data, dict) or not data:
        raise HTTPException(400, "لا توجد بيانات لحفظها في المسودة.")
    data = {k: v for k, v in data.items() if k not in ("profile",)}
    if isinstance(data.get("logo"), str) and data["logo"].startswith("data:"):
        data["logo"] = None  # an uploaded logo image is not kept in drafts; the profile logo is applied when used
    title = re.sub(r"\s+", " ", str(body.get("title") or "")).strip()[:120]
    try:
        updated = await run_in_threadpool(db.set_draft, user["id"], tool_id, title, data)
    except db.AccountError as exc:
        raise HTTPException(413, str(exc))
    return {"ok": True, "updated_at": updated}


@app.delete("/profile/drafts/{tool_id}")
async def draft_delete(tool_id: str, request: Request):
    user = auth.require_user(request)
    _draft_tool(tool_id)
    await run_in_threadpool(db.delete_draft, user["id"], tool_id)
    return {"ok": True}


@app.post("/profile")
async def profile_save(request: Request):
    user = auth.require_user(request)
    body = await _json_body(request)
    try:
        await run_in_threadpool(db.change_full_name, user["id"], str(body.get("full_name") or "")[:200])
        updated = await run_in_threadpool(db.update_user, user["id"], organization=str(body.get("organization") or "")[:300])
    except db.AccountError as exc:
        raise HTTPException(400, str(exc))
    changed = (updated["full_name"], updated["organization"]) != (user["full_name"], user["organization"])
    if changed:  # files made before carry the old identity: "ملفاتي" offers to make them again
        await run_in_threadpool(db.touch_brand, user["id"])
        await run_in_threadpool(activity.record, request, user["id"], "profile_updated")
    return {"ok": True, "user": _user_json(updated), "brand_changed": changed}


@app.post("/profile/password")
async def profile_password(request: Request):
    user = auth.require_user(request)
    body = await _json_body(request)
    current, new, confirm = (str(body.get(k) or "")[:200] for k in ("current", "new", "confirm"))
    if not current or not new:
        raise HTTPException(400, "يرجى إدخال كلمة المرور الحالية والجديدة.")
    try:
        await run_in_threadpool(auth.change_user_password, request, user, current, new, confirm)
    except HTTPException as exc:
        if exc.status_code == 400 and exc.detail == "كلمة المرور الحالية غير صحيحة.":
            await run_in_threadpool(activity.record, request, user["id"], "password_failed")
        raise
    await run_in_threadpool(activity.record, request, user["id"], "password_changed", "انتهت جلساتك على الأجهزة الأخرى")
    fresh = await run_in_threadpool(db.get_user, user["id"])
    response = JSONResponse({"ok": True})
    auth.start_user_session(response, fresh, request)  # this device stays signed in; other sessions end
    return response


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
    await run_in_threadpool(db.touch_brand, user["id"])
    colors = await run_in_threadpool(_brand_colors, await run_in_threadpool(_profile_logo, {"has_logo": True, "logo_file": new}))
    return {"ok": True, "logo_url": _profile_json({**user, "has_logo": True, "logo_file": new})["logo_url"], "colors": colors}


@app.delete("/profile/logo")
async def profile_logo_delete(request: Request):
    user = auth.require_user(request)
    old = await run_in_threadpool(db.set_logo, user["id"], None)
    uploads.delete_logo(old)
    if old:
        await run_in_threadpool(db.touch_brand, user["id"])
    return {"ok": True}


@app.post("/profile/colors")
async def profile_colors_set(request: Request):
    """The colours picked from the profile logo (the eyedropper on the profile page); every new file takes them."""
    user = auth.require_user(request)
    colors = branding.parse_colors(await request.json())
    if not colors:
        raise HTTPException(400, "اختر لونًا صحيحًا.")
    if not user["has_logo"]:
        raise HTTPException(400, "ارفع شعار الجهة أولًا لتختار ألوانه.")
    await run_in_threadpool(db.set_brand_colors, user["id"], colors)
    await run_in_threadpool(db.touch_brand, user["id"])
    return await run_in_threadpool(_brand_colors, await run_in_threadpool(_profile_logo, {**user, "brand_colors": colors}))


@app.delete("/profile/colors")
async def profile_colors_reset(request: Request):
    """Back to the colours read from the logo itself."""
    user = auth.require_user(request)
    if user["brand_colors"]:
        await run_in_threadpool(db.set_brand_colors, user["id"], None)
        await run_in_threadpool(db.touch_brand, user["id"])
    return await run_in_threadpool(_brand_colors, await run_in_threadpool(_profile_logo, {**user, "brand_colors": None}))


@app.get("/profile/logo")
async def profile_logo(request: Request):
    user = auth.require_user(request)  # each user can only read their own logo
    path = uploads.logo_path(user["logo_file"])
    if not path:
        raise HTTPException(404, "لا يوجد شعار")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


# ---------- My files (saved outputs of signed-in users) ----------

def _attach_header(name: str) -> str:
    ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.") or "file"
    if not re.search(r"\.[a-z]{3,4}$", ascii_name):
        ascii_name += "." + name.rsplit(".", 1)[-1]
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


def _attachment(content: bytes, name: str, media: str) -> Response:
    return Response(content, media_type=media, headers={"Content-Disposition": _attach_header(name)})


def _file_stream(path: Path, name: str, media: str, cleanup: Path | None = None) -> FileResponse:
    """A file sent from disk in chunks, with its length (so the page can show download progress); `cleanup` is
    deleted once the response has been sent, whether the download finished or not."""
    task = BackgroundTask(lambda: cleanup.unlink(missing_ok=True)) if cleanup else None
    return FileResponse(path, media_type=media, headers={"Content-Disposition": _attach_header(name),
                                                         "Cache-Control": "no-store"}, background=task)


def _file_ids(body: dict) -> list[int]:
    ids = body.get("ids")
    if not isinstance(ids, list):
        raise HTTPException(400, "طلب غير صالح")
    try:
        return [int(i) for i in ids][:500]
    except (TypeError, ValueError):
        raise HTTPException(400, "طلب غير صالح")


def _brandable(rec: dict) -> bool:
    """A document the platform made from the user's own work (its recipe is kept), so it can be made again with
    a new identity. Files that are the user's own document changed (split pages, a searchable copy, a cleaned
    table, merged files) are not: they keep what they are."""
    return bool(rec.get("has_recipe")) and (rec["tool_id"] in RECIPE_TOOLS or rec["tool_id"] == pipelines.DOC_TOOL)


def _file_json(rec: dict, user: dict | None = None) -> dict:
    out = {k: rec[k] for k in ("id", "name", "tool_id", "tool_name", "fmt", "size", "position", "created_at")}
    out["folder_id"] = rec.get("folder_id")
    out["tags"] = rec.get("tags") or []
    can = bool(rec.get("has_recipe")) and rec["tool_id"] in RECIPE_TOOLS
    out["repeat"] = RECIPE_TOOLS[rec["tool_id"]] if can else []
    out["editable"] = can and rec["tool_id"] in EDITABLE_TOOLS
    out["rerun"] = out["editable"] or bool(rec.get("has_settings"))  # reopen the tool as it was set
    # made with an older identity (name, organisation or logo changed since): re-brandable, or kept as it is
    old = bool(user) and (rec.get("brand_at") or None) != (user.get("brand_at") or None)
    out["brandable"] = _brandable(rec)
    out["old_brand"] = old
    out["rebrand"] = old and out["brandable"]
    return out


@app.get("/profile/files")
async def my_files(request: Request):
    user = auth.require_user(request)
    files = await run_in_threadpool(db.list_files, user["id"])
    folders = await run_in_threadpool(db.list_folders, user["id"])
    store = await run_in_threadpool(user_files.storage_summary, user)
    return {"files": [_file_json(f, user) for f in files], "brand_at": user.get("brand_at"),
            "folders": [_folder_json(f) for f in folders], "storage": store,
            "limits": {"files": user_files.MAX_FILES_PER_USER, "bytes": user_files.MAX_BYTES_PER_USER,
                       "folders": db.MAX_FOLDERS, "tags": db.MAX_TAGS}}


@app.get("/profile/files/{file_id}")
async def my_file_download(file_id: int, request: Request):
    user = auth.require_user(request)
    rec = await run_in_threadpool(db.get_file, user["id"], file_id, True)
    path = user_files.file_path(rec["stored_name"], user["id"]) if rec else None
    if not path:
        raise HTTPException(404, "الملف غير موجود")
    return _file_stream(path, user_files.download_name(rec), user_files.MEDIA[rec["fmt"]])


def _preview_args(request: Request) -> dict:
    q = request.query_params
    return {"start": q.get("start") or 1, "count": q.get("count"), "sheet": q.get("sheet"), "offset": q.get("offset") or 0}


@app.get("/profile/files/{file_id}/preview")
async def my_file_preview(file_id: int, request: Request):
    """A piece of the preview of a saved file, read from disk: the first pages/rows, then more on request."""
    user = auth.require_user(request)
    rec = await run_in_threadpool(db.get_file, user["id"], file_id, True)
    path = user_files.file_path(rec["stored_name"], user["id"]) if rec else None
    if not path:
        raise HTTPException(404, "الملف غير موجود")
    out = await run_in_threadpool(lambda: previews.render(path, rec["fmt"], **_preview_args(request)))
    out["filename"] = user_files.download_name(rec)
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


@app.get("/profile/files/{file_id}/recipe")
async def my_file_recipe(file_id: int, request: Request):
    """The work a saved file was made from, to reopen it in its tool and continue editing."""
    user = auth.require_user(request)
    rec = await run_in_threadpool(db.get_file, user["id"], file_id)
    if not rec:
        raise HTTPException(404, "الملف غير موجود")
    found = await run_in_threadpool(db.get_recipe, user["id"], file_id) if rec["tool_id"] in EDITABLE_TOOLS else None
    settings = await run_in_threadpool(db.get_settings, user["id"], file_id)
    if not found and not settings:
        raise HTTPException(404, "لا تتوفر بيانات أو إعدادات محفوظة لهذا الملف.")
    recipe = found[1] if found else None
    fmt = recipe.pop("_fmt", rec["fmt"]) if recipe else rec["fmt"]
    return {"file": _file_json(rec, user), "tool_id": rec["tool_id"], "fmt": fmt, "recipe": recipe, "settings": settings}


@app.post("/profile/files/{file_id}/repeat")
async def my_file_repeat(file_id: int, request: Request):
    """Make a saved file again from its recipe, with today's profile (name, organisation, logo); optionally in
    another format of the same tool. The new file is saved too and downloads like any export."""
    user = auth.require_user(request)
    found = await run_in_threadpool(db.get_recipe, user["id"], file_id)
    if not found:
        raise HTTPException(404, "لا يمكن تكرار هذا الملف؛ أعد إنشاءه من الأداة.")
    rec, recipe = found
    tool = get_enabled(rec["tool_id"])
    if not tool:
        raise HTTPException(404, "الأداة التي أنشأت هذا الملف غير متاحة حاليًا")
    original = str(recipe.pop("_fmt", "") or rec["fmt"])
    fmt = str((await _json_body(request)).get("fmt") or original)
    if fmt != original and fmt not in RECIPE_TOOLS.get(tool.id, []):
        raise HTTPException(400, "صيغة غير مدعومة لهذه الأداة")
    if not await run_in_threadpool(_profile_logo, user):
        recipe["logo"] = None
    storage.track("files_repeat", tool.id)
    return await _run_export(tool, fmt, recipe, user)


def _regenerate(user: dict, rec: dict, recipe: dict) -> bytes:
    """The saved file made again from its recipe with the owner's identity as it is now, in the same format."""
    logo = _profile_logo(user)
    if rec["tool_id"] == pipelines.DOC_TOOL:
        if recipe.get("kind") != "doc" or rec["fmt"] != "pdf":
            raise HTTPException(400, "لا يمكن إعادة توليد هذا الملف.")
        prof = {"full_name": user.get("full_name") or "", "organization": user.get("organization") or ""}
        content, _ = pipelines.render_doc(recipe, prof, logo)
        return content
    tool = get_enabled(rec["tool_id"])
    if not tool:
        raise HTTPException(404, "الأداة التي أنشأت هذا الملف غير متاحة حاليًا")
    fmt = str(recipe.pop("_fmt", "") or rec["fmt"])
    if fmt != rec["fmt"]:
        raise HTTPException(400, "لا يمكن إعادة توليد هذا الملف بصيغته.")
    body = _with_profile(dict(recipe), user)
    use = logo if body.get("logo") == "profile" else None
    res = tool.export(body, fmt, use)
    if res.parts or res.filename.rsplit(".", 1)[-1].lower() != rec["fmt"]:
        raise HTTPException(400, "لا يمكن إعادة توليد هذا الملف بصيغته.")
    return res.data()


@app.post("/profile/files/{file_id}/rebrand")
async def my_file_rebrand(file_id: int, request: Request):
    """One-click re-brand: make the file again with the current name, organisation and logo, in place (same
    name and place in the list). Only documents the platform made from the user's own work qualify."""
    user = auth.require_user(request)
    found = await run_in_threadpool(db.get_recipe, user["id"], file_id)  # scoped to the owner
    if not found:
        rec = await run_in_threadpool(db.get_file, user["id"], file_id)
        if not rec:
            raise HTTPException(404, "الملف غير موجود")
        raise HTTPException(400, "هذا الملف نسخة معدّلة من ملفك الأصلي (وليس وثيقة أنشأتها المنصة)، لذلك يبقى كما هو.")
    rec, recipe = found
    if not _brandable(rec):
        raise HTTPException(400, "هذا الملف نسخة معدّلة من ملفك الأصلي (وليس وثيقة أنشأتها المنصة)، لذلك يبقى كما هو.")
    try:
        content = await run_in_threadpool(_regenerate, user, rec, recipe)
    except (ValueError, AnalysisError, TypeError, KeyError, AttributeError, IndexError) as exc:
        raise HTTPException(400, _safe_detail(exc, f"rebrand {rec['tool_id']}"))
    except LayoutError as exc:
        storage.log_error(f"rebrand {rec['tool_id']}", exc)
        raise HTTPException(400, TOO_TALL)
    try:
        fresh = await run_in_threadpool(user_files.replace, user, rec, content)
    except user_files.FileError as exc:
        raise HTTPException(400, str(exc))
    if not fresh:
        raise HTTPException(404, "الملف غير موجود")
    storage.track("files_rebrand", rec["tool_id"])
    return {"ok": True, "file": _file_json(fresh, user)}


@app.post("/profile/files/order")
async def my_files_order(request: Request):
    user = auth.require_user(request)
    ids = _file_ids(await _json_body(request))
    await run_in_threadpool(db.reorder_files, user["id"], ids)
    return {"ok": True}


@app.post("/profile/files/zip")
async def my_files_zip(request: Request):
    user = auth.require_user(request)
    ids = _file_ids(await _json_body(request))
    files = await run_in_threadpool(db.get_files, user["id"], ids)
    batch.BATCH_DIR.mkdir(parents=True, exist_ok=True)
    tmp = batch.BATCH_DIR / f".myfiles-{user['id']}-{secrets.token_hex(6)}.zip.part"  # swept if ever left behind
    try:
        await run_in_threadpool(user_files.write_zip, files, tmp)
    except user_files.FileError as exc:
        tmp.unlink(missing_ok=True)
        raise HTTPException(400, str(exc))
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    storage.track("files_zip")
    return _file_stream(tmp, f"ملفاتي {datetime.now().strftime('%Y-%m-%d %H.%M')}.zip", "application/zip", cleanup=tmp)


@app.post("/profile/files/merge")
async def my_files_merge(request: Request):
    user = auth.require_user(request)
    ids = _file_ids(await _json_body(request))
    files = await run_in_threadpool(db.get_files, user["id"], ids)
    try:
        kind, data = await run_in_threadpool(user_files.merge, files)
    except user_files.FileError as exc:
        raise HTTPException(400, str(exc))
    storage.track("files_merge")
    name = f"ملف مدمج ({user_files.count_label(len(files))})"
    headers = {}
    try:  # the merged result is saved too, so it shows up in the list
        rec = await run_in_threadpool(user_files.save, user, "merged", "دمج الملفات", kind, f"merged.{kind}", data,
                                      {"title": user_files.count_label(len(files))})
        name = rec["name"] if rec else name
        headers["X-Saved-File"] = str(rec["id"]) if rec else "skipped"
    except user_files.FileError:
        headers["X-Saved-File"] = "full"
    response = _attachment(data, f"{name}.{kind}", user_files.MEDIA[kind])
    response.headers.update(headers)
    return response


@app.post("/profile/files/{file_id}/rename")
async def my_file_rename(file_id: int, request: Request):
    user = auth.require_user(request)
    name = user_files.clean_name(str((await _json_body(request)).get("name") or "")[:300])
    if not name:
        raise HTTPException(400, "اكتب اسمًا صالحًا للملف.")
    rec = await run_in_threadpool(db.rename_file, user["id"], file_id, name)
    if not rec:
        raise HTTPException(404, "الملف غير موجود")
    return {"ok": True, "file": _file_json(rec, user)}


@app.delete("/profile/files/{file_id}")
async def my_file_delete(file_id: int, request: Request):
    user = auth.require_user(request)
    rec = await run_in_threadpool(db.get_file, user["id"], file_id)
    stored = await run_in_threadpool(db.delete_file, user["id"], file_id)
    if not stored:
        raise HTTPException(404, "الملف غير موجود")
    user_files.remove(stored, user["id"])
    await run_in_threadpool(activity.record, request, user["id"], "file_deleted", _file_label(rec["name"], rec["fmt"]) if rec else "")
    return {"ok": True}


# ---------- expiring share links (owner-scoped management; public access checked on every request) ----------

SHARE_HOURS = {1: "ساعة واحدة", 24: "24 ساعة", 168: "7 أيام"}


def _file_label(name: str, fmt: str) -> str:
    """A file named in Arabic text: «name» (PDF), so no extension gets reordered by right-to-left layout."""
    return f"«{name}» ({str(fmt).upper()})"
SHARE_PASS_MIN, SHARE_PASS_MAX = 4, 128
_SHARE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")


def _utc(value: str | None):
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def _share_state(link: dict) -> str:
    if link.get("revoked_at"):
        return "revoked"
    exp = _utc(link.get("expires_at"))
    return "active" if exp and exp > datetime.now(timezone.utc) else "expired"


def _share_json(link: dict) -> dict:
    out = {k: link.get(k) for k in ("id", "file_id", "file_name", "file_fmt", "file_size", "created_at", "expires_at",
                                    "revoked_at", "downloads", "last_access", "protected", "hint")}
    out["state"] = _share_state(link)
    return out


@app.get("/profile/shares")
async def shares_list(request: Request):
    user = auth.require_user(request)
    fid = request.query_params.get("file")
    try:
        fid = int(fid) if fid else None
    except ValueError:
        raise HTTPException(400, "طلب غير صالح")
    links = await run_in_threadpool(db.list_shares, user["id"], fid)
    return {"links": [_share_json(x) for x in links], "hours": SHARE_HOURS, "max_active": db.MAX_ACTIVE_SHARES}


@app.post("/profile/files/{file_id}/shares")
async def share_create(file_id: int, request: Request):
    user = auth.require_user(request)
    body = await _json_body(request)
    try:
        hours = int(body.get("hours") or 0)
    except (TypeError, ValueError):
        hours = 0
    if hours not in SHARE_HOURS:
        raise HTTPException(400, "اختر مدة صلاحية الرابط: ساعة، أو 24 ساعة، أو 7 أيام.")
    password = body.get("password")
    password = password if isinstance(password, str) else ""
    if password and not SHARE_PASS_MIN <= len(password) <= SHARE_PASS_MAX:
        raise HTTPException(400, f"رمز المرور من {SHARE_PASS_MIN} إلى {SHARE_PASS_MAX} حرفًا.")
    rec = await run_in_threadpool(db.get_file, user["id"], file_id)  # IDOR: only the owner's own file
    if not rec:
        raise HTTPException(404, "الملف غير موجود")
    if await run_in_threadpool(db.count_active_shares, user["id"]) >= db.MAX_ACTIVE_SHARES:
        raise HTTPException(429, f"لديك {db.MAX_ACTIVE_SHARES} رابطًا نشطًا؛ عطّل ما لا تحتاجه منها أولًا.")
    made = await run_in_threadpool(db.create_share, user["id"], file_id, hours, password or None)
    if not made:
        raise HTTPException(404, "الملف غير موجود")
    link, token = made
    await run_in_threadpool(activity.record, request, user["id"], "share_created",
                            f"{_file_label(rec['name'], rec['fmt'])} — صالح {SHARE_HOURS[hours]}" + ("، محمي برمز مرور" if password else ""))
    storage.track("share_created")
    # the address is given once: only a fingerprint of it is stored
    return {"ok": True, "link": _share_json(link), "path": f"{SHARE_PREFIX}{token}"}


@app.delete("/profile/shares/{share_id}")
async def share_revoke(share_id: int, request: Request):
    user = auth.require_user(request)
    link = await run_in_threadpool(db.revoke_share, user["id"], share_id)
    if not link:
        raise HTTPException(404, "الرابط غير موجود أو معطّل من قبل")
    await run_in_threadpool(activity.record, request, user["id"], "share_revoked", _file_label(link["file_name"], link["file_fmt"]))
    return {"ok": True, "link": _share_json(link)}


@app.get("/profile/activity")
async def activity_list(request: Request):
    user = auth.require_user(request)
    q = request.query_params
    try:
        before = int(q.get("before") or 0) or None
        limit = min(100, max(1, int(q.get("limit") or 30)))
    except ValueError:
        raise HTTPException(400, "طلب غير صالح")
    group = q.get("group") or ""
    if group and group not in activity.GROUPS:
        raise HTTPException(400, "طلب غير صالح")
    return await run_in_threadpool(activity.listing, user["id"], before, limit, group)


def _shared(token: str) -> tuple[dict | None, str]:
    """The link and its state: ok, protected, expired, revoked or missing. A missing file, a disabled owner or a
    stored path that does not resolve inside the owner's folder all read as missing."""
    if not _SHARE_TOKEN_RE.match(token or ""):
        return None, "missing"
    link = db.find_share(token)
    if not link or not link["is_active"]:
        return None, "missing"
    state = _share_state(link)
    if state != "active":
        return link, state
    link["path"] = user_files.file_path(link["stored_name"], link["user_id"])  # pattern + owner + Path.resolve()
    if not link["path"]:
        return None, "missing"
    return link, "ok"


SHARE_STATUS = {"ok": 200, "expired": 410, "revoked": 410, "missing": 404}


def _time_left(expires_at: str) -> str:
    left = (_utc(expires_at) - datetime.now(timezone.utc)).total_seconds()
    if left < 3600:
        n = max(1, int(left // 60))
        return f"{n} دقيقة" if n > 10 or n == 1 else f"{n} دقائق"
    if left < 48 * 3600:
        n = int(left // 3600)
        return "ساعة واحدة" if n == 1 else ("ساعتين" if n == 2 else f"{n} ساعة" if n > 10 else f"{n} ساعات")
    n = int(left // 86400)
    return f"{n} أيام" if n <= 10 else f"{n} يومًا"


def _size_label(n: int) -> str:
    return f"{n / 1048576:.1f} م.ب" if n >= 1048576 else f"{max(1, round(n / 1024))} ك.ب"


def _share_pct(link: dict) -> int:
    """How much of the link's lifetime is left, 0 to 100, for the bar on its page."""
    try:
        start, end = _utc(link["created_at"]), _utc(link["expires_at"])
        total = (end - start).total_seconds()
        left = (end - datetime.now(timezone.utc)).total_seconds()
        return max(0, min(100, round(100 * left / total))) if total > 0 else 0
    except (KeyError, TypeError, ValueError):
        return 0


def _share_page(request: Request, token: str, link: dict | None, state: str, error: str = "", status: int | None = None):
    info = None
    if link and state == "ok":
        info = {"name": link["file_name"],
                "fmt": link["file_fmt"], "size": _size_label(link["file_size"]), "expires_at": link["expires_at"],
                "left": _time_left(link["expires_at"]),
                "owner": link["owner_name"], "protected": bool(link["pass_hash"]), "pct": _share_pct(link)}
    return templates.TemplateResponse(request, "share.html", {
        "state": state, "info": info, "error": error, "action": f"{SHARE_PREFIX}{token}", "page": "share",
        "user": auth.current_user(request), "is_admin": auth.is_admin(request)},
        status_code=status or SHARE_STATUS[state])


def _share_send(request: Request, link: dict):
    db.mark_share_download(link["id"])
    activity.record(request, link["user_id"], "share_downloaded", _file_label(link["file_name"], link["file_fmt"]))
    storage.track("share_download")
    return _file_stream(link["path"], user_files.download_name({"name": link["file_name"], "fmt": link["file_fmt"]}),
                        user_files.MEDIA[link["file_fmt"]])


@app.get("/s/{token}", response_class=HTMLResponse)
async def share_page(token: str, request: Request):
    link, state = await run_in_threadpool(_shared, token)
    return _share_page(request, token, link, state)


@app.get("/s/{token}/file")
async def share_file(token: str, request: Request):
    link, state = await run_in_threadpool(_shared, token)
    if state != "ok":
        return _share_page(request, token, link, state)
    if link["pass_hash"]:  # a protected link is opened only through its form
        return RedirectResponse(f"{SHARE_PREFIX}{token}", status_code=303)
    return await run_in_threadpool(_share_send, request, link)


@app.post("/s/{token}")
async def share_unlock(token: str, request: Request):
    link, state = await run_in_threadpool(_shared, token)
    if state != "ok":
        return _share_page(request, token, link, state)
    form = await request.form()
    if not _form_csrf_ok(request, form):
        return _share_page(request, token, link, state, auth.CSRF_MESSAGE, 403)
    if not link["pass_hash"]:
        return await run_in_threadpool(_share_send, request, link)
    account = f"link{link['id']}"
    if auth.locked_out(request, "share", account):
        return _share_page(request, token, link, state, "محاولات كثيرة، حاول بعد 5 دقائق.", 429)
    password = str(form.get("password") or "")[:SHARE_PASS_MAX]
    ok = bool(password) and await run_in_threadpool(db.verify_secret, password, link["pass_hash"])
    auth._record(request, "share", ok, account)
    if not ok:
        await run_in_threadpool(activity.record, request, link["user_id"], "share_password_failed", _file_label(link["file_name"], link["file_fmt"]))
        return _share_page(request, token, link, state, "رمز المرور غير صحيح." if password else "اكتب رمز المرور.", 401)
    return await run_in_threadpool(_share_send, request, link)


# ---------- folders and tags (every query is scoped to the signed-in owner; folders are never paths) ----------

def _folder_json(f: dict) -> dict:
    return {"id": f["id"], "name": f["name"], "count": f.get("count", 0), "size": f.get("size", 0)}


def _folder_name(body: dict) -> str:
    raw = body.get("name")
    name = user_files.clean_label(raw, user_files.FOLDER_LIMIT) if isinstance(raw, str) else ""
    if not name:
        raise HTTPException(400, "اكتب اسمًا صالحًا للمجلد (دون الرموز / \\ : * ? \" < > |).")
    return name


@app.get("/profile/folders")
async def folders_list(request: Request):
    user = auth.require_user(request)
    return {"folders": [_folder_json(f) for f in await run_in_threadpool(db.list_folders, user["id"])]}


@app.post("/profile/folders")
async def folders_create(request: Request):
    user = auth.require_user(request)
    name = _folder_name(await _json_body(request))
    try:
        folder = await run_in_threadpool(db.create_folder, user["id"], name)
    except db.AccountError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "folder": _folder_json(folder)}


@app.put("/profile/folders/{folder_id}")
async def folders_rename(folder_id: int, request: Request):
    user = auth.require_user(request)
    name = _folder_name(await _json_body(request))
    try:
        folder = await run_in_threadpool(db.rename_folder, user["id"], folder_id, name)
    except db.AccountError as exc:
        raise HTTPException(400, str(exc))
    if not folder:
        raise HTTPException(404, "المجلد غير موجود")
    return {"ok": True, "folder": _folder_json(folder)}


@app.delete("/profile/folders/{folder_id}")
async def folders_delete(folder_id: int, request: Request):
    user = auth.require_user(request)
    moved = await run_in_threadpool(db.delete_folder, user["id"], folder_id)
    if moved is None:
        raise HTTPException(404, "المجلد غير موجود")
    return {"ok": True, "moved": moved}


@app.post("/profile/files/organize")
async def my_files_organize(request: Request):
    """Move files to a folder and/or tag them. body: ids, folder ("keep" | null | folder id),
    tags (replace) or add_tags / remove_tags."""
    user = auth.require_user(request)
    body = await _json_body(request)
    ids = _file_ids(body)
    if not ids:
        raise HTTPException(400, "حدّد ملفًا واحدًا على الأقل.")
    folder = body.get("folder", "keep")
    if folder == "keep":
        folder = db.KEEP
    elif folder is not None:
        if isinstance(folder, bool) or not isinstance(folder, (int, str)) or not str(folder).isdigit():
            raise HTTPException(400, "طلب غير صالح")
        folder = int(folder)
    try:
        tags = user_files.clean_tags(body["tags"]) if "tags" in body else None
        add = user_files.clean_tags(body.get("add_tags") or [])
        drop = user_files.clean_tags(body.get("remove_tags") or [])
    except user_files.FileError as exc:
        raise HTTPException(400, str(exc))
    if folder is db.KEEP and tags is None and not add and not drop:
        raise HTTPException(400, "لم يُحدَّد أي تغيير.")
    try:
        n = await run_in_threadpool(lambda: db.organize_files(user["id"], ids, folder, tags, add, drop))
    except LookupError:
        raise HTTPException(404, "المجلد غير موجود")
    if not n:
        raise HTTPException(404, "الملف غير موجود")
    files = await run_in_threadpool(db.get_files, user["id"], ids)
    return {"ok": True, "updated": n, "files": [_file_json(f, user) for f in files]}


# ---------- storage use, auto-cleanup and the account archive ----------

def _cleanup_days(value) -> int:
    try:
        days = int(value)
    except (TypeError, ValueError):
        raise HTTPException(400, "مدة غير صالحة")
    if days not in db.CLEANUP_CHOICES:
        raise HTTPException(400, "مدة غير صالحة")
    return days


@app.get("/profile/storage")
async def storage_get(request: Request):
    user = auth.require_user(request)
    return await run_in_threadpool(user_files.storage_summary, user)


@app.get("/profile/storage/cleanup")
async def storage_cleanup_preview(request: Request, days: int = 30):
    """What a cleanup with this period would remove now (nothing is deleted)."""
    user = auth.require_user(request)
    return await run_in_threadpool(user_files.cleanup_preview, user["id"], _cleanup_days(days))


@app.put("/profile/storage/cleanup")
async def storage_cleanup_set(request: Request):
    """Turn auto-cleanup on (7/30/60/90 days) or off (0). With run: true, the cleanup runs now as well."""
    user = auth.require_user(request)
    body = await _json_body(request)
    days = _cleanup_days(body.get("days"))
    await run_in_threadpool(db.set_cleanup, user["id"], days)
    removed = None
    if days and body.get("run") is True:
        removed = await run_in_threadpool(user_files.cleanup_user, user["id"], days)
        storage.track("files_cleanup")
        await run_in_threadpool(activity.record, request, user["id"], "files_cleanup", activity.cleanup_text(removed))
    fresh = auth.current_user(request) or user
    return {"ok": True, "removed": removed, "storage": await run_in_threadpool(user_files.storage_summary, fresh)}


@app.post("/profile/storage/cleanup")
async def storage_cleanup_run(request: Request):
    user = auth.require_user(request)
    days = int(user.get("cleanup_days") or 0)
    if not days:
        raise HTTPException(400, "فعّل التنظيف التلقائي أولًا واختر المدة.")
    removed = await run_in_threadpool(user_files.cleanup_user, user["id"], days)
    storage.track("files_cleanup")
    await run_in_threadpool(activity.record, request, user["id"], "files_cleanup", activity.cleanup_text(removed))
    fresh = auth.current_user(request) or user
    return {"ok": True, "removed": removed, "storage": await run_in_threadpool(user_files.storage_summary, fresh)}


_exporting: set[int] = set()  # one archive at a time per account


def _send_and_delete(path: Path):
    """Stream the archive from disk; it is deleted when the download ends, finishes early or fails."""
    try:
        with open(path, "rb") as fh:
            while chunk := fh.read(1024 * 1024):
                yield chunk
    finally:
        path.unlink(missing_ok=True)


@app.post("/profile/export")
async def account_export(request: Request):
    """One ZIP with the user's files (in their folders), logo and the data they may take with them."""
    user = auth.require_user(request)
    uid = user["id"]
    if uid in _exporting:
        raise HTTPException(429, "يجري تجهيز أرشيف لحسابك الآن؛ انتظر حتى يكتمل.")
    _exporting.add(uid)
    batch.BATCH_DIR.mkdir(parents=True, exist_ok=True)
    tmp = batch.BATCH_DIR / f".account-{uid}-{secrets.token_hex(8)}.zip.part"  # swept if ever left behind
    try:
        path = uploads.logo_path(user.get("logo_file")) if user.get("has_logo") else None
        logo = await run_in_threadpool(_profile_logo, user)
        info = await run_in_threadpool(user_files.write_account_archive, user, tmp,
                                       (logo, path.suffix.lstrip(".").lower() or "png") if logo and path else None)
        size = tmp.stat().st_size
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    finally:
        _exporting.discard(uid)
    storage.track("account_export")
    await run_in_threadpool(activity.record, request, uid, "account_export", f"{info['files']} ملف")
    name = f"أرشيف حسابي - {user['username']} - {datetime.now().strftime('%Y-%m-%d')}.zip"
    return StreamingResponse(_send_and_delete(tmp), media_type="application/zip",
                             headers={"Content-Disposition": _attach_header(name), "Content-Length": str(size),
                                      "Cache-Control": "no-store", "X-Archive-Files": str(info["files"]),
                                      "X-Archive-Missing": str(info["missing"])},
                             background=BackgroundTask(lambda: tmp.unlink(missing_ok=True)))


# ---------- pipelines (saved chains of steps; every route is scoped to the signed-in owner) ----------

@app.get("/pipelines", response_class=HTMLResponse)
async def pipelines_page(request: Request):
    user = auth.current_user(request)
    if not user:
        return login_redirect("/pipelines")
    return templates.TemplateResponse(request, "pipelines.html", {
        "user": user, "profile": _profile_json(user), "is_admin": auth.is_admin(request), "page": "pipelines"})


def _pipeline_json(p: dict) -> dict:
    return {"id": p["id"], "name": p["name"], "definition": p["definition"], "updated_at": p["updated_at"],
            "last_run": p.get("last_run")}


async def _pipeline_body(request: Request) -> dict:
    try:
        return pipelines.validate(await _json_body(request))
    except pipelines.PipelineError as exc:
        raise HTTPException(400, str(exc))


@app.get("/profile/pipelines")
async def pipelines_list(request: Request):
    user = auth.require_user(request)
    items = await run_in_threadpool(db.list_pipelines, user["id"])
    return {"pipelines": [_pipeline_json(p) for p in items], "catalogue": pipelines.catalogue(),
            "has_logo": bool(user.get("has_logo")), "max": db.MAX_PIPELINES}


@app.post("/profile/pipelines")
async def pipelines_create(request: Request):
    user = auth.require_user(request)
    d = await _pipeline_body(request)
    try:
        p = await run_in_threadpool(db.save_pipeline, user["id"], d["name"], {"source": d["source"], "steps": d["steps"]})
    except db.AccountError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "pipeline": _pipeline_json(p)}


@app.put("/profile/pipelines/{pipeline_id}")
async def pipelines_update(pipeline_id: int, request: Request):
    user = auth.require_user(request)
    d = await _pipeline_body(request)
    p = await run_in_threadpool(db.save_pipeline, user["id"], d["name"], {"source": d["source"], "steps": d["steps"]}, pipeline_id)
    if not p:
        raise HTTPException(404, "المسار غير موجود")
    return {"ok": True, "pipeline": _pipeline_json(p)}


@app.delete("/profile/pipelines/{pipeline_id}")
async def pipelines_delete(pipeline_id: int, request: Request):
    user = auth.require_user(request)
    if not await run_in_threadpool(db.delete_pipeline, user["id"], pipeline_id):
        raise HTTPException(404, "المسار غير موجود")
    return {"ok": True}


@app.post("/profile/pipelines/{pipeline_id}/run")
async def pipelines_run(pipeline_id: int, request: Request):
    """Start a run on an uploaded file, or on one of the owner's saved files (form field file_id)."""
    user = auth.require_user(request)
    p = await run_in_threadpool(db.get_pipeline, user["id"], pipeline_id)
    if not p:
        raise HTTPException(404, "المسار غير موجود")
    form = await request.form()
    upload = form.get("file")
    try:
        if upload is not None and hasattr(upload, "read"):
            name = Path(upload.filename or "file").name
            data = await upload.read(MAX_FILE_MB * 1024 * 1024 + 1)
            if len(data) > MAX_FILE_MB * 1024 * 1024:
                raise HTTPException(400, f"حجم الملف يتجاوز {MAX_FILE_MB} ميجابايت")
            if not data:
                raise HTTPException(400, "الملف فارغ")
            if not safety.signature_ok(name, data):
                raise HTTPException(400, safety.signature_message(name))
        else:
            try:
                fid = int(str(form.get("file_id") or ""))
            except ValueError:
                raise HTTPException(400, "اختر ملفًا لتشغيل المسار عليه.")
            rec = await run_in_threadpool(db.get_file, user["id"], fid, True)  # the owner's files only
            path = user_files.file_path(rec["stored_name"], user["id"]) if rec else None
            if not path:
                raise HTTPException(404, "الملف غير موجود")
            name, data = user_files.download_name(rec), await run_in_threadpool(path.read_bytes)
    finally:
        if upload is not None and hasattr(upload, "close"):
            await upload.close()
    try:
        run = await run_in_threadpool(pipelines.start, user["id"], p, name, data)
    except pipelines.PipelineError as exc:
        raise HTTPException(400, str(exc))
    await run_in_threadpool(db.mark_pipeline_run, user["id"], pipeline_id)
    storage.track("pipeline_run")
    return run


class _RunContext:
    """What a pipeline step may use from the app: the owner's identity and saved logo, and "ملفاتي"."""

    def __init__(self, user: dict):
        self.user = user
        self.profile = {"full_name": user.get("full_name") or "", "organization": user.get("organization") or ""}

    def logo(self) -> bytes | None:
        return _profile_logo(self.user)

    def save(self, fmt, filename, content, payload, recipe, facts, tool=None):
        tool_id, tool_name = tool or (pipelines.DOC_TOOL, pipelines.DOC_TOOL_NAME)  # a platform tool's file keeps its name
        return user_files.save(self.user, tool_id, tool_name, fmt, filename, content, payload, recipe)


@app.get("/profile/pipelines/runs/{token}")
async def pipelines_run_status(token: str, request: Request):
    user = auth.require_user(request)
    try:
        return await run_in_threadpool(pipelines.status, token, user["id"])
    except pipelines.PipelineError as exc:
        raise HTTPException(404, str(exc))


@app.post("/profile/pipelines/runs/{token}/next")
async def pipelines_run_next(token: str, request: Request):
    """Do the next piece of a run; the page calls this until the run is done."""
    user = auth.require_user(request)
    try:
        return await run_in_threadpool(pipelines.advance, token, user["id"], _RunContext(user))
    except pipelines.PipelineError as exc:
        raise HTTPException(404, str(exc))


@app.delete("/profile/pipelines/runs/{token}")
async def pipelines_run_cancel(token: str, request: Request):
    user = auth.require_user(request)
    try:
        await run_in_threadpool(pipelines.cancel, token, user["id"])
    except pipelines.PipelineError as exc:
        raise HTTPException(404, str(exc))
    return {"ok": True}


@app.get("/tools")
async def list_tools():
    return [t.public() for t in enabled_tools()]


@app.get("/tools/{tool_id}/sample")
async def tool_sample(tool_id: str):
    """A ready-made sample file for trying the tool at once: invented content, generated in memory (never stored)."""
    tool = get_enabled(tool_id)
    if not tool or not samples.available(tool_id):
        raise HTTPException(404, "لا يوجد ملف تجريبي لهذه الأداة")
    name, media, data = await run_in_threadpool(samples.get, tool_id)
    storage.track("sample", tool_id)
    return Response(data, media_type=media, headers={"Content-Disposition": _disposition("attachment", name),
                                                     "Cache-Control": "private, max-age=3600",
                                                     "X-Content-Type-Options": "nosniff"})


async def _spool_upload(f: UploadFile, name: str, limit_mb: int, folder: Path, accept: list) -> Path:
    """Copy an upload to `folder` in 1 MB chunks, checking its size and its first bytes on the way."""
    path = folder / f".upload-{secrets.token_hex(8)}.part"  # a hidden ".part": swept if ever left behind
    size, head = 0, b""
    try:
        with path.open("wb") as out:
            while chunk := await f.read(1024 * 1024):
                if not head:
                    head = chunk[:4096]
                    if accept and not safety.signature_ok(name, head):
                        raise HTTPException(400, safety.signature_message(name))
                size += len(chunk)
                if size > limit_mb * 1024 * 1024:
                    raise HTTPException(400, f"حجم الملف «{name}» يتجاوز {limit_mb} ميجابايت")
                out.write(chunk)
        if not size:
            raise HTTPException(400, f"الملف «{name}» فارغ")
        return path
    except BaseException:
        path.unlink(missing_ok=True)
        raise


@app.post("/tools/{tool_id}/process")
async def process(tool_id: str, request: Request, files: list[UploadFile] = File(...)):
    tool = get_enabled(tool_id)
    if not tool:
        raise HTTPException(404, "الأداة غير متاحة حاليًا")
    limit_files = tool.max_files  # each tool sets its own count (10 by default)
    if not files or len(files) > limit_files:
        await _close(files)
        raise HTTPException(400, "يمكن رفع ملف واحد فقط" if limit_files == 1 else f"يمكن رفع من 1 إلى {limit_files} ملفات")
    form = await request.form()
    options = {k: str(v)[:100] for k, v in form.items() if isinstance(v, str)}
    options.pop("ai_uid", None)
    if tool.id in SMART_TOOLS and options.pop("ai", "") == "1":  # the smart preparation: a signed-in subscriber
        user = auth.current_user(request)
        if user:
            options["ai_uid"] = user["id"]
    payload = []
    spooled = []
    try:
        for f in files:
            name = Path(f.filename or "file").name
            if tool.accept and not name.lower().endswith(tuple(tool.accept)):
                raise HTTPException(400, f"صيغة الملف «{name}» غير مدعومة")
            limit = MAX_IMAGE_MB if name.lower().endswith(IMAGE_EXT) else (tool.max_mb or MAX_FILE_MB)
            spool = tool.spool_dir()
            if spool is not None:  # a large file goes to disk chunk by chunk, never whole into memory
                path = await _spool_upload(f, name, limit, spool, tool.accept)
                spooled.append(path)
                payload.append((name, path))
                continue
            data = await f.read(limit * 1024 * 1024 + 1)
            if len(data) > limit * 1024 * 1024:
                raise HTTPException(400, f"حجم الملف «{name}» يتجاوز {limit} ميجابايت")
            if not data:
                raise HTTPException(400, f"الملف «{name}» فارغ")
            if tool.accept and not safety.signature_ok(name, data):
                raise HTTPException(400, safety.signature_message(name))
            payload.append((name, data))
        result = await run_in_threadpool(tool.process, payload, options)
    except AnalysisError as exc:
        raise HTTPException(422, _safe_detail(exc, f"process {tool.id}"))
    finally:
        await _close(files)
        for path in spooled:  # taken over by the tool when it succeeded; otherwise removed here
            path.unlink(missing_ok=True)
    storage.track("process", tool.id)
    storage.track("files", tool.id, len(payload))
    return result


SMART_TOOLS = ("lesson_builder", "class_activities")  # the tools with the smart preparation (lesson_ai.py)


@app.get("/tools/{tool_id}/smart")
async def lesson_smart_status(tool_id: str, request: Request):
    if tool_id not in SMART_TOOLS:
        raise HTTPException(404, "غير متاح")
    return await run_in_threadpool(lesson_ai.status, auth.current_user(request))


@app.post("/tools/class_activities/smart/again")
async def activities_smart_again(request: Request):
    user = auth.current_user(request)
    if not user:
        raise HTTPException(401, "سجّل دخولك أولًا.")
    body = await _json_body(request)
    kind = str(body.get("kind") or "")
    if kind not in class_activities.SMART_ITEM:
        raise HTTPException(400, "نوع العنصر غير معروف.")
    avoid = body.get("avoid") if isinstance(body.get("avoid"), list) else []
    try:
        raw = await run_in_threadpool(lesson_ai.another, user["id"], str(body.get("ref") or "")[:64], kind,
                                      [str(a)[:300] for a in avoid])
    except lesson_ai.AgainError as exc:
        raise HTTPException(400, str(exc))
    team = body.get("team") if isinstance(body.get("team"), int) else 0
    return {"item": class_activities.smart_item(kind, raw, team)}


@app.post("/tools/lesson_builder/smart/again")
async def lesson_smart_again(request: Request):
    user = auth.current_user(request)
    if not user:
        raise HTTPException(401, "سجّل دخولك أولًا.")
    body = await _json_body(request)
    avoid = body.get("avoid") if isinstance(body.get("avoid"), list) else []
    try:
        item = await run_in_threadpool(lesson_ai.another, user["id"], str(body.get("ref") or "")[:64],
                                       str(body.get("kind") or ""), [str(a)[:300] for a in avoid])
    except lesson_ai.AgainError as exc:
        raise HTTPException(400, str(exc))
    return {"item": lesson_builder.normalize({body.get("kind"): [item]})[body.get("kind")][0:1]}


# ---------- بنك الأسئلة: the teacher's grades, their subjects, and each subject's terms, units, lessons, questions ----------

def _subject_json(sub: dict, full: bool = False) -> dict:
    out = {"id": sub["id"], "name": sub["name"], "updated_at": sub["updated_at"], "counts": question_bank.counts(sub["data"]),
           "catalog": sub.get("catalog", ""), "catalog_label": bank_catalog.label(sub.get("catalog", ""))}
    if "grade_id" in sub:
        out["grade_id"] = sub["grade_id"]
    if full:
        out["terms"] = sub["data"]["terms"]
    return out


def _bank_error(exc: ValueError, what: str) -> HTTPException:
    if str(exc) == "full":
        return HTTPException(400, "وصلت إلى الحد؛ احذف ما لا تحتاجه ثم أعد المحاولة.")
    return HTTPException(400, f"يوجد {what} بهذا الاسم؛ اختر اسمًا آخر.")


@app.get("/question-bank")
async def question_bank_old():
    return RedirectResponse("/classes", status_code=301)


@app.get("/classes", response_class=HTMLResponse)
async def classes_page(request: Request):
    user = auth.current_user(request)
    if not user:
        return login_redirect("/classes")
    if not await run_in_threadpool(billing.can_use, user["id"], "teacher"):
        return templates.TemplateResponse(request, "locked.html", {
            "user": user, "is_admin": auth.is_admin(request), "page": "classes", "what": "صفوفي والألعاب ولوحة الشرف وبنك الأسئلة"})
    qb = question_bank
    return templates.TemplateResponse(request, "question_bank.html", {
        "user": user, "profile": _profile_json(user), "is_admin": auth.is_admin(request), "page": "classes",
        "qb": {"terms": qb.TERMS, "kinds": qb.KINDS, "levels": qb.LEVELS, "statuses": classes.STATUSES,
               "institute": terms.current() == "institute",  # sections under a diploma and a level
               "certificate": classes.DEFAULT_TEXT, "calendars": classes.CALENDARS,
               "catalog": bank_catalog.for_page(), "in_school": bool(user.get("school_id")),
               "me": (user.get("full_name") or user.get("username") or "").strip(),
               "head": user.get("school_role") in ("principal", "vice"),
               "limits": {"grades": qb.MAX_GRADES, "subjects": qb.MAX_SUBJECTS, "units": qb.MAX_UNITS,
                          "lessons": qb.MAX_LESSONS, "questions": qb.MAX_QUESTIONS, "text": qb.MAX_TEXT,
                          "choice": qb.MAX_CHOICE, "choices": qb.MAX_CHOICES, "lines": qb.MAX_LINES, "name": qb.MAX_NAME,
                          "students": classes.MAX_STUDENTS, "columns": classes.MAX_COLUMNS, "books": classes.MAX_BOOKS,
                          "mark": classes.MAX_MARK, "cert_text": classes.MAX_CERT_TEXT}}})


@app.get("/profile/question-bank")
async def bank_tree(request: Request):
    """The teacher's grades in order, each with its subjects and their question counts (not the questions)."""
    user = auth.require_user(request)
    grades = await run_in_threadpool(db.bank_tree, user["id"])
    sizes = await run_in_threadpool(db.class_sizes, user["id"])
    today = (datetime.now(timezone.utc) + timedelta(hours=3)).date()  # the school day in Saudi Arabia
    glance = await run_in_threadpool(db.class_glance, user["id"], today.isoformat(), (today - timedelta(days=60)).isoformat())
    return {"grades": [{"id": g["id"], "name": g["name"], "students": sizes.get(g["id"], 0), "archived": g["archived"],
                        "glance": glance.get(g["id"]),
                        "diploma": g["diploma"], "level": g["level"],
                        "subjects": [_subject_json(s) for s in g["subjects"]]} for g in grades],
            "terms": question_bank.TERMS}


@app.post("/profile/question-bank/grades")
async def bank_grade_add(request: Request):
    user = auth.require_user(request)
    try:
        body = await _json_body(request)
        name = question_bank.name(body.get("name"), "اسم الصف")
        diploma, level = _place(body)
        g = await run_in_threadpool(db.add_grade, user["id"], name, question_bank.MAX_GRADES, diploma, level)
    except AnalysisError as exc:
        raise HTTPException(400, _safe_detail(exc, "bank grade"))
    except ValueError as exc:
        raise _bank_error(exc, "صف")
    return {"ok": True, "grade": {"id": g["id"], "name": g["name"], "subjects": [], "diploma": g["diploma"], "level": g["level"]}}


@app.put("/profile/question-bank/grades/{grade_id}")
async def bank_grade_rename(grade_id: int, request: Request):
    user = auth.require_user(request)
    try:
        name = question_bank.name((await _json_body(request)).get("name"), "اسم الصف")
        ok = await run_in_threadpool(db.rename_grade, user["id"], grade_id, name)
    except AnalysisError as exc:
        raise HTTPException(400, _safe_detail(exc, "bank grade"))
    except ValueError as exc:
        raise _bank_error(exc, "صف")
    if not ok:
        raise HTTPException(404, "الصف غير موجود.")
    return {"ok": True}


def _place(body: dict) -> tuple[str, str]:
    """The diploma and the level of a section, as the trainer wrote them (both optional)."""
    clip = lambda v: " ".join(str(v or "").split())[:60]
    diploma = clip(body.get("diploma"))
    return diploma, clip(body.get("level")) if diploma else ""


@app.put("/profile/question-bank/grades/{grade_id}/place")
async def bank_grade_place(grade_id: int, request: Request):
    """An institute's order: the diploma and the level this section sits under."""
    user = auth.require_user(request)
    diploma, level = _place(await _json_body(request))
    if not await run_in_threadpool(db.place_grade, user["id"], grade_id, diploma, level):
        raise HTTPException(404, "الصف غير موجود.")
    return {"ok": True, "diploma": diploma, "level": level}


@app.delete("/profile/question-bank/grades/{grade_id}")
async def bank_grade_delete(grade_id: int, request: Request):
    user = auth.require_user(request)
    if not await run_in_threadpool(db.delete_grade, user["id"], grade_id):
        raise HTTPException(404, "الصف غير موجود.")
    return {"ok": True}


@app.post("/profile/question-bank/grades/{grade_id}/subjects")
async def bank_subject_add(grade_id: int, request: Request):
    user = auth.require_user(request)
    try:
        body = await _json_body(request)
        catalog = str(body.get("catalog") or "")
        catalog = catalog if bank_catalog.valid(catalog) else ""
        name = question_bank.name(body.get("name"), "اسم المادة")
        sub = await run_in_threadpool(db.add_subject, user["id"], grade_id, name, question_bank.empty(),
                                      question_bank.MAX_SUBJECTS, question_bank.MAX_ALL_SUBJECTS, catalog)
    except AnalysisError as exc:
        raise HTTPException(400, _safe_detail(exc, "bank subject"))
    except ValueError as exc:
        raise _bank_error(exc, "مادة في هذا الصف")
    if not sub:
        raise HTTPException(404, "الصف غير موجود.")
    return {"ok": True, "subject": _subject_json(sub, True)}


@app.get("/profile/question-bank/subjects/{subject_id}")
async def bank_subject_get(subject_id: int, request: Request):
    user = auth.require_user(request)
    sub = await run_in_threadpool(db.get_subject, user["id"], subject_id)
    if not sub:
        raise HTTPException(404, "المادة غير موجودة.")
    return {"subject": _subject_json(sub, True)}


@app.put("/profile/question-bank/subjects/{subject_id}")
async def bank_subject_save(subject_id: int, request: Request):
    """The subject's name and/or its terms (sent whole)."""
    user = auth.require_user(request)
    body = await _json_body(request)
    try:
        name = question_bank.name(body.get("name"), "اسم المادة") if "name" in body else None
        data = question_bank.clean(body) if "terms" in body else None
        sub = await run_in_threadpool(db.save_subject, user["id"], subject_id, name, data)
    except AnalysisError as exc:
        raise HTTPException(400, _safe_detail(exc, "bank save"))
    except ValueError as exc:
        raise _bank_error(exc, "مادة في هذا الصف")
    if not sub:
        raise HTTPException(404, "المادة غير موجودة.")
    return {"ok": True, "subject": _subject_json(sub)}


@app.delete("/profile/question-bank/subjects/{subject_id}")
async def bank_subject_delete(subject_id: int, request: Request):
    user = auth.require_user(request)
    if not await run_in_threadpool(db.delete_subject, user["id"], subject_id):
        raise HTTPException(404, "المادة غير موجودة.")
    return {"ok": True}


# ---------- the shared banks: «بنك منجزي» and «بنك المدرسة» beside the teacher's own (shared_bank.py) ----------

async def _own_subject(request: Request, subject_id: int) -> tuple[dict, dict]:
    user = auth.require_user(request)
    sub = await run_in_threadpool(db.get_subject, user["id"], subject_id)
    if not sub:
        raise HTTPException(404, "المادة غير موجودة.")
    return user, sub


@app.put("/profile/question-bank/subjects/{subject_id}/catalog")
async def bank_subject_catalog(subject_id: int, request: Request):
    user, sub = await _own_subject(request, subject_id)
    catalog = str((await _json_body(request)).get("catalog") or "")
    if catalog and not bank_catalog.valid(catalog):
        raise HTTPException(400, "اختر الصف والمادة من القائمة.")
    await run_in_threadpool(db.set_subject_catalog, user["id"], subject_id, catalog)
    return {"ok": True, "catalog": catalog, "catalog_label": bank_catalog.label(catalog)}


@app.get("/profile/question-bank/subjects/{subject_id}/shared")
async def bank_shared(subject_id: int, request: Request):
    """The shared banks of the subject: the tree of each (units, lessons, counts), not the questions."""
    user, sub = await _own_subject(request, subject_id)
    if not sub["catalog"]:
        return {"catalog": ""}
    def read():
        out = {"catalog": sub["catalog"], "label": bank_catalog.label(sub["catalog"]),
               "public": shared_bank.summary(shared_bank.public(sub["catalog"]))}
        if user.get("school_id"):
            out["school"] = shared_bank.summary(shared_bank.school(user["school_id"], sub["catalog"]))
        return out
    return await run_in_threadpool(read)


@app.get("/profile/question-bank/subjects/{subject_id}/shared/{src}/{term}/{unit_id}/{lesson_id}")
async def bank_shared_lesson(subject_id: int, src: str, term: str, unit_id: str, lesson_id: str, request: Request):
    user, sub = await _own_subject(request, subject_id)
    try:
        data = await run_in_threadpool(shared_bank.source, user, src, sub["catalog"])
        return shared_bank.lesson(data, term, unit_id, lesson_id)
    except AnalysisError as exc:
        raise HTTPException(400, str(exc))


@app.post("/profile/question-bank/subjects/{subject_id}/take")
async def bank_take(subject_id: int, request: Request):
    """Copy a lesson's questions (all, or the ones picked) from a shared bank into the teacher's subject."""
    user, sub = await _own_subject(request, subject_id)
    body = await _json_body(request)
    ids = body.get("ids") if isinstance(body.get("ids"), list) else None
    try:
        data, n = await run_in_threadpool(shared_bank.take, user, sub, str(body.get("src") or ""), str(body.get("term") or ""),
                                          str(body.get("unit") or ""), str(body.get("lesson") or ""),
                                          [str(i) for i in ids] if ids is not None else None)
        saved = await run_in_threadpool(db.save_subject, user["id"], subject_id, None, data)
    except AnalysisError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "added": n, "subject": _subject_json(saved, True)}


@app.post("/profile/question-bank/subjects/{subject_id}/share")
async def bank_share(subject_id: int, request: Request):
    """Put one of the teacher's lessons into their school's bank of this subject."""
    user, sub = await _own_subject(request, subject_id)
    body = await _json_body(request)
    try:
        n = await run_in_threadpool(shared_bank.share, user, sub, str(body.get("term") or ""),
                                    str(body.get("unit") or ""), str(body.get("lesson") or ""))
    except AnalysisError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "added": n}


@app.delete("/profile/question-bank/subjects/{subject_id}/shared/school/{term}/{question_id}")
async def bank_school_drop(subject_id: int, term: str, question_id: str, request: Request):
    user, sub = await _own_subject(request, subject_id)
    try:
        ok = await run_in_threadpool(shared_bank.drop_school_question, user, sub["catalog"], term, question_id)
    except AnalysisError as exc:
        raise HTTPException(403, str(exc))
    if not ok:
        raise HTTPException(404, "السؤال غير موجود.")
    return {"ok": True}


# ---------- صفوفي: each grade's students, attendance, grade books and certificates ----------

async def _class(request: Request, grade_id: int) -> tuple[dict, dict]:
    user = auth.require_user(request)
    grade = await run_in_threadpool(db.own_grade, user["id"], grade_id)
    if not grade:
        raise HTTPException(404, "الصف غير موجود.")
    if grade["archived"] and request.method != "GET" and not _ARCHIVE_READS.search(request.url.path):
        raise HTTPException(409, "هذا الصف في الأرشيف للعرض وتنزيل التقارير فقط؛ أرجعه من الأرشيف لتعدّل فيه.")
    return user, grade


# what an archived grade still allows besides reading: its reports and files (POST because they carry options)
_ARCHIVE_READS = re.compile(r"/(?:export/\w+|file|report|certificates)$")  # files made from an archived grade, nothing saved


async def _roster(user: dict, grade_id: int) -> list[dict]:
    return await run_in_threadpool(db.class_doc, user["id"], grade_id, "students") or []


def _class_file(data: bytes, fmt: str, name: str) -> Response:
    media = "application/pdf" if fmt == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(data, media_type=media, headers={"Content-Disposition": _disposition("attachment", f"{name}.{fmt}"),
                                                     "Cache-Control": "no-store"})


async def _identity(user: dict, body: dict, title: str = "") -> branding.Identity:
    _with_profile(body, user)
    logo = await run_in_threadpool(_profile_logo, user)
    ident = branding.Identity.from_payload(body, title, logo)
    ident.palette = await run_in_threadpool(branding.logo_palette, logo)
    return ident


# ---------- تقرير ولي الأمر: a private link and a PDF per student (student_report.py) ----------

def _report_url(request: Request, token: str) -> str:
    return f"{str(request.base_url).rstrip('/')}/r/{token}"


def _report_links(request: Request, rows: dict) -> dict:
    return {sid: {"url": _report_url(request, r["token"]), "views": r["views"], "last_view": r["last_view"], "note": r["note"]}
            for sid, r in rows.items()}


@app.get("/profile/classes/{grade_id}/reports")
async def class_reports(grade_id: int, request: Request):
    user, _grade = await _class(request, grade_id)
    return {"links": _report_links(request, await run_in_threadpool(student_report.links, user["id"], grade_id))}


@app.post("/profile/classes/{grade_id}/reports")
async def class_reports_all(grade_id: int, request: Request):
    user, _grade = await _class(request, grade_id)
    return {"links": _report_links(request, await run_in_threadpool(student_report.make_all, user["id"], grade_id))}


@app.put("/profile/classes/{grade_id}/reports/{sid}")
async def class_report_link(grade_id: int, sid: str, request: Request):
    user, _grade = await _class(request, grade_id)
    body = await _json_body(request)
    try:
        row = await run_in_threadpool(student_report.make, user["id"], grade_id, sid[:24], body.get("note") if "note" in body else None)
    except student_report.ReportError as exc:
        raise HTTPException(404, str(exc))
    return {"link": _report_links(request, {sid: row})[sid]}


@app.delete("/profile/classes/{grade_id}/reports/{sid}")
async def class_report_stop(grade_id: int, sid: str, request: Request):
    user, _grade = await _class(request, grade_id)
    await run_in_threadpool(student_report.stop, user["id"], grade_id, None if sid == "all" else sid[:24])
    return {"ok": True}


async def _report_ident(user: dict) -> branding.Identity:
    return await _identity(user, {}, "تقرير الطالب")


@app.get("/profile/classes/{grade_id}/reports/{sid}/pdf")
async def class_report_pdf(grade_id: int, sid: str, request: Request):
    user, _grade = await _class(request, grade_id)
    r = await run_in_threadpool(student_report.build, user["id"], grade_id, sid[:24])
    if not r:
        raise HTTPException(404, "الطالب غير موجود في هذا الصف.")
    data = await run_in_threadpool(student_report.pdf, await _report_ident(user), r)
    return _class_file(data, "pdf", f"تقرير-{r['student']}")


@app.get("/profile/classes/{grade_id}/reports.zip")
async def class_reports_zip(grade_id: int, request: Request):
    user, grade = await _class(request, grade_id)
    ident = await _report_ident(user)
    fresh = lambda: branding.Identity(ident.title, ident.organization, ident.author, ident.logo, [], ident.palette)
    try:
        data, _n = await run_in_threadpool(student_report.zip_all, fresh, user["id"], grade_id)
    except student_report.ReportError as exc:
        raise HTTPException(400, str(exc))
    return Response(data, media_type="application/zip", headers={"Content-Disposition": _disposition("attachment", f"تقارير-{grade['name']}.zip"),
                                                                 "Cache-Control": "no-store"})


@app.get("/r/{token}", response_class=HTMLResponse)
async def student_report_public(token: str, request: Request):
    row = await run_in_threadpool(student_report.find, token)
    r = await run_in_threadpool(student_report.build, row["user_id"], row["grade_id"], row["student_id"]) if row else None
    if r:
        await run_in_threadpool(student_report.mark_view, row["grade_id"], row["student_id"])
    response = templates.TemplateResponse(request, "student_report.html", {
        "user": auth.current_user(request), "is_admin": auth.is_admin(request), "page": "share", "r": r, "token": token,
        "statuses": classes.STATUSES}, status_code=200 if r else 404)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/r/{token}/pdf")
async def student_report_public_pdf(token: str, request: Request):
    row = await run_in_threadpool(student_report.find, token)
    r = await run_in_threadpool(student_report.build, row["user_id"], row["grade_id"], row["student_id"]) if row else None
    if not r:
        raise HTTPException(404, "التقرير غير متاح")
    owner = await run_in_threadpool(db.get_user, row["user_id"])
    data = await run_in_threadpool(student_report.pdf, await _report_ident(owner), r)
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": _disposition("inline", f"تقرير-{r['student']}.pdf"), "Cache-Control": "no-store"})


@app.get("/profile/classes/{grade_id}/students")
async def class_students(grade_id: int, request: Request):
    user, grade = await _class(request, grade_id)
    return {"grade": grade, "students": await _roster(user, grade_id)}


@app.put("/profile/classes/{grade_id}/students")
async def class_students_save(grade_id: int, request: Request):
    user, _ = await _class(request, grade_id)
    try:
        roster = classes.students((await _json_body(request)).get("students"))
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    await run_in_threadpool(db.save_class_doc, user["id"], grade_id, "students", roster)
    return {"ok": True, "students": roster}


@app.post("/profile/classes/{grade_id}/students/import")
async def class_students_import(grade_id: int, request: Request, file: UploadFile = File(...)):
    await _class(request, grade_id)
    try:
        data = await file.read(classes.MAX_IMPORT_BYTES + 1)
        filename = Path(file.filename or "").name
    finally:
        await file.close()
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext in ("xlsx", "xls", "csv") and not safety.signature_ok(filename, data):
        raise HTTPException(400, safety.signature_message(filename))
    try:
        names = await run_in_threadpool(classes.roster_from_file, filename, data)
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    if not names:
        raise HTTPException(400, "لم أجد أسماء في الملف؛ تأكد أن الأسماء في عمود واحد.")
    return {"names": names}


@app.get("/profile/classes/{grade_id}/attendance")
async def class_attendance(grade_id: int, request: Request, start: str, end: str):
    user, _ = await _class(request, grade_id)
    try:
        a, b = classes.period(start, end)
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    return {"days": await run_in_threadpool(db.attendance, user["id"], grade_id, a.isoformat(), b.isoformat()),
            "holidays": await run_in_threadpool(school_calendar.holidays, user["id"])}


@app.put("/profile/classes/{grade_id}/attendance/{day}")
async def class_attendance_save(grade_id: int, day: str, request: Request):
    user, _ = await _class(request, grade_id)
    try:
        d = classes.day(day)
        marks = classes.day_marks((await _json_body(request)).get("marks"), await _roster(user, grade_id))
        await run_in_threadpool(db.save_attendance, user["id"], grade_id, d, marks, classes.MAX_DAYS)
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    except ValueError:
        raise HTTPException(400, f"وصلت إلى الحد ({classes.MAX_DAYS} يوم حضور في الصف).")
    return {"ok": True, "marks": marks}


@app.post("/profile/classes/{grade_id}/attendance/export/{fmt}")
async def class_attendance_export(grade_id: int, fmt: str, request: Request):
    user, grade = await _class(request, grade_id)
    body = await _json_body(request)
    if fmt not in ("pdf", "xlsx"):
        raise HTTPException(400, "صيغة غير مدعومة.")
    blank = bool(body.get("blank"))
    try:
        a, b = classes.period(body.get("start"), body.get("end"))
        days = {} if blank else await run_in_threadpool(db.attendance, user["id"], grade_id, a.isoformat(), b.isoformat())
        ident = await _identity(user, {}, "")
        off = await run_in_threadpool(school_calendar.off_days, user["id"])
        data = await run_in_threadpool(classes.attendance_file, ident, grade["label"], await _roster(user, grade_id), days,
                                       a.isoformat(), b.isoformat(), fmt, str(body.get("calendar") or "hijri"), blank, off)
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    storage.track("export")
    return _class_file(data, fmt, ("كشف-الحضور-" if blank else "تقرير-الحضور-") + grade["name"])


@app.get("/profile/classes/{grade_id}/marks")
async def class_marks(grade_id: int, request: Request):
    user, _ = await _class(request, grade_id)
    roster = await _roster(user, grade_id)
    return classes.books(await run_in_threadpool(db.class_doc, user["id"], grade_id, "marks") or {}, roster)


@app.put("/profile/classes/{grade_id}/marks")
async def class_marks_save(grade_id: int, request: Request):
    user, _ = await _class(request, grade_id)
    try:
        data = classes.books(await _json_body(request), await _roster(user, grade_id))
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    await run_in_threadpool(db.save_class_doc, user["id"], grade_id, "marks", data)
    return {"ok": True, **data}


@app.post("/profile/classes/{grade_id}/marks/export/{fmt}")
async def class_marks_export(grade_id: int, fmt: str, request: Request):
    user, grade = await _class(request, grade_id)
    body = await _json_body(request)
    if fmt not in ("pdf", "xlsx"):
        raise HTTPException(400, "صيغة غير مدعومة.")
    roster = await _roster(user, grade_id)
    saved = classes.books(await run_in_threadpool(db.class_doc, user["id"], grade_id, "marks") or {}, roster)
    book = next((b for b in saved["books"] if b["id"] == body.get("book")), None)
    if not book:
        raise HTTPException(404, "السجل غير موجود.")
    try:
        ident = await _identity(user, {}, "")
        data = await run_in_threadpool(classes.marks_file, ident, grade["label"], book["name"], roster, book, fmt)
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    storage.track("export")
    return _class_file(data, fmt, f"سجل-الدرجات-{grade['name']}-{book['name']}")


@app.post("/profile/classes/{grade_id}/bingo")
async def class_bingo(grade_id: int, request: Request):
    user, grade = await _class(request, grade_id)
    try:
        game = classes.bingo_cards(await _json_body(request))
        ident = await _identity(user, {}, "")
        data = await run_in_threadpool(classes.bingo_file, ident, grade["label"], game)
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    storage.track("export")
    return _class_file(data, "pdf", f"بنغو-{grade['name']}")


@app.get("/profile/classes/{grade_id}/points")
async def class_points(grade_id: int, request: Request):
    user, _ = await _class(request, grade_id)
    return classes.points(await run_in_threadpool(db.class_doc, user["id"], grade_id, "points"), await _roster(user, grade_id))


@app.put("/profile/classes/{grade_id}/points")
async def class_points_save(grade_id: int, request: Request):
    user, _ = await _class(request, grade_id)
    try:
        data = classes.points(await _json_body(request), await _roster(user, grade_id))
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    await run_in_threadpool(db.save_class_doc, user["id"], grade_id, "points", data)
    return {"ok": True, **data}


@app.get("/profile/classes/{grade_id}/honor")
async def class_honor(grade_id: int, request: Request):
    """لوحة الشرف: the students ranked by their points this term (in class and in the games)."""
    user, _ = await _class(request, grade_id)
    roster = await _roster(user, grade_id)
    pts = classes.points(await run_in_threadpool(db.class_doc, user["id"], grade_id, "points"), roster)
    doc = classes.honor(await run_in_threadpool(db.class_doc, user["id"], grade_id, "honor"), roster)
    notes = await run_in_threadpool(behaviour.net, user["id"], grade_id, doc["since"] or pts["since"] or None)
    return {"term": doc["term"], "since": doc["since"] or pts["since"], "rows": classes.honor_rows(roster, pts, doc, notes), "past": doc["past"]}


@app.post("/profile/classes/{grade_id}/honor/award")
async def class_honor_award(grade_id: int, request: Request):
    user, _ = await _class(request, grade_id)
    roster = await _roster(user, grade_id)
    try:
        doc = classes.honor(await run_in_threadpool(db.class_doc, user["id"], grade_id, "honor"), roster)
        doc = classes.honor_award(doc, (await _json_body(request)).get("awards"), roster)
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    if not doc["since"]:
        doc["since"] = date.today().isoformat()
    await run_in_threadpool(db.save_class_doc, user["id"], grade_id, "honor", doc)
    return {"ok": True}


@app.post("/profile/classes/{grade_id}/honor/term")
async def class_honor_term(grade_id: int, request: Request):
    """A new term: the board so far is kept with the past ones, and every student starts from zero."""
    user, _ = await _class(request, grade_id)
    roster = await _roster(user, grade_id)
    body = await _json_body(request)
    pts_raw = await run_in_threadpool(db.class_doc, user["id"], grade_id, "points")
    pts = classes.points(pts_raw, roster)
    doc = classes.honor(await run_in_threadpool(db.class_doc, user["id"], grade_id, "honor"), roster)
    rows = classes.honor_rows(roster, pts, doc, await run_in_threadpool(behaviour.net, user["id"], grade_id, doc["since"] or pts["since"] or None))
    today = date.today().isoformat()
    if any(r["total"] for r in rows):
        doc["past"] = (doc["past"] + [{"term": doc["term"], "since": doc["since"] or pts["since"], "until": today,
                                       "rows": [{"name": r["name"], "total": r["total"]} for r in rows]}])[-classes.MAX_HONOR_PAST:]
    doc.update(term=classes.text(body.get("term"), 40), since=today, games={})
    pts.update(scores={}, since=today)
    await run_in_threadpool(db.save_class_doc, user["id"], grade_id, "points", pts)
    await run_in_threadpool(db.save_class_doc, user["id"], grade_id, "honor", doc)
    return {"ok": True}


@app.post("/profile/classes/{grade_id}/honor/file")
async def class_honor_file(grade_id: int, request: Request):
    user, grade = await _class(request, grade_id)
    roster = await _roster(user, grade_id)
    pts = classes.points(await run_in_threadpool(db.class_doc, user["id"], grade_id, "points"), roster)
    doc = classes.honor(await run_in_threadpool(db.class_doc, user["id"], grade_id, "honor"), roster)
    try:
        ident = await _identity(user, {}, "")
        notes = await run_in_threadpool(behaviour.net, user["id"], grade_id, doc["since"] or pts["since"] or None)
        data = await run_in_threadpool(classes.honor_file, ident, grade["label"], doc["term"], classes.honor_rows(roster, pts, doc, notes))
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    storage.track("export")
    return _class_file(data, "pdf", f"لوحة-الشرف-{grade['name']}")


# ---------- ترحيل الصفوف: a new school year. The grades go to the archive of the year that ended (to read and print
# reports from); the ones the teacher keeps start again under a new name with their students, their note buttons and
# their remedial plans as templates, and the timetable follows them. ----------

@app.post("/profile/classes/rollover")
async def classes_rollover(request: Request):
    user = auth.require_user(request)
    body = await _json_body(request)
    label = classes.text(body.get("label"), 40)
    if not label:
        raise HTTPException(400, "اكتب اسم العام الدراسي المنتهي، مثل 1448هـ.")
    items = body.get("grades") if isinstance(body.get("grades"), list) else []
    tree = {g["id"]: g for g in await run_in_threadpool(db.bank_tree, user["id"]) if not g["archived"]}
    picked = []
    for it in items:
        try:
            gid = int(it.get("id"))
        except (AttributeError, TypeError, ValueError):
            continue
        if gid in tree and gid not in [p[0] for p in picked]:
            name = classes.text(it.get("name"), question_bank.MAX_NAME) or tree[gid]["name"]
            picked.append((gid, bool(it.get("carry")), name))
    if not picked:
        raise HTTPException(400, "اختر صفًا واحدًا على الأقل.")
    names = [n for _, carry, n in picked if carry]
    if len(set(names)) != len(names):
        raise HTTPException(400, "اسمان متشابهان للصفوف الجديدة؛ غيّر أحدهما.")
    uid, moved = user["id"], {}
    for gid, carry, name in picked:
        old = await run_in_threadpool(db.own_grade, uid, gid) or {}
        await run_in_threadpool(db.archive_grade, uid, gid, label)
        if not carry:
            continue
        try:  # the new year's section keeps its diploma and level
            g = await run_in_threadpool(db.add_grade, uid, name, question_bank.MAX_GRADES, old.get("diploma") or "", old.get("level") or "")
        except ValueError as exc:
            raise _bank_error(exc, "صف")
        moved[gid] = g["id"]
        roster = await _roster(user, gid)
        if roster:
            await run_in_threadpool(db.save_class_doc, uid, g["id"], "students", roster)
        presets = await run_in_threadpool(db.class_doc, uid, gid, "note_presets")
        if presets:
            await run_in_threadpool(db.save_class_doc, uid, g["id"], "note_presets", presets)
        plans = remedial.plans(await run_in_threadpool(db.class_doc, uid, gid, "remedial"), roster)
        if plans:
            templates_ = [dict(p, students=[], start="", end="", created="") for p in plans]
            await run_in_threadpool(db.save_class_doc, uid, g["id"], "remedial", templates_)
    saved = await run_in_threadpool(db.get_tool_data, uid, timetable.TOOL_ID)
    if saved and isinstance(saved["data"], dict) and isinstance(saved["data"].get("cells"), dict):
        cells = {k: dict(c, grade=moved[c["grade"]]) for k, c in saved["data"]["cells"].items()
                 if isinstance(c, dict) and c.get("grade") in moved}
        await run_in_threadpool(db.set_tool_data, uid, timetable.TOOL_ID, dict(saved["data"], cells=cells))
    return {"ok": True, "archived": len(picked), "carried": len(moved)}


@app.post("/profile/classes/{grade_id}/restore")
async def classes_restore(grade_id: int, request: Request):
    user = auth.require_user(request)
    try:
        name = await run_in_threadpool(db.restore_grade, user["id"], grade_id, question_bank.MAX_GRADES)
    except ValueError as exc:
        if str(exc) == "full":
            raise HTTPException(400, "وصلت إلى حد الصفوف؛ احذف صفًا أو أرشفه أولًا.")
        raise HTTPException(404, "الصف غير موجود في الأرشيف.")
    return {"ok": True, "name": name}


# ---------- التقويم الدراسي (school_calendar.py): the official year for everyone, the teacher's own days on top ----------

@app.get("/api/school-calendar")
async def school_calendar_get(request: Request):
    user = auth.current_user(request)
    return await run_in_threadpool(school_calendar.summary, user["id"] if user else None)


@app.post("/profile/school-calendar/own")
async def school_calendar_own_add(request: Request):
    user = auth.require_user(request)
    try:
        e = await run_in_threadpool(school_calendar.add_own, user["id"], await _json_body(request))
    except (classes.ClassError, db.AccountError) as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "event": e}


@app.delete("/profile/school-calendar/own/{eid}")
async def school_calendar_own_delete(eid: str, request: Request):
    user = auth.require_user(request)
    if not await run_in_threadpool(school_calendar.delete_own, user["id"], eid):
        raise HTTPException(404, "اليوم غير موجود.")
    return {"ok": True}


@app.get("/admin/api/school-calendar")
async def admin_school_calendar(request: Request):
    auth.require_admin(request)
    return {"calendar": await run_in_threadpool(school_calendar.official), "kinds": school_calendar.KINDS}


@app.put("/admin/api/school-calendar")
async def admin_school_calendar_save(request: Request):
    auth.require_admin(request)
    try:
        cal = await run_in_threadpool(school_calendar.set_official, (await _json_body(request)).get("calendar"))
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "calendar": cal}


@app.post("/admin/api/school-calendar/reset")
async def admin_school_calendar_reset(request: Request):
    auth.require_admin(request)
    return {"ok": True, "calendar": await run_in_threadpool(school_calendar.reset_official)}


# ---------- جدول حصصي (timetable.py): one week for the teacher, read by the bar on every page ----------

async def _timetable(user) -> tuple[dict, list[dict]]:
    grades = [{"id": g["id"], "name": g["name"], "subjects": [x["name"] for x in g["subjects"]]}
              for g in await run_in_threadpool(db.bank_tree, user["id"]) if not g["archived"]]
    saved = await run_in_threadpool(db.get_tool_data, user["id"], timetable.TOOL_ID)
    return timetable.clean(saved["data"] if saved else None, {g["id"] for g in grades}), grades


@app.get("/profile/timetable")
async def timetable_get(request: Request):
    user = auth.require_user(request)
    if not await run_in_threadpool(billing.can_use, user["id"], "teacher"):
        return {"timetable": None}
    tt, grades = await _timetable(user)
    return {"timetable": tt, "grades": grades, "days": timetable.DAYS, "notify": timetable.NOTIFY, "max_periods": timetable.MAX_PERIODS,
            "holidays": await run_in_threadpool(school_calendar.holidays, user["id"])}


@app.put("/profile/timetable")
async def timetable_save(request: Request):
    user = auth.require_user(request)
    if not await run_in_threadpool(billing.can_use, user["id"], "teacher"):
        raise HTTPException(402, "جدول الحصص ضمن باقة المعلم.")
    _, grades = await _timetable(user)
    tt = timetable.clean((await _json_body(request)).get("timetable"), {g["id"] for g in grades})
    try:
        await run_in_threadpool(db.set_tool_data, user["id"], timetable.TOOL_ID, tt)
    except db.AccountError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "timetable": tt}


# ---------- سجل الملاحظات السلوكية (behaviour.py) ----------

@app.get("/profile/classes/{grade_id}/notes")
async def class_notes(grade_id: int, request: Request, student: str = "", start: str = "", end: str = ""):
    user, _ = await _class(request, grade_id)
    try:
        a = classes.day(start) if start else None
        b = classes.day(end) if end else None
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    return {"notes": await run_in_threadpool(behaviour.notes, user["id"], grade_id, student or None, a, b),
            "counts": await run_in_threadpool(behaviour.counts, user["id"], grade_id),
            "presets": behaviour.presets(await run_in_threadpool(db.class_doc, user["id"], grade_id, "note_presets"))}


@app.post("/profile/classes/{grade_id}/notes")
async def class_notes_add(grade_id: int, request: Request):
    user, _ = await _class(request, grade_id)
    body = await _json_body(request)
    try:
        ids = await run_in_threadpool(behaviour.add, user["id"], grade_id, await _roster(user, grade_id), body.get("students"),
                                      str(body.get("kind") or ""), str(body.get("label") or ""), body.get("text") or "", body.get("day"))
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "added": len(ids)}


@app.delete("/profile/classes/{grade_id}/notes/{nid}")
async def class_notes_delete(grade_id: int, nid: int, request: Request):
    user, _ = await _class(request, grade_id)
    if not await run_in_threadpool(behaviour.delete, user["id"], grade_id, nid):
        raise HTTPException(404, "الملاحظة غير موجودة.")
    return {"ok": True}


@app.put("/profile/classes/{grade_id}/notes/presets")
async def class_notes_presets(grade_id: int, request: Request):
    user, _ = await _class(request, grade_id)
    items = behaviour.presets((await _json_body(request)).get("presets") or [])
    await run_in_threadpool(db.save_class_doc, user["id"], grade_id, "note_presets", items)
    return {"ok": True, "presets": items}


@app.post("/profile/classes/{grade_id}/notes/report")
async def class_notes_report(grade_id: int, request: Request):
    user, grade = await _class(request, grade_id)
    body = await _json_body(request)
    roster = await _roster(user, grade_id)
    st = next((s for s in roster if s["id"] == body.get("student")), None)
    if not st:
        raise HTTPException(400, "اختر الطالب.")
    try:
        a, b = classes.period(body.get("start"), body.get("end"))
        items = await run_in_threadpool(behaviour.notes, user["id"], grade_id, st["id"], a.isoformat(), b.isoformat(), behaviour.MAX_NOTES)
        ident = await _identity(user, {}, "")
        data = await run_in_threadpool(behaviour.report, ident, grade["label"], st, items, a.isoformat(), b.isoformat(), str(body.get("calendar") or "hijri"))
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    storage.track("export")
    return _class_file(data, "pdf", f"ملاحظات-{st['name']}")


# ---------- التقرير الشهري (monthly.py): one grade's month as a PDF for the principal ----------

@app.get("/profile/classes/{grade_id}/monthly")
async def class_monthly_months(grade_id: int, request: Request):
    await _class(request, grade_id)
    return {"months": monthly.months()}


@app.post("/profile/classes/{grade_id}/monthly/file")
async def class_monthly_file(grade_id: int, request: Request):
    user, grade = await _class(request, grade_id)
    body = await _json_body(request)
    roster = await _roster(user, grade_id)
    uid = user["id"]
    try:
        a, b = classes.period(body.get("start"), body.get("end"))
        days = await run_in_threadpool(db.attendance, uid, grade_id, a.isoformat(), b.isoformat())
        off = await run_in_threadpool(school_calendar.off_days, uid)
        pts = classes.points(await run_in_threadpool(db.class_doc, uid, grade_id, "points"), roster)
        hon = classes.honor(await run_in_threadpool(db.class_doc, uid, grade_id, "honor"), roster)
        notes = await run_in_threadpool(behaviour.net, uid, grade_id, hon["since"] or pts["since"] or None)
        data = await run_in_threadpool(monthly.gather, uid, grade_id, roster, days, a.isoformat(), b.isoformat(), off,
                                       await run_in_threadpool(db.class_doc, uid, grade_id, "remedial"),
                                       classes.honor_rows(roster, pts, hon, notes))
        ident = await _identity(user, {}, "")
        pdf = await run_in_threadpool(monthly.file, ident, grade["label"], user.get("full_name") or "",
                                      classes.text(body.get("label"), 40), data, str(body.get("calendar") or "hijri"))
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    storage.track("export")
    return _class_file(pdf, "pdf", f"التقرير-الشهري-{grade['name']}")


# ---------- الخطة العلاجية (remedial.py) ----------

async def _remedial(user, grade_id):
    roster = await _roster(user, grade_id)
    return roster, remedial.plans(await run_in_threadpool(db.class_doc, user["id"], grade_id, "remedial"), roster)


@app.get("/profile/classes/{grade_id}/remedial")
async def class_remedial(grade_id: int, request: Request):
    user, _ = await _class(request, grade_id)
    _, doc = await _remedial(user, grade_id)
    return {"plans": doc, "methods": remedial.METHODS, "modes": remedial.MODES}


@app.put("/profile/classes/{grade_id}/remedial")
async def class_remedial_save(grade_id: int, request: Request):
    """One plan, new (no id or an unknown one) or changed."""
    user, _ = await _class(request, grade_id)
    roster, doc = await _remedial(user, grade_id)
    try:
        doc, plan = remedial.save(doc, (await _json_body(request)).get("plan"), roster)
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    await run_in_threadpool(db.save_class_doc, user["id"], grade_id, "remedial", doc)
    return {"ok": True, "plan": plan}


@app.delete("/profile/classes/{grade_id}/remedial/{pid}")
async def class_remedial_delete(grade_id: int, pid: str, request: Request):
    user, _ = await _class(request, grade_id)
    _, doc = await _remedial(user, grade_id)
    left = [p for p in doc if p["id"] != pid]
    if len(left) == len(doc):
        raise HTTPException(404, "الخطة غير موجودة.")
    await run_in_threadpool(db.save_class_doc, user["id"], grade_id, "remedial", left)
    return {"ok": True}


@app.post("/profile/classes/{grade_id}/remedial/{pid}/file")
async def class_remedial_file(grade_id: int, pid: str, request: Request):
    user, grade = await _class(request, grade_id)
    roster, doc = await _remedial(user, grade_id)
    plan = next((p for p in doc if p["id"] == pid), None)
    if not plan:
        raise HTTPException(404, "الخطة غير موجودة.")
    body = await _json_body(request)
    try:
        ident = await _identity(user, {}, "")
        data = await run_in_threadpool(remedial.file, ident, grade["label"], plan, roster, str(body.get("mode") or "group"), str(body.get("calendar") or "hijri"))
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    storage.track("export")
    return _class_file(data, "pdf", f"خطة-علاجية-{plan['subject'] or grade['name']}")


# ---------- تحليل الاختبار الورقي (paper_exams.py) ----------

async def _paper(user, grade_id):
    roster = await _roster(user, grade_id)
    return roster, paper_exams.exams(await run_in_threadpool(db.class_doc, user["id"], grade_id, "paper_exams"), roster)


async def _paper_one(request: Request, grade_id: int, eid: str):
    user, grade = await _class(request, grade_id)
    roster, doc = await _paper(user, grade_id)
    exam = next((e for e in doc if e["id"] == eid), None)
    if not exam:
        raise HTTPException(404, "الاختبار غير موجود.")
    return user, grade, roster, exam


@app.get("/profile/classes/{grade_id}/paper-exams")
async def class_paper_exams(grade_id: int, request: Request):
    user, _ = await _class(request, grade_id)
    roster, doc = await _paper(user, grade_id)
    return {"exams": doc, "summaries": {e["id"]: {k: v for k, v in paper_exams.analyze(e, roster).items()
                                                  if k in ("sat", "max", "avg", "pass_pct")} for e in doc},
            "limits": {"exams": paper_exams.MAX_EXAMS, "questions": paper_exams.MAX_QUESTIONS, "mark": paper_exams.MAX_MARK}}


@app.put("/profile/classes/{grade_id}/paper-exams")
async def class_paper_exam_save(grade_id: int, request: Request):
    """One exam, new (no id or an unknown one) or changed, with the marks typed so far."""
    user, _ = await _class(request, grade_id)
    roster, doc = await _paper(user, grade_id)
    try:
        doc, exam = paper_exams.save(doc, (await _json_body(request)).get("exam"), roster)
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    await run_in_threadpool(db.save_class_doc, user["id"], grade_id, "paper_exams", doc)
    return {"ok": True, "exam": exam}


@app.delete("/profile/classes/{grade_id}/paper-exams/{eid}")
async def class_paper_exam_delete(grade_id: int, eid: str, request: Request):
    user, _ = await _class(request, grade_id)
    _, doc = await _paper(user, grade_id)
    left = [e for e in doc if e["id"] != eid]
    if len(left) == len(doc):
        raise HTTPException(404, "الاختبار غير موجود.")
    await run_in_threadpool(db.save_class_doc, user["id"], grade_id, "paper_exams", left)
    return {"ok": True}


@app.get("/profile/classes/{grade_id}/paper-exams/{eid}/analysis")
async def class_paper_exam_analysis(grade_id: int, eid: str, request: Request):
    _, _, roster, exam = await _paper_one(request, grade_id, eid)
    return paper_exams.analyze(exam, roster)


@app.post("/profile/classes/{grade_id}/paper-exams/{eid}/report")
async def class_paper_exam_report(grade_id: int, eid: str, request: Request):
    user, grade, roster, exam = await _paper_one(request, grade_id, eid)
    body = await _json_body(request)
    fmt = "xlsx" if body.get("fmt") == "xlsx" else "pdf"
    a = paper_exams.analyze(exam, roster)
    ident = await _identity(user, {}, "")
    try:
        if fmt == "xlsx":
            data = await run_in_threadpool(paper_exams.class_xlsx, ident, grade["label"], a)
        else:
            data = await run_in_threadpool(paper_exams.class_pdf, ident, grade["label"], user.get("full_name") or "", a)
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    storage.track("export")
    return _class_file(data, fmt, f"تحليل-{exam['title']}")


@app.post("/profile/classes/{grade_id}/paper-exams/{eid}/to-marks")
async def class_paper_exam_to_marks(grade_id: int, eid: str, request: Request):
    """The totals of the students with every mark typed become a new column of a grade book (only when the teacher asks)."""
    user, _, roster, exam = await _paper_one(request, grade_id, eid)
    body = await _json_body(request)
    a = paper_exams.analyze(exam, roster)
    if not a["students"]:
        raise HTTPException(400, "ما فيه طالب مكتملة درجاته.")
    saved = classes.books(await run_in_threadpool(db.class_doc, user["id"], grade_id, "marks") or {}, roster)
    book = next((b for b in saved["books"] if b["id"] == body.get("book")), None)
    if not book:
        if saved["books"]:
            raise HTTPException(400, "اختر سجل الدرجات.")
        book = {"id": "b" + secrets.token_hex(4), "name": "الدرجات", "columns": [], "values": {}}
        saved["books"].append(book)
    col = {"id": "c" + secrets.token_hex(4), "name": classes.text(body.get("name"), 40) or exam["title"][:40], "max": a["max"]}
    book["columns"].append(col)
    for s in a["students"]:
        book["values"].setdefault(s["id"], {})[col["id"]] = s["total"]
    try:
        data = classes.books(saved, roster)
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    await run_in_threadpool(db.save_class_doc, user["id"], grade_id, "marks", data)
    return {"ok": True, "added": len(a["students"]), "book": book["name"], "column": col["name"]}


# ---------- اختبار قصير بالجوال (quizzes.py): the teacher's side, then the student's page at /q/<token> ----------

def _quiz_link(request: Request, token: str) -> str:
    return str(request.base_url).rstrip("/") + "/q/" + token


@app.get("/profile/classes/{grade_id}/quizzes")
async def class_quizzes(grade_id: int, request: Request):
    user, _ = await _class(request, grade_id)
    items = await run_in_threadpool(quizzes.list_for, user["id"], grade_id)
    return {"quizzes": [dict(q, link=_quiz_link(request, q["token"])) for q in items], "show": quizzes.SHOW, "max": quizzes.MAX_QUESTIONS,
            "modes": quizzes.MODES, "keep": quizzes.KEEP,
            "limits": {"minutes": quizzes.MAX_MINUTES, "attempts": quizzes.MAX_ATTEMPTS, "days": quizzes.MAX_DAYS, "mark": quizzes.MAX_MARK}}


@app.post("/profile/classes/{grade_id}/quizzes")
async def class_quiz_new(grade_id: int, request: Request):
    user, _ = await _class(request, grade_id)
    body = await _json_body(request)
    try:
        q = await run_in_threadpool(quizzes.create, user["id"], grade_id, str(body.get("title") or ""), body.get("questions"),
                                    str(body.get("show") or ""), str(body.get("mode") or "class"), body.get("settings"))
    except quizzes.QuizError as exc:
        raise HTTPException(400, str(exc))
    return dict(q, link=_quiz_link(request, q["token"]))


async def _quiz_view(request: Request, user: dict, grade_id: int, q: dict | None) -> dict:
    if not q:
        raise HTTPException(404, "الاختبار غير موجود.")
    roster = await _roster(user, grade_id)
    return dict(q, link=_quiz_link(request, q["token"]), matches=quizzes.matches(q, roster))


@app.get("/profile/classes/{grade_id}/quizzes/{qid}")
async def class_quiz(grade_id: int, qid: int, request: Request):
    user, _ = await _class(request, grade_id)
    return await _quiz_view(request, user, grade_id, await run_in_threadpool(quizzes.get, user["id"], grade_id, qid))


@app.get("/profile/classes/{grade_id}/quizzes/{qid}/qr.svg")
async def class_quiz_qr(grade_id: int, qid: int, request: Request):
    user, _ = await _class(request, grade_id)
    q = await run_in_threadpool(quizzes.get, user["id"], grade_id, qid)
    if not q:
        raise HTTPException(404, "الاختبار غير موجود.")
    return Response(quizzes.qr_svg(_quiz_link(request, q["token"])), media_type="image/svg+xml", headers={"Cache-Control": "private, max-age=3600"})


@app.post("/profile/classes/{grade_id}/quizzes/{qid}")
async def class_quiz_update(grade_id: int, qid: int, request: Request):
    user, _ = await _class(request, grade_id)
    body = await _json_body(request)
    try:
        q = await run_in_threadpool(lambda: quizzes.update(user["id"], grade_id, qid, is_open=body.get("is_open"), show=body.get("show"),
                                                           title=body.get("title"), settings=body.get("settings")))
    except LookupError:
        q = None
    except quizzes.QuizError as exc:
        raise HTTPException(400, str(exc))
    return await _quiz_view(request, user, grade_id, q)


@app.delete("/profile/classes/{grade_id}/quizzes/{qid}")
async def class_quiz_delete(grade_id: int, qid: int, request: Request):
    user, _ = await _class(request, grade_id)
    if not await run_in_threadpool(quizzes.delete, user["id"], grade_id, qid):
        raise HTTPException(404, "الاختبار غير موجود.")
    return {"ok": True}


@app.post("/profile/classes/{grade_id}/quizzes/{qid}/answers/{sub_id}")
async def class_quiz_answer(grade_id: int, qid: int, sub_id: int, request: Request):
    """The teacher marks the essays of one submission, or says which student of the roster it is."""
    user, _ = await _class(request, grade_id)
    body = await _json_body(request)
    try:
        if "essay" in body:
            q = await run_in_threadpool(quizzes.mark_essays, user["id"], grade_id, qid, sub_id, body.get("essay") if isinstance(body.get("essay"), dict) else {})
        else:
            q = await run_in_threadpool(quizzes.link_student, user["id"], grade_id, qid, sub_id, body.get("student_id"))
    except LookupError:
        q = None
    return await _quiz_view(request, user, grade_id, q)


@app.delete("/profile/classes/{grade_id}/quizzes/{qid}/answers/{sub_id}")
async def class_quiz_answer_drop(grade_id: int, qid: int, sub_id: int, request: Request):
    user, _ = await _class(request, grade_id)
    try:
        q = await run_in_threadpool(quizzes.drop_submission, user["id"], grade_id, qid, sub_id)
    except LookupError:
        q = None
    return await _quiz_view(request, user, grade_id, q)


@app.post("/profile/classes/{grade_id}/quizzes/{qid}/to-marks")
async def class_quiz_to_marks(grade_id: int, qid: int, request: Request):
    """The marks of the matched students become a new column of a grade book."""
    user, _ = await _class(request, grade_id)
    body = await _json_body(request)
    q = await run_in_threadpool(quizzes.get, user["id"], grade_id, qid)
    if not q:
        raise HTTPException(404, "الاختبار غير موجود.")
    roster = await _roster(user, grade_id)
    found = quizzes.matches(q, roster)
    saved = classes.books(await run_in_threadpool(db.class_doc, user["id"], grade_id, "marks") or {}, roster)
    book = next((b for b in saved["books"] if b["id"] == body.get("book")), None)
    if not book:
        if saved["books"]:
            raise HTTPException(400, "اختر سجل الدرجات.")
        book = {"id": "b" + secrets.token_hex(4), "name": "الدرجات", "columns": [], "values": {}}
        saved["books"].append(book)
    col = {"id": "c" + secrets.token_hex(4), "name": classes.text(body.get("name"), 40) or q["title"][:40], "max": q["max"]}
    picked = set(body["subs"]) if isinstance(body.get("subs"), list) else None  # the teacher's choice of students
    if picked is not None and not picked:
        raise HTTPException(400, "حدد طالبًا واحدًا على الأقل.")
    book["columns"].append(col)
    n = 0
    for sub in q["submissions"]:
        sid = found.get(sub["id"])
        if sid and sub["status"] == "done" and (picked is None or sub["id"] in picked):
            book["values"].setdefault(sid, {})[col["id"]] = sub["score"]["total"]
            n += 1
    try:
        data = classes.books(saved, roster)
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    await run_in_threadpool(db.save_class_doc, user["id"], grade_id, "marks", data)
    return {"ok": True, "added": n, "book": book["name"], "column": col["name"]}


# ---------- تحليل الاختبارات القصيرة (quiz_stats.py): the class, each student, the impact, and their reports ----------

async def _quiz_for_stats(user: dict, grade_id: int, qid) -> tuple:
    try:
        q = await run_in_threadpool(quizzes.get, user["id"], grade_id, int(qid))
    except (TypeError, ValueError):
        q = None
    if not q:
        raise HTTPException(404, "الاختبار غير موجود.")
    roster = await _roster(user, grade_id)
    found = quizzes.matches(q, roster)
    name = {s["id"]: s["name"] for s in roster}
    return q, {sub: name[sid] for sub, sid in found.items() if sid in name}, roster, found


@app.get("/profile/classes/{grade_id}/quizzes/{qid}/analysis")
async def class_quiz_analysis(grade_id: int, qid: int, request: Request):
    user, _ = await _class(request, grade_id)
    q, names, _, _ = await _quiz_for_stats(user, grade_id, qid)
    return quiz_stats.analyze(q, names)


@app.get("/profile/classes/{grade_id}/quizzes/{qid}/analysis/{sub_id}")
async def class_quiz_student(grade_id: int, qid: int, sub_id: int, request: Request):
    user, _ = await _class(request, grade_id)
    q, names, _, _ = await _quiz_for_stats(user, grade_id, qid)
    sub = next((s for s in q["submissions"] if s["id"] == sub_id and s["status"] == "done"), None)
    if not sub:
        raise HTTPException(404, "لم يسلّم هذا الطالب.")
    return quiz_stats.student(q, sub, names.get(sub_id))


@app.post("/profile/classes/{grade_id}/quizzes/{qid}/report")
async def class_quiz_report(grade_id: int, qid: int, request: Request):
    """The class's analysis (PDF or Excel), or a page per student (PDF) for the ones picked."""
    user, grade = await _class(request, grade_id)
    body = await _json_body(request)
    q, names, _, _ = await _quiz_for_stats(user, grade_id, qid)
    fmt = "xlsx" if body.get("fmt") == "xlsx" else "pdf"
    ident = await _identity(user, {}, "")
    teacher = user.get("full_name") or ""
    try:
        if body.get("kind") == "students":
            picked = set(body["subs"]) if isinstance(body.get("subs"), list) else None
            items = [quiz_stats.student(q, s, names.get(s["id"])) for s in q["submissions"]
                     if s["status"] == "done" and (picked is None or s["id"] in picked)]
            items.sort(key=lambda x: x["name"])
            data = await run_in_threadpool(quiz_stats.students_pdf, ident, grade["label"], teacher, q["title"], items)
            fmt, name = "pdf", f"تقارير-الطلاب-{q['title']}"
        else:
            a = quiz_stats.analyze(q, names)
            if fmt == "xlsx":
                data = await run_in_threadpool(quiz_stats.class_xlsx, ident, grade["label"], q, a, names)
            else:
                data = await run_in_threadpool(quiz_stats.class_pdf, ident, grade["label"], teacher, a)
            name = f"تحليل-{q['title']}"
    except classes.ClassError as exc:
        raise HTTPException(400, str(exc))
    storage.track("export")
    return _class_file(data, fmt, name)


async def _impact(request: Request, grade_id: int, pre, post) -> tuple:
    user, grade = await _class(request, grade_id)
    if str(pre) == str(post):
        raise HTTPException(400, "اختر اختبارين مختلفين: قبلي وبعدي.")
    a, _, roster, a_ids = await _quiz_for_stats(user, grade_id, pre)
    b, _, _, b_ids = await _quiz_for_stats(user, grade_id, post)
    if not roster:
        raise HTTPException(400, "أضف طلاب الصف أولًا في «كشف الطلاب»؛ يُربط بها الطالب في الاختبارين.")
    return user, grade, quiz_stats.impact(a, b, a_ids, b_ids, roster)


@app.get("/profile/classes/{grade_id}/impact")
async def class_impact(grade_id: int, request: Request):
    """قياس الأثر: a quiz before teaching and one after, for the same students."""
    _, _, d = await _impact(request, grade_id, request.query_params.get("pre"), request.query_params.get("post"))
    return d


@app.post("/profile/classes/{grade_id}/impact/report")
async def class_impact_report(grade_id: int, request: Request):
    body = await _json_body(request)
    user, grade, d = await _impact(request, grade_id, body.get("pre"), body.get("post"))
    ident = await _identity(user, {}, "")
    if body.get("fmt") == "xlsx":
        data, fmt = await run_in_threadpool(quiz_stats.impact_xlsx, ident, grade["label"], d), "xlsx"
    else:
        data, fmt = await run_in_threadpool(quiz_stats.impact_pdf, ident, grade["label"], user.get("full_name") or "", d), "pdf"
    storage.track("export")
    return _class_file(data, fmt, f"قياس-الأثر-{grade['name']}")


@app.get("/robot", response_class=HTMLResponse)
async def robot_page(request: Request):
    """روبوت المتاهة for the students: open to all, no account (their progress stays in their browser)."""
    return templates.TemplateResponse(request, "robot.html", {"user": auth.current_user(request), "is_admin": False, "page": "robot"})


@app.get("/q/{token}", response_class=HTMLResponse)
async def quiz_page(token: str, request: Request):
    q = await run_in_threadpool(quizzes.by_token, token)
    user = auth.current_user(request)
    owner_kind = await run_in_threadpool(billing.kind_for, q["user_id"]) if q and q.get("user_id") else ""
    return templates.TemplateResponse(request, "quiz.html", {
        "user": user, "is_admin": False, "page": "quiz", "quiz": quizzes.public(q) if q else None,
        "terms_kind": owner_kind},  # the student sees their teacher's words (a trainee: «مدربك»)
        status_code=200 if q else 404, headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex"})


@app.post("/q/{token}")
async def quiz_submit(token: str, request: Request):
    body = await _json_body(request)
    try:
        return await run_in_threadpool(quizzes.submit, token, str(body.get("name") or "")[:200], body.get("answers"))
    except quizzes.QuizError as exc:
        raise HTTPException(400, str(exc))


CODE_TRIES = 15  # wrong entry codes from one address on one quiz in 5 minutes (a class behind one school address)
_code_fails: dict = {}


@app.post("/q/{token}/{step}")
async def quiz_online(token: str, step: str, request: Request):
    """«إلكتروني»: start (or carry on), save as it goes, send, and the result."""
    body = await _json_body(request)
    session = body.get("session") if isinstance(body.get("session"), str) else None
    try:
        if step == "start":
            # the entry code can't be guessed by trying them all: past CODE_TRIES wrong codes in 5 minutes from one
            # address on one quiz, it waits. Counted per address and quiz, so no one can lock a whole class out.
            key = (request.client.host if request.client else "", token[:40])
            now = time.time()
            tries = _code_fails[key] = [t for t in _code_fails.get(key, []) if now - t < 300]
            if len(tries) >= CODE_TRIES:
                raise HTTPException(429, "محاولات كثيرة لرمز الدخول، حاول بعد 5 دقائق.")
            try:
                return await run_in_threadpool(quizzes.start, token, str(body.get("name") or "")[:200], str(body.get("code") or "")[:60], session)
            except quizzes.QuizError as exc:
                if str(exc) == quizzes.WRONG_CODE:
                    tries.append(now)
                    if len(_code_fails) > 20000:  # memory stays bounded whatever arrives
                        _code_fails.clear()
                raise
        if step == "save":
            return await run_in_threadpool(quizzes.save, token, session, body.get("answers"), body.get("leaves"))
        if step == "send":
            return await run_in_threadpool(quizzes.send, token, session, body.get("answers"), body.get("leaves"))
        if step == "result":
            return await run_in_threadpool(quizzes.result, token, session)
    except quizzes.QuizError as exc:
        raise HTTPException(400, str(exc))
    raise HTTPException(404, "Not found")


@app.post("/q/{token}/certificate/pdf")
async def quiz_certificate(token: str, request: Request):
    """The certificate of a student whose mark reached the teacher's percent."""
    body = await _json_body(request)
    try:
        got = await run_in_threadpool(quizzes.cert_for, token, str(body.get("session") or ""))
    except quizzes.QuizError as exc:
        raise HTTPException(400, str(exc))
    if not got:
        raise HTTPException(403, "الشهادة غير متاحة لهذه المحاولة.")
    quiz, name = got
    teacher = await run_in_threadpool(db.get_user, quiz["user_id"])
    grade = await run_in_threadpool(db.own_grade, quiz["user_id"], quiz["grade_id"])
    try:
        ident = await _identity(teacher, {}, "")
        text = (f"يسرّنا أن نقدّم هذه الشهادة إلى {{الاسم}}، تقديرًا للتميّز في «{quiz['title']}»، "
                "مع أطيب التمنيات بدوام التفوّق والنجاح.")
        data = await run_in_threadpool(certificates.render, ident, (grade or {}).get("label") or "", [name],
                                       "شهادة شكر وتقدير", text, classes.text(teacher.get("full_name"), 80), "", "", None,
                                       teacher["id"])
    except (classes.ClassError, certificates.CertError) as exc:
        raise HTTPException(400, str(exc))
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(f"شهادة-{name}.pdf"), "Cache-Control": "no-store"})


@app.post("/profile/classes/{grade_id}/certificates")
async def class_certificates(grade_id: int, request: Request):
    user, grade = await _class(request, grade_id)
    body = await _json_body(request)
    roster = await _roster(user, grade_id)
    chosen = body.get("students") if isinstance(body.get("students"), list) else []
    names = [s["name"] for s in roster if s["id"] in set(map(str, chosen))]
    try:
        ident = await _identity(user, {}, "")
        signer = classes.text(body.get("signer") if "signer" in body else user.get("full_name"), 80)
        when = classes.text(body.get("date"), 40)
        title = classes.text(body.get("title"), 80) or "شهادة شكر وتقدير"
        text = classes.text(body.get("body"), classes.MAX_CERT_TEXT) or classes.DEFAULT_TEXT["m"]
        data = await run_in_threadpool(certificates.render, ident, grade["label"], names, title, text, signer,
                                       classes.text(body.get("role"), 60), when, body.get("style"), user["id"])
    except (classes.ClassError, certificates.CertError) as exc:
        raise HTTPException(400, str(exc))
    if request.query_params.get("preview"):
        return {"pages": await run_in_threadpool(classes.preview_pages, data), "names": names}
    storage.track("export")
    return _class_file(data, "pdf", f"شهادات-{grade['name']}")


# ---------- قوالب الشهادات (certificates.py): designs, the teacher's templates and backgrounds ----------

async def _cert_kit(user) -> dict:
    return certificates.kit((await run_in_threadpool(db.get_tool_data, user["id"], certificates.TOOL_ID) or {}).get("data"))


async def _cert_kit_save(user, kit: dict) -> None:
    await run_in_threadpool(db.set_tool_data, user["id"], certificates.TOOL_ID,
                            {"templates": kit["templates"], "backgrounds": kit["backgrounds"]})


@app.get("/profile/certificates/kit")
async def cert_kit(request: Request):
    user = auth.require_user(request)
    kit = await _cert_kit(user)
    return {**kit, "designs": {k: v[0] for k, v in certificates.DESIGNS.items()},
            "colors": {k: {"name": v[0], "hex": v[1]} for k, v in certificates.COLORS.items()},
            "occasions": [{"id": o[0], "label": o[1], "title": o[2], "m": o[3], "f": o[4]} for o in certificates.OCCASIONS],
            "has_logo": bool(user.get("has_logo"))}


@functools.lru_cache(maxsize=160)
def _cert_thumb(design: str, color: str) -> bytes:
    import base64
    ident = branding.Identity.from_payload({}, "", None)
    pdf = certificates.render(ident, "الصف", ["اسم الطالب"], "شهادة شكر وتقدير", certificates.OCCASIONS[0][3], "", "", "",
                              {"design": design, "color": color})
    return base64.b64decode(classes.preview_pages(pdf, 360)[0].split(",", 1)[1])


@app.get("/profile/certificates/thumb/{design}")
async def cert_thumb(design: str, request: Request, color: str = "design"):
    auth.require_user(request)
    if design not in certificates.DESIGNS:
        raise HTTPException(404, "التصميم غير موجود")
    color = color if color in certificates.COLORS else "design"
    data = await run_in_threadpool(_cert_thumb, design, color)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@app.put("/profile/certificates/templates")
async def cert_template_save(request: Request):
    user = auth.require_user(request)
    body = await _json_body(request)
    kit = await _cert_kit(user)
    raw = body.get("template") if isinstance(body.get("template"), dict) else {}
    old = next((t for t in kit["templates"] if t["id"] == raw.get("id")), None)
    try:
        t = certificates.clean_template(raw, old["id"] if old else None)
    except certificates.CertError as exc:
        raise HTTPException(400, str(exc))
    if old:
        kit["templates"] = [t if x["id"] == old["id"] else x for x in kit["templates"]]
    else:
        if len(kit["templates"]) >= certificates.MAX_TEMPLATES:
            raise HTTPException(400, f"وصلت إلى الحد ({certificates.MAX_TEMPLATES} قالبًا)؛ احذف قالبًا لتضيف غيره.")
        kit["templates"].append(t)
    await _cert_kit_save(user, kit)
    return {"ok": True, "template": t, "templates": kit["templates"]}


@app.delete("/profile/certificates/templates/{tid}")
async def cert_template_delete(tid: str, request: Request):
    user = auth.require_user(request)
    kit = await _cert_kit(user)
    kit["templates"] = [t for t in kit["templates"] if t["id"] != tid]
    await _cert_kit_save(user, kit)
    return {"ok": True, "templates": kit["templates"]}


@app.post("/profile/certificates/backgrounds")
async def cert_background_add(request: Request, file: UploadFile = File(...)):
    user = auth.require_user(request)
    try:
        name = Path(file.filename or "").name
        if not name.lower().endswith((".png", ".jpg", ".jpeg")):
            raise HTTPException(400, "استخدم صورة PNG أو JPG.")
        data = await file.read(certificates.MAX_BG_BYTES + 1)
    finally:
        await file.close()
    kit = await _cert_kit(user)
    if len(kit["backgrounds"]) >= certificates.MAX_BACKGROUNDS:
        raise HTTPException(400, f"وصلت إلى الحد ({certificates.MAX_BACKGROUNDS} خلفيات)؛ احذف خلفية لتضيف غيرها.")
    try:
        bid = await run_in_threadpool(certificates.save_background, user["id"], data)
    except certificates.CertError as exc:
        raise HTTPException(400, str(exc))
    kit["backgrounds"].append({"id": bid, "name": classes.text(Path(name).stem, 60) or "خلفية"})
    await _cert_kit_save(user, kit)
    return {"ok": True, "id": bid, "backgrounds": kit["backgrounds"]}


@app.get("/profile/certificates/backgrounds/{bid}")
async def cert_background_get(bid: str, request: Request):
    user = auth.require_user(request)
    if not any(b["id"] == bid for b in (await _cert_kit(user))["backgrounds"]):
        raise HTTPException(404, "الخلفية غير موجودة")
    path = certificates._bg_path(user["id"], bid)
    if not path.exists():
        raise HTTPException(404, "الخلفية غير موجودة")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@app.delete("/profile/certificates/backgrounds/{bid}")
async def cert_background_delete(bid: str, request: Request):
    user = auth.require_user(request)
    kit = await _cert_kit(user)
    kit["backgrounds"] = [b for b in kit["backgrounds"] if b["id"] != bid]
    await _cert_kit_save(user, kit)
    await run_in_threadpool(certificates.delete_background, user["id"], bid)
    return {"ok": True, "backgrounds": kit["backgrounds"]}


# ---------- «نماذجي»: forms kept in the profile, picked inside a tool ----------

@app.get("/profile/forms")
async def forms_list(request: Request, kind: str | None = None):
    user = auth.require_user(request)
    if kind is not None and kind not in user_forms.KINDS:
        raise HTTPException(400, "نوع النموذج غير معروف.")
    rows = await run_in_threadpool(db.list_forms, user["id"], kind)
    count, used = await run_in_threadpool(db.forms_usage, user["id"])
    return {"forms": [user_forms.public(r) for r in rows], "count": count, "max": user_forms.MAX_FORMS,
            "used": used, "limit": user_forms.MAX_TOTAL_BYTES,
            "kinds": {k: {"label": v["label"], "hint": v["hint"], "ext": list(v["ext"]), "max_mb": v["max_mb"]}
                      for k, v in user_forms.KINDS.items()}}


@app.post("/profile/forms")
async def forms_add(request: Request, file: UploadFile = File(...), kind: str = Form(...), name: str = Form(""),
                    default: str = Form("")):
    user = auth.require_user(request)
    spec = user_forms.KINDS.get(kind)
    try:
        if not spec:
            raise HTTPException(400, "اختر نوع النموذج.")
        data = await file.read(spec["max_mb"] * 1048576 + 1)
        filename = Path(file.filename or "").name
    finally:
        await file.close()
    try:
        rec = await run_in_threadpool(user_forms.save, user, kind, filename, data, name, default in ("1", "true", "on"))
    except AnalysisError as exc:
        raise HTTPException(400, _safe_detail(exc, "forms add"))
    await run_in_threadpool(activity.record, request, user["id"], "form_add", rec["name"])
    return {"ok": True, "form": user_forms.public(rec)}


@app.put("/profile/forms/{form_id}")
async def forms_update(form_id: int, request: Request):
    user = auth.require_user(request)
    body = await _json_body(request)
    name = user_forms.clean_name(body.get("name")) if "name" in body else None
    if "name" in body and not name:
        raise HTTPException(400, "اكتب اسم النموذج.")
    rec = await run_in_threadpool(db.update_form, user["id"], form_id, name, body.get("default") is True)
    if not rec:
        raise HTTPException(404, "النموذج غير موجود.")
    return {"ok": True, "form": user_forms.public(rec)}


@app.delete("/profile/forms/{form_id}")
async def forms_delete(form_id: int, request: Request):
    user = auth.require_user(request)
    stored = await run_in_threadpool(db.delete_form, user["id"], form_id)
    if stored is None:
        raise HTTPException(404, "النموذج غير موجود.")
    user_forms.remove(stored, user["id"])
    return {"ok": True}


@app.get("/profile/forms/{form_id}/file")
async def forms_download(form_id: int, request: Request):
    user = auth.require_user(request)  # each user reads only their own forms
    rec = await run_in_threadpool(db.get_form, user["id"], form_id)
    path = user_forms.file_path(rec["stored_name"], user["id"]) if rec else None
    if not path:
        raise HTTPException(404, "النموذج غير موجود.")
    ext = user_forms.KINDS[rec["kind"]]["store"]
    return FileResponse(path, filename=f"{rec['name']}{ext}", media_type="application/octet-stream")


@app.post("/tools/{tool_id}/process-form/{form_id}")
async def process_form(tool_id: str, form_id: int, request: Request):
    """A tool's upload step with a form from «نماذجي» instead of a new file: the same checks, the same result."""
    user = auth.require_user(request)
    tool = get_enabled(tool_id)
    if not tool or tool_id not in user_forms.TOOL_KIND:
        raise HTTPException(404, "الأداة غير متاحة حاليًا")
    try:
        name, data = await run_in_threadpool(user_forms.read, user, form_id, tool_id)
    except LookupError:
        raise HTTPException(404, "النموذج غير موجود.")
    except AnalysisError as exc:
        raise HTTPException(400, _safe_detail(exc, "forms use"))
    if not safety.signature_ok(name, data):
        raise HTTPException(400, safety.signature_message(name))
    try:
        result = await run_in_threadpool(tool.process, [(name, data)], {})
    except AnalysisError as exc:
        raise HTTPException(422, _safe_detail(exc, f"process {tool.id}"))
    storage.track("process", tool.id)
    return result


# Tools whose export request holds all the work (no temporary upload token): a saved file keeps that request
# as its "recipe", so "ملفاتي" can make it again with one click or reopen it in the tool for editing.
RECIPE_TOOLS = {
    "trainer_schedule": ["pdf", "xlsx"], "curriculum_planner": ["pdf", "xlsx"], "class_activities": ["pdf", "xlsx"],
    "lesson_builder": ["pdf", "pptx"], "grade_calculator": ["pdf", "xlsx"], "study_planner": ["pdf", "xlsx"],
    "study_timer": ["pdf", "xlsx"],
}
EDITABLE_TOOLS = {"trainer_schedule", "curriculum_planner", "class_activities", "lesson_builder"}  # tools with an "apply" in the page


def _recipe(tool_id: str, fmt: str, body: dict) -> dict | None:
    """The export request without anything that is not the user's work: identity comes from the profile at the
    time of use, and an uploaded logo image is not kept (the saved profile logo is, as the word "profile")."""
    if tool_id not in RECIPE_TOOLS:
        return None
    out = {k: v for k, v in body.items() if k not in ("profile", "logo")}
    out["logo"] = "profile" if body.get("logo") == "profile" else None
    out["_fmt"] = fmt
    return out


TOO_TALL = ("تعذّر ترتيب الملف: إحدى الخانات تحتوي محتوى أطول من صفحة كاملة. قسّم هذا المحتوى على أكثر من خانة "
            "أو قلّل النص فيها ثم أعد المحاولة.")


def _settings(raw) -> dict | None:
    """The tool's options as the page sent them with an export (to reopen the tool set the same way later)."""
    if not isinstance(raw, dict) or not raw:
        return None
    text = json.dumps(raw, ensure_ascii=False)
    return raw if len(text.encode()) <= db.MAX_SETTINGS else None


async def _run_export(tool, fmt: str, body: dict, user: dict | None, request: Request | None = None) -> Response:
    settings = _settings(body.pop("_settings", None))
    batch_token = (request.headers.get("x-batch-token") or "").strip() if request else ""
    recipe = _recipe(tool.id, fmt, body)
    _with_profile(body, user)
    # "profile" = the logo saved in the profile: the page sends this word instead of re-uploading the image
    logo = await run_in_threadpool(_profile_logo, user) if body.get("logo") == "profile" else _decode_logo(body.get("logo"))
    try:
        res = await run_in_threadpool(tool.export, body, fmt, logo)
    except (ValueError, AnalysisError, TypeError, KeyError, AttributeError, IndexError) as exc:
        raise HTTPException(400, _safe_detail(exc, f"export {tool.id}/{fmt}"))
    except LayoutError as exc:  # one cell or block taller than a whole page
        storage.log_error(f"export {tool.id}/{fmt}", exc)
        raise HTTPException(400, TOO_TALL)
    storage.track(f"export_{fmt}", tool.id)
    headers = {"Content-Disposition": _disposition("attachment", res.filename), "X-Saved-File": "guest",
               "X-Export-Tool": tool.id}
    # a file on disk (the PDF splitter's large outputs) is described from the tool's own facts, never read whole
    facts = await run_in_threadpool(branding.describe, b"" if res.path else res.content,
                                    "" if res.path else res.filename.rsplit(".", 1)[-1].lower(), res.summary)
    headers["X-Export-Summary"] = quote(json.dumps(facts, ensure_ascii=False))
    if user:  # signed-in users also get a copy in "ملفاتي وتنزيلاتي"
        try:
            if res.parts:  # a ZIP is kept as the files inside it, each one openable from "ملفاتي"
                recs = []
                for name, content in res.parts:
                    part_body = {**body, "title": user_files.clean_name(name)}
                    recs.append(await run_in_threadpool(user_files.save, user, tool.id, tool.name, fmt, name, content, part_body))
                rec = next((r for r in recs if r), None)
            else:
                rec = await run_in_threadpool(user_files.save, user, tool.id, tool.name, fmt, res.filename,
                                              res.path or res.content, body, recipe, settings)
            headers["X-Saved-File"] = str(rec["id"]) if rec else "skipped"
        except user_files.FileError as exc:
            headers["X-Saved-File"] = "full"
            headers["X-Saved-File-Message"] = quote(str(exc))
        except Exception as exc:  # saving the copy must never block the download itself
            storage.log_error("user_files.save", exc, {"tool": tool.id})
            headers["X-Saved-File"] = "error"
    if batch_token:  # part of a batch: the file is kept in the batch folder and the page gets a short receipt
        source = unquote(request.headers.get("x-batch-source") or "")[:200]
        try:
            suffix = unquote(request.headers.get("x-batch-suffix") or "")[:60]
            item = await run_in_threadpool(batch.add, batch_token, user["id"] if user else 0, res.filename, res.data(),
                                           source, facts.get("facts") if isinstance(facts, dict) else None, suffix)
        except batch.BatchError as exc:
            raise HTTPException(409, str(exc))
        return JSONResponse({"ok": True, "item": item, "filename": res.filename, "saved": headers["X-Saved-File"],
                             "summary": facts}, headers={"X-Export-Tool": tool.id, "X-Saved-File": headers["X-Saved-File"]})
    if res.path:  # sent from disk in chunks
        return FileResponse(res.path, media_type=res.media_type, headers=headers)
    return Response(res.content, media_type=res.media_type, headers=headers)


@app.post("/tools/{tool_id}/export/{fmt}")
async def export(tool_id: str, fmt: str, request: Request):
    tool = get_enabled(tool_id)
    if not tool:
        raise HTTPException(404, "الأداة غير متاحة حاليًا")
    return await _run_export(tool, fmt, await _any_json_dict(request), auth.current_user(request), request)


@app.post("/tools/{tool_id}/export-preview/{fmt}")
async def export_preview(tool_id: str, fmt: str, request: Request):
    """The file an export would give, shown as page images or tables before downloading: not saved, not counted."""
    tool = get_enabled(tool_id)
    if not tool:
        raise HTTPException(404, "الأداة غير متاحة حاليًا")
    body = await _any_json_dict(request)
    body.pop("_settings", None)
    user = auth.current_user(request)
    _with_profile(body, user)
    logo = await run_in_threadpool(_profile_logo, user) if body.get("logo") == "profile" else _decode_logo(body.get("logo"))
    try:
        res = await run_in_threadpool(tool.export, body, fmt, logo)
    except (ValueError, AnalysisError, TypeError, KeyError, AttributeError, IndexError) as exc:
        raise HTTPException(400, _safe_detail(exc, f"preview {tool.id}/{fmt}"))
    except LayoutError as exc:  # one cell or block taller than a whole page
        storage.log_error(f"preview {tool.id}/{fmt}", exc)
        raise HTTPException(400, TOO_TALL)
    ext = res.filename.rsplit(".", 1)[-1].lower()
    content = await run_in_threadpool(res.data)
    summary = await run_in_threadpool(branding.describe, content, ext, res.summary)
    # the file is kept for a while: the dialog reads its later pages from it instead of making it again
    token = await run_in_threadpool(batch.keep_preview, user["id"] if user else 0, content, ext, res.filename, summary)
    out = await run_in_threadpool(previews.render, content, ext)
    out.update(filename=res.filename, summary=summary, token=token)
    storage.track("preview", tool.id)
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


@app.get("/tools/waiting_class/questions")
async def waiting_questions(catalog: str = "", request: Request = None):
    """حصة الانتظار: the playable questions of a grade's subject in «بنك منجزي» (and the teacher's school bank)."""
    import waiting_class
    if not get_enabled("waiting_class"):
        raise HTTPException(404, "الأداة غير متاحة حاليًا")
    user = auth.current_user(request)
    try:
        out = await run_in_threadpool(waiting_class.questions, catalog, user)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


@app.get("/tools/previews/{token}")
async def kept_preview(token: str, request: Request):
    """More pages (or rows) of a preview made by export-preview."""
    user = auth.current_user(request)
    try:
        path, meta = await run_in_threadpool(batch.preview_file, token, user["id"] if user else 0)
    except batch.BatchError as exc:
        raise HTTPException(404, str(exc))
    out = await run_in_threadpool(lambda: previews.render(path, meta["ext"], **_preview_args(request)))
    out["filename"] = meta.get("filename")
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


# ---------- batches: one tool over several files, downloaded together as an organised ZIP ----------

def _batch_uid(request: Request) -> int:
    user = auth.current_user(request)
    return user["id"] if user else 0


@app.post("/tools/batch")
async def batch_start(request: Request):
    body = await _any_json_dict(request)
    tool = get_enabled(str(body.get("tool_id") or ""))
    if not tool:
        raise HTTPException(404, "الأداة غير متاحة حاليًا")
    storage.track("batch", tool.id)
    return await run_in_threadpool(batch.create, _batch_uid(request), tool.id, tool.name, str(body.get("title") or "")[:120])


@app.get("/tools/batch/{token}")
async def batch_info(token: str, request: Request):
    try:
        return await run_in_threadpool(batch.info, token, _batch_uid(request))
    except batch.BatchError as exc:
        raise HTTPException(404, str(exc))


@app.post("/tools/batch/{token}/note")
async def batch_note(token: str, request: Request):
    body = await _any_json_dict(request)
    try:
        await run_in_threadpool(batch.note, token, _batch_uid(request), str(body.get("source") or ""), str(body.get("message") or ""))
    except batch.BatchError as exc:
        raise HTTPException(404, str(exc))
    return {"ok": True}


@app.get("/tools/batch/{token}/zip")
async def batch_zip(token: str, request: Request):
    try:
        path, name = await run_in_threadpool(batch.zip_path, token, _batch_uid(request))
    except batch.BatchError as exc:
        raise HTTPException(404, str(exc))
    storage.track("batch_zip")
    return _file_stream(path, name, "application/zip")


@app.delete("/tools/batch/{token}")
async def batch_delete(token: str, request: Request):
    try:
        await run_in_threadpool(batch.remove, token, _batch_uid(request))
    except batch.BatchError as exc:
        raise HTTPException(404, str(exc))
    return {"ok": True}


def _disposition(kind: str, filename: str) -> str:
    """HTTP headers are Latin-1: an Arabic name goes in filename* only, with a plain fallback beside it."""
    plain = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("_") or "file"
    if "." in filename and "." not in plain:
        plain += "." + filename.rsplit(".", 1)[-1]
    return f"{kind}; filename=\"{plain}\"; filename*=UTF-8''{quote(filename)}"


@app.post("/tools/{tool_id}/preview")
async def tool_preview(tool_id: str, request: Request):
    """A prepared file shown inside the page before download: inline, not stored, not counted as an export."""
    tool = get_enabled(tool_id)
    if not tool:
        raise HTTPException(404, "الأداة غير متاحة حاليًا")
    body = await _any_json_dict(request)
    try:
        res = await run_in_threadpool(tool.preview, body)
    except (ValueError, AnalysisError, TypeError, KeyError, AttributeError, IndexError) as exc:
        raise HTTPException(400, _safe_detail(exc, f"preview {tool.id}"))
    headers = {"Content-Disposition": _disposition("inline", res.filename), "Cache-Control": "no-store"}
    if res.path:
        return FileResponse(res.path, media_type=res.media_type, headers=headers)
    return Response(res.content, media_type=res.media_type, headers=headers)


@app.post("/tools/{tool_id}/action/{name}")
async def tool_action(tool_id: str, name: str, request: Request):
    tool = get_enabled(tool_id)
    if not tool:
        raise HTTPException(404, "الأداة غير متاحة حاليًا")
    body = await _any_json_dict(request)
    body.pop("ai_uid", None)
    if tool.id in SMART_TOOLS and str(body.pop("ai", "")) == "1":  # the smart preparation: a signed-in subscriber
        user = auth.current_user(request)
        if user:
            body["ai_uid"] = user["id"]
    try:
        return await run_in_threadpool(tool.action, name, body)
    except (ValueError, AnalysisError, TypeError, KeyError, AttributeError, IndexError) as exc:
        raise HTTPException(400, _safe_detail(exc, f"action {tool.id}/{name}"))


# ---------- Admin ----------

def _admin_view(request: Request, error: str = "", status: int = 200):
    return templates.TemplateResponse(request, "admin.html", {"logged_in": auth.is_admin(request), "error": error,
                                                              "user": auth.current_user(request), "page": "admin",
                                                              "is_admin": auth.is_admin(request)},
                                      status_code=status)


@app.get("/admin", response_class=HTMLResponse)
async def admin_page(request: Request):
    return _admin_view(request)


@app.get("/admin/calendar", response_class=HTMLResponse)
async def admin_calendar_page(request: Request):
    """The official school calendar, on a page of its own (it was a section of the admin panel)."""
    if not auth.is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    return templates.TemplateResponse(request, "admin_calendar.html", {"user": auth.current_user(request), "page": "admin",
                                                                       "is_admin": True})


def _form_csrf_ok(request: Request, form) -> bool:
    """A plain HTML form proves itself with its hidden field; a script posting a form sends the header instead."""
    return auth.csrf_matches(request, form.get(auth.CSRF_FIELD)) or auth.csrf_matches(request, request.headers.get(auth.CSRF_HEADER))


async def _read_passcode(request: Request) -> tuple[str, bool]:
    """Returns (passcode, is_html_form). Accepts the HTML form or a JSON body."""
    ctype = request.headers.get("content-type", "")
    if ctype.startswith(("application/x-www-form-urlencoded", "multipart/form-data")):
        form = await request.form()
        if not _form_csrf_ok(request, form):
            raise HTTPException(403, auth.CSRF_MESSAGE)
        return str(form.get("passcode") or form.get("password") or "")[:200], True
    try:
        body = await request.json()
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    return str(body.get("passcode") or body.get("password") or "")[:200], False


@app.post("/admin/login")
async def admin_login(request: Request):
    try:
        passcode, is_form = await _read_passcode(request)
    except HTTPException as exc:
        return _admin_view(request, exc.detail, exc.status_code)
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
    auth.start_session(response, request)
    return response


@app.post("/admin/logout")
async def admin_logout(request: Request):
    is_json = request.headers.get("content-type", "").startswith("application/json")
    if not is_json and request.headers.get(auth.CSRF_HEADER) is None:  # the plain HTML form
        form = await request.form()
        if not _form_csrf_ok(request, form):
            return _admin_view(request, auth.CSRF_MESSAGE, 403)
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
        "api_key": {"masked": _mask(key), "source": source, "model": llm.model()},
        "lesson_ai": lesson_ai.switched_on(),
        "tools": [{**t.public(), "enabled": t.id not in disabled} for t in REGISTRY.values()],
        "stats": storage.stats(),
        "errors": storage.errors(100),
        "default_password": auth.using_default(),
        "users": {"count": db.count_users(), "recent": db.list_users(),
                  "plans": await run_in_threadpool(billing.plan_labels)},
        "storage": await run_in_threadpool(storage_health.report),
    }


@app.post("/admin/api/key", dependencies=[Depends(auth.require_admin)])
async def admin_set_key(request: Request):
    # a copy from another page can bring spaces, a line break, quotes or invisible direction marks with it
    key = re.sub(r"[\s\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff\"'`]", "", str((await _json_body(request)).get("key") or ""))
    if key and not re.fullmatch(r"[A-Za-z0-9_\-.~+/=]{20,300}", key):
        raise HTTPException(400, "صيغة المفتاح غير صحيحة؛ انسخه من جديد من Google AI Studio (يبدأ عادة بـ AIza).")
    storage.update_settings(gemini_api_key=key)
    return {"ok": True}


# ---------- «بنك منجزي»: the admin turns textbook pages into a draft, reviews it, then publishes it ----------

@app.get("/admin/api/bank", dependencies=[Depends(auth.require_admin)])
async def admin_bank():
    return {"catalog": bank_catalog.for_page(), "terms": question_bank.TERMS, "ai": llm.available(),
            "drafts": await run_in_threadpool(shared_bank.drafts),
            "public": await run_in_threadpool(shared_bank.public_listing)}


@app.post("/admin/api/bank/draft", dependencies=[Depends(auth.require_admin)])
async def admin_bank_draft(request: Request, file: UploadFile = File(...)):
    form = await request.form()
    catalog, term = str(form.get("catalog") or ""), str(form.get("term") or "")
    if not bank_catalog.valid(catalog) or term not in question_bank.TERMS:
        await file.close()
        raise HTTPException(400, "اختر الصف والمادة والفصل الدراسي.")
    try:
        data = await file.read(MAX_BOOK_MB * 1024 * 1024 + 1)
        name = Path(file.filename or "book.pdf").name
    finally:
        await file.close()
    if len(data) > MAX_BOOK_MB * 1024 * 1024 or not name.lower().endswith(".pdf") or not safety.signature_ok(name, data):
        raise HTTPException(400, f"ارفع ملف PDF حتى {MAX_BOOK_MB} ميجابايت.")
    per = max(3, min(20, int(str(form.get("per_lesson") or "8")) if str(form.get("per_lesson") or "8").isdigit() else 8))

    def run():
        ext = pdf_text.extract(data, form.get("start_page"), form.get("end_page"), max_pages=40)
        if pdf_text.letters(ext["text"]) < 200:
            raise AnalysisError(pdf_text.no_text_message(ext, "لم أجد نصًا واضحًا في هذه الصفحات."))
        units = lesson_ai.bank_from_text(ext["text"], per, bank_catalog.GRADES[catalog.split(":")[0]])
        if not units:
            raise AnalysisError("لم تخرج أسئلة من هذه الصفحات؛ جرّب صفحات درس أو وحدة.")
        pages = f"{name} ص{ext['start']}-{ext['end']}"
        return shared_bank.add_draft(catalog, term, pages, units)
    try:
        draft_id = await run_in_threadpool(run)
    except AnalysisError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        storage.log_error("admin.bank_draft", exc, {"catalog": catalog})
        raise HTTPException(400, f"تعذّر إعداد الأسئلة: {type(exc).__name__}: {str(exc)[:200]}")
    return {"ok": True, "id": draft_id}


@app.put("/admin/api/bank/draft/{draft_id}", dependencies=[Depends(auth.require_admin)])
async def admin_bank_draft_save(draft_id: int, request: Request):
    try:
        ok = await run_in_threadpool(shared_bank.save_draft, draft_id, await _json_body(request))
    except AnalysisError as exc:
        raise HTTPException(400, str(exc))
    if not ok:
        raise HTTPException(404, "المسودة غير موجودة.")
    return {"ok": True}


@app.post("/admin/api/bank/draft/{draft_id}/publish", dependencies=[Depends(auth.require_admin)])
async def admin_bank_publish(draft_id: int):
    try:
        n = await run_in_threadpool(shared_bank.publish, draft_id)
    except AnalysisError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "added": n}


@app.delete("/admin/api/bank/draft/{draft_id}", dependencies=[Depends(auth.require_admin)])
async def admin_bank_draft_drop(draft_id: int):
    await run_in_threadpool(shared_bank.drop_draft, draft_id)
    return {"ok": True}


@app.delete("/admin/api/bank/public/{catalog}/{term}", dependencies=[Depends(auth.require_admin)])
async def admin_bank_clear(catalog: str, term: str):
    if not bank_catalog.valid(catalog) or term not in question_bank.TERMS:
        raise HTTPException(400, "غير معروف.")
    await run_in_threadpool(shared_bank.clear_public, catalog, term)
    return {"ok": True}


@app.post("/admin/api/model", dependencies=[Depends(auth.require_admin)])
async def admin_set_model(request: Request):
    name = re.sub(r"^models/", "", re.sub(r"\s", "", str((await _json_body(request)).get("model") or "")))
    if name and not re.fullmatch(r"[A-Za-z0-9.\-_]{3,60}", name):
        raise HTTPException(400, "اسم النموذج غير صحيح؛ مثال: gemini-3.5-flash-lite")
    storage.update_settings(gemini_model=name)
    return {"ok": True, "model": llm.model()}


@app.post("/admin/api/lesson-ai", dependencies=[Depends(auth.require_admin)])
async def admin_lesson_ai(request: Request):
    storage.update_settings(lesson_ai=bool((await _json_body(request)).get("on")))
    return {"ok": True, "on": lesson_ai.switched_on()}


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
    enabled = bool((await _json_body(request)).get("enabled"))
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
    auth.start_session(response, request)  # keep this admin signed in; other admin sessions end with the old passcode
    return response


@app.delete("/admin/api/users/{user_id}", dependencies=[Depends(auth.require_admin)])
async def admin_delete_user(user_id: int):
    await run_in_threadpool(db.delete_user_files, user_id)
    deleted, logo = await run_in_threadpool(db.delete_user, user_id)
    if not deleted:
        raise HTTPException(404, "المستخدم غير موجود")
    uploads.delete_logo(logo)
    user_files.remove_user_dir(user_id)
    user_forms.remove_user_dir(user_id)
    portfolio_evidence.remove_user_dir(user_id)
    certificates.remove_user(user_id)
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
    if "is_active" in fields:
        await run_in_threadpool(activity.record, request, user_id, "account_status", "مفعّل" if user["is_active"] else "معطّل")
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
    await run_in_threadpool(activity.record, request, user_id, "password_reset")
    return {"ok": True}


@app.get("/admin/api/password-requests", dependencies=[Depends(auth.require_admin)])
async def admin_password_requests():
    return {"requests": await run_in_threadpool(db.password_requests)}


@app.delete("/admin/api/password-requests/{rid}", dependencies=[Depends(auth.require_admin)])
async def admin_password_request_drop(rid: int):
    await run_in_threadpool(db.drop_password_requests, None, rid)
    return {"ok": True}


@app.delete("/admin/api/errors", dependencies=[Depends(auth.require_admin)])
async def admin_clear_errors():
    storage.clear_errors()
    return {"ok": True}


# ---------- database backups and integrity checks (admin only) ----------

def _backup_error(exc: Exception):
    storage.log_error("backup", str(exc) if isinstance(exc, backups.BackupError) else exc)
    return HTTPException(400, str(exc) if isinstance(exc, backups.BackupError) else "تعذّر إكمال العملية؛ راجع سجل الأخطاء.")


@app.get("/admin/api/backups", dependencies=[Depends(auth.require_admin)])
async def admin_backups():
    return await run_in_threadpool(backups.status)


@app.post("/admin/api/backups", dependencies=[Depends(auth.require_admin)])
async def admin_backup_create():
    try:
        meta = await run_in_threadpool(backups.create, "manual")
    except Exception as exc:
        raise _backup_error(exc)
    storage.track("db_backup")
    return {"ok": True, "backup": meta, "status": await run_in_threadpool(backups.status)}


@app.put("/admin/api/backups/settings", dependencies=[Depends(auth.require_admin)])
async def admin_backup_settings(request: Request):
    body = await _json_body(request)
    try:
        await run_in_threadpool(backups.save_settings, int(body.get("every_hours", -1)), int(body.get("keep", -1)))
    except (TypeError, ValueError, backups.BackupError):
        raise HTTPException(400, "قيمة غير مسموحة.")
    return {"ok": True, "status": await run_in_threadpool(backups.status)}


@app.post("/admin/api/db/check", dependencies=[Depends(auth.require_admin)])
async def admin_db_check():
    try:
        return await run_in_threadpool(backups.check_live)
    except Exception as exc:
        raise _backup_error(exc)


@app.post("/admin/api/backups/{name}/verify", dependencies=[Depends(auth.require_admin)])
async def admin_backup_verify(name: str):
    try:
        return await run_in_threadpool(backups.verify, name)
    except FileNotFoundError:
        raise HTTPException(404, "النسخة غير موجودة")
    except Exception as exc:
        raise _backup_error(exc)


@app.post("/admin/api/backups/{name}/download", dependencies=[Depends(auth.require_admin)])
async def admin_backup_download(name: str, request: Request):
    """The copy holds every account's password hash: the passcode is asked again before it leaves the server."""
    passcode = str((await _json_body(request)).get("passcode") or "")[:200]
    if not passcode or not await run_in_threadpool(auth.check_passcode, request, passcode):
        storage.log_error("admin.backup_download", "Wrong passcode for a backup download",
                          {"ip": request.client.host if request.client else ""})
        raise HTTPException(403, "الرمز السري غير صحيح.")  # 403, not 401: the admin session itself is still valid
    path = await run_in_threadpool(backups.path_for, name)
    if not path:
        raise HTTPException(404, "النسخة غير موجودة")
    storage.track("db_backup_download")
    return _file_stream(path, name, "application/vnd.sqlite3")


@app.delete("/admin/api/backups/{name}", dependencies=[Depends(auth.require_admin)])
async def admin_backup_delete(name: str):
    if not await run_in_threadpool(backups.delete, name):
        raise HTTPException(404, "النسخة غير موجودة")
    return {"ok": True, "status": await run_in_threadpool(backups.status)}


# ---------- «ملف الإنجاز» (portfolio wizard): open to visitors, outputs saved in «ملفاتي» for signed-in users ----------

PF_COOKIE = "pf_guest"  # a visitor's files are tied to this unguessable token (only its hash is used on disk)
PF_FILE_ROLES = set(portfolio_evidence.ROLES)
PF_UPLOAD_ERRORS = (portfolio_evidence.EvidenceError, db.AccountError)


def _pf_owner(request: Request, user: dict | None = None) -> portfolio_evidence.Owner:
    user = user or auth.current_user(request)
    if user:
        owner = portfolio_evidence.Owner.user(user["id"])
        try:  # files uploaded as a visitor before signing in move to the account
            portfolio_evidence.adopt(portfolio_evidence.Owner.guest(request.cookies.get(PF_COOKIE, "")), owner)
        except portfolio_evidence.EvidenceError:
            pass
        return owner
    try:
        return portfolio_evidence.Owner.guest(request.cookies.get(PF_COOKIE, ""))
    except portfolio_evidence.EvidenceError as exc:
        raise HTTPException(400, str(exc))


def _pf_tool_ready(step: str) -> None:
    if not get_enabled(portfolio.TOOL_OF[step]):
        raise HTTPException(403, "هذه الأداة متوقفة حاليًا من إدارة المنصة؛ يمكنك تخطي هذه الخطوة.")


def _pf_profile_colors(user: dict | None) -> dict | None:
    logo = _profile_logo(user) if user else None
    return portfolio_exporters.palette_json(logo) if logo else None


@app.get("/portfolio/school", response_class=HTMLResponse)
async def portfolio_school_page(request: Request):
    """ملف الإنجاز للمدارس: the eleven elements of the teacher's performance evaluation."""
    user = auth.current_user(request)
    grades = []
    if user and await run_in_threadpool(billing.can_use, user["id"], "teacher"):
        grades = [{"id": g["id"], "name": g["name"], "archived": bool(g["archived"])}
                  for g in await run_in_threadpool(db.bank_tree, user["id"])]
    response = templates.TemplateResponse(request, "portfolio_school.html", {
        "user": user, "is_admin": auth.is_admin(request), "page": "portfolio",
        "standards": [{"key": k, "title": t, "about": a, "hints": h} for k, t, a, h in portfolio_school.STANDARDS],
        "limits": {"per": portfolio_school.MAX_PER_STANDARD, "personal": portfolio.MAX_PERSONAL,
                   "image_mb": portfolio_evidence.MAX_BYTES["image"] // (1024 * 1024),
                   "pdf_mb": portfolio_evidence.MAX_BYTES["pdf"] // (1024 * 1024), "note": portfolio_school.NOTE_LEN},
        "grades": grades, "categories": portfolio.CATEGORIES, "pf_designs": portfolio_designs.DESIGNS})
    response.headers["Cache-Control"] = "no-store"
    if not user and not portfolio_evidence.GUEST_RE.match(request.cookies.get(PF_COOKIE, "")):
        response.set_cookie(PF_COOKIE, secrets.token_urlsafe(32), httponly=True, samesite="strict",
                            secure=auth._secure(request), path="/portfolio")
    return response


@app.get("/portfolio", response_class=HTMLResponse)
async def portfolio_page(request: Request):
    user = auth.current_user(request)
    # the schools' edition is arranged on the performance evaluation; the institutes keep this one
    if request.query_params.get("v") != "institute" and await run_in_threadpool(billing.kind_for, user["id"] if user else None) != "institute":
        return RedirectResponse("/portfolio/school", status_code=303)
    response = templates.TemplateResponse(request, "portfolio.html", {
        "user": user, "profile": _profile_json(user), "is_admin": auth.is_admin(request), "page": "portfolio",
        "steps": portfolio.STEPS,
        "limits": {"personal": portfolio.MAX_PERSONAL, "image_mb": portfolio_evidence.MAX_BYTES["image"] // (1024 * 1024),
                   "pdf_mb": portfolio_evidence.MAX_BYTES["pdf"] // (1024 * 1024),
                   "sheet_mb": portfolio_evidence.MAX_BYTES["sheet"] // (1024 * 1024),
                   "deck_mb": portfolio_evidence.MAX_BYTES["deck"] // (1024 * 1024), "decks": portfolio.MAX_DECKS,
                   "cases": portfolio.MAX_CASES, "evidence": portfolio.MAX_EVIDENCE,
                   "exam_pages": portfolio_evidence.MAX_PDF_PAGES},
        "remedies": portfolio.REMEDIES, "results": portfolio.RESULTS, "exam_kinds": portfolio.EXAM_KINDS,
        "pf_designs": portfolio_designs.DESIGNS,
        "tools_off": [s for s, t in portfolio.TOOL_OF.items() if not get_enabled(t)],
        "profile_colors": await run_in_threadpool(_pf_profile_colors, user)})
    response.headers["Cache-Control"] = "no-store"
    if not user and not portfolio_evidence.GUEST_RE.match(request.cookies.get(PF_COOKIE, "")):
        response.set_cookie(PF_COOKIE, secrets.token_urlsafe(32), httponly=True, samesite="strict",
                            secure=auth._secure(request), path="/portfolio")
    return response


# ---------- the school portfolio in the account, evidence from the phone, the link (portfolio_share.py) ----------

@app.get("/portfolio/api/state")
async def portfolio_state_get(request: Request):
    user = auth.require_user(request)
    got = await run_in_threadpool(portfolio_share.get_state, user["id"])
    return got or {"state": None, "updated_at": None}


@app.put("/portfolio/api/state")
async def portfolio_state_put(request: Request):
    user = auth.require_user(request)
    body = await _json_body(request)
    try:
        at = await run_in_threadpool(portfolio_share.put_state, user["id"], body.get("state"), body.get("base"))
    except portfolio_share.ShareError as exc:
        if str(exc) == "stale":  # another device added something: the page takes the newer copy
            got = await run_in_threadpool(portfolio_share.get_state, user["id"])
            return JSONResponse({"detail": "stale", **(got or {})}, status_code=409)
        raise HTTPException(400, str(exc))
    return {"ok": True, "updated_at": at}


@app.get("/portfolio/add", response_class=HTMLResponse)
async def portfolio_add_page(request: Request):
    """«أضف شاهدًا»: from the phone, a file straight into one of the eleven elements."""
    user = auth.current_user(request)
    if not user:
        return RedirectResponse("/login?next=/portfolio/add", status_code=303)
    return templates.TemplateResponse(request, "portfolio_add.html", {
        "user": user, "is_admin": auth.is_admin(request), "page": "portfolio",
        "standards": [{"key": k, "title": t, "hints": h} for k, t, _a, h in portfolio_school.STANDARDS],
        "counts": await run_in_threadpool(portfolio_share.counts, user["id"]),
        "image_mb": portfolio_evidence.MAX_BYTES["image"] // (1024 * 1024),
        "pdf_mb": portfolio_evidence.MAX_BYTES["pdf"] // (1024 * 1024)})


@app.post("/portfolio/api/evidence")
async def portfolio_add_evidence(request: Request, file: UploadFile = File(...), key: str = Form(""), title: str = Form("")):
    user = auth.require_user(request)
    if key not in portfolio_school.TITLES:
        raise HTTPException(400, "اختر العنصر.")
    try:
        limit = max(portfolio_evidence.MAX_BYTES.values())
        data = await file.read(limit + 1)
        name, ctype = file.filename or "", file.content_type or ""
    finally:
        await file.close()
    if len(data) > limit:
        raise HTTPException(413, "حجم الملف أكبر من المسموح.")
    owner = portfolio_evidence.Owner.user(user["id"])
    try:
        meta = await run_in_threadpool(portfolio_evidence.store, owner, "evidence", name, ctype, data)
    except PF_UPLOAD_ERRORS as exc:
        raise HTTPException(400, str(exc))
    try:
        n = await run_in_threadpool(portfolio_share.add_evidence, user["id"], key, meta, title)
    except portfolio_share.ShareError as exc:
        await run_in_threadpool(portfolio_evidence.delete, owner, meta["id"])
        raise HTTPException(400, str(exc))
    storage.track("portfolio_upload")
    return {"ok": True, "count": n, "title": portfolio_school.TITLES[key]}


def _pf_share_json(request: Request, sh: dict | None) -> dict | None:
    if not sh:
        return None
    url = f"{str(request.base_url).rstrip('/')}/p/{sh['token']}"
    return {"url": url, "protected": bool(sh["pass_hash"]), "views": sh["views"], "last_view": sh["last_view"],
            "pdf_at": sh["pdf_at"], "pdf_pages": sh["pdf_pages"], "created_at": sh["created_at"],
            "qr": portfolio_share.qr_svg(url)}


def _pf_share_pdf(user: dict) -> None:
    """The PDF the link offers, made from the saved portfolio (not kept in «ملفاتي»)."""
    got = portfolio_share.get_state(user["id"])
    if not got:
        raise portfolio_share.ShareError("ملف الإنجاز فارغ؛ أضف شواهد أولًا.")
    owner = portfolio_evidence.Owner.user(user["id"])
    try:
        outputs, _w = _pf_build(owner, {**got["state"], "bundles": ["pdf"]}, user, [], ["pdf"], keep=False)
    finally:
        tempfiles.release_mupdf()
    pdf = next((o for o in outputs if o["fmt"] == "pdf"), None)
    if not pdf:
        raise portfolio_share.ShareError("تعذّر تجهيز ملف PDF.")
    portfolio_share.save_pdf(user["id"], pdf["content"], pdf.get("pages"))


async def _pf_share_user(request: Request) -> dict:
    user = auth.require_user(request)
    if not await run_in_threadpool(billing.can_use, user["id"], "portfolio"):
        raise HTTPException(402, "مشاركة ملف الإنجاز برابط تحتاج اشتراكًا. التفاصيل في صفحة «الباقات».")
    return user


@app.get("/portfolio/api/share")
async def portfolio_share_get(request: Request):
    user = auth.require_user(request)
    return {"share": _pf_share_json(request, await run_in_threadpool(portfolio_share.share_of, user["id"]))}


@app.post("/portfolio/api/share")
async def portfolio_share_create(request: Request):
    user = await _pf_share_user(request)
    body = await _json_body(request)
    try:
        sh = await run_in_threadpool(portfolio_share.create_share, user["id"], str(body.get("password") or ""))
        await run_in_threadpool(_pf_share_pdf, user)
    except (portfolio_share.ShareError, portfolio.PortfolioError, portfolio_exporters.ExportError) as exc:
        if not isinstance(exc, portfolio_share.ShareError) or "فارغ" in str(exc):
            await run_in_threadpool(portfolio_share.stop_share, user["id"])
        raise HTTPException(400, str(exc))
    await run_in_threadpool(activity.record, request, user["id"], "portfolio_shared", "")
    return {"share": _pf_share_json(request, await run_in_threadpool(portfolio_share.share_of, user["id"]))}


@app.post("/portfolio/api/share/pdf")
async def portfolio_share_refresh(request: Request):
    user = await _pf_share_user(request)
    if not await run_in_threadpool(portfolio_share.share_of, user["id"]):
        raise HTTPException(404, "لا يوجد رابط.")
    try:
        await run_in_threadpool(_pf_share_pdf, user)
    except (portfolio_share.ShareError, portfolio.PortfolioError, portfolio_exporters.ExportError) as exc:
        raise HTTPException(400, str(exc))
    return {"share": _pf_share_json(request, await run_in_threadpool(portfolio_share.share_of, user["id"]))}


@app.post("/portfolio/api/share/password")
async def portfolio_share_password(request: Request):
    user = auth.require_user(request)
    body = await _json_body(request)
    try:
        sh = await run_in_threadpool(portfolio_share.set_password, user["id"], str(body.get("password") or ""))
    except portfolio_share.ShareError as exc:
        raise HTTPException(400, str(exc))
    return {"share": _pf_share_json(request, sh)}


@app.delete("/portfolio/api/share")
async def portfolio_share_stop(request: Request):
    user = auth.require_user(request)
    await run_in_threadpool(portfolio_share.stop_share, user["id"])
    return {"ok": True}


@app.get("/portfolio/api/share/qr.png")
async def portfolio_share_qr(request: Request):
    user = auth.require_user(request)
    sh = await run_in_threadpool(portfolio_share.share_of, user["id"])
    if not sh:
        raise HTTPException(404, "لا يوجد رابط.")
    png = portfolio_share.qr_png(f"{str(request.base_url).rstrip('/')}/p/{sh['token']}")
    return Response(png, media_type="image/png", headers={"Content-Disposition": _attach_header("رمز-ملف-الإنجاز.png"),
                                                          "Cache-Control": "no-store"})


# ---------- مراجعة المدير: the teacher sends the portfolio, the principal or the vice reviews it (portfolio_review.py) ----------

@app.get("/portfolio/api/review")
async def portfolio_review_mine(request: Request):
    user = auth.require_user(request)
    return {"review": await run_in_threadpool(portfolio_review.mine, user["id"], user.get("school_id")),
            "in_school": bool(user.get("school_id"))}


@app.post("/portfolio/api/review")
async def portfolio_review_send(request: Request):
    user = auth.require_user(request)
    try:
        return {"review": await run_in_threadpool(portfolio_review.send, user["id"], user.get("school_id"))}
    except portfolio_review.ReviewError as exc:
        raise HTTPException(400, str(exc))


@app.delete("/portfolio/api/review")
async def portfolio_review_withdraw(request: Request):
    user = auth.require_user(request)
    await run_in_threadpool(portfolio_review.withdraw, user["id"], user.get("school_id"))
    return {"ok": True}


def _reviewer(user: dict | None) -> int | None:
    """The school whose sent portfolios this account reviews (its principal or vice), else None."""
    if not user or user.get("school_role") not in portfolio_review.REVIEWERS:
        return None
    org = billing.org_of(user["id"])
    return org["id"] if org else None


@app.get("/school/portfolios", response_class=HTMLResponse)
@app.get("/school/portfolios/{teacher_id}", response_class=HTMLResponse)
async def school_portfolios_page(request: Request, teacher_id: int | None = None):
    user = auth.current_user(request)
    if not user:
        return login_redirect(request.url.path)
    sid = await run_in_threadpool(_reviewer, user)
    ctx = {"user": user, "is_admin": auth.is_admin(request), "page": "school-portfolios", "allowed": bool(sid),
           "statuses": portfolio_review.STATUSES, "school": await run_in_threadpool(billing.get_school, sid) if sid else None}
    if sid and teacher_id is not None:
        one = await run_in_threadpool(portfolio_review.opened, sid, teacher_id)
        if not one:
            return RedirectResponse("/school/portfolios", status_code=303)
        ctx.update(one=one, v=one["v"], file_base=f"/school/portfolios/{teacher_id}/f", review_edit=True,
                   review_notes=one["review"]["notes"])
    elif sid:
        ctx["rows"] = await run_in_threadpool(portfolio_review.listing, sid)
    response = templates.TemplateResponse(request, "portfolio_review.html", ctx, status_code=200 if sid else 403)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.put("/school/api/portfolios/{teacher_id}")
async def school_portfolio_decide(teacher_id: int, request: Request):
    user = auth.require_user(request)
    sid = await run_in_threadpool(_reviewer, user)
    if not sid:
        raise HTTPException(403, "مراجعة ملفات الإنجاز للمدير أو الوكيل.")
    body = await _json_body(request)
    try:
        review = await run_in_threadpool(portfolio_review.decide, sid, teacher_id, user["id"], str(body.get("status") or ""), body.get("notes"))
    except portfolio_review.ReviewError as exc:
        raise HTTPException(400, str(exc))
    return {"review": review}


@app.get("/school/portfolios/{teacher_id}/f/{fid}")
async def school_portfolio_file(teacher_id: int, fid: str, request: Request):
    user = auth.require_user(request)
    sid = await run_in_threadpool(_reviewer, user)
    meta = await run_in_threadpool(portfolio_review.file_allowed, sid, teacher_id, fid) if sid else None
    path = portfolio_evidence.path_for(portfolio_evidence.Owner.user(teacher_id), fid, meta["ext"]) if meta else None
    if not path:
        raise HTTPException(404, "الملف غير موجود")
    inline = meta["ext"] in ("pdf", "png", "jpg", "jpeg", "webp")
    disp = _attach_header(meta["name"]).replace("attachment", "inline", 1) if inline else _attach_header(meta["name"])
    return FileResponse(path, media_type=portfolio_evidence.MEDIA[meta["ext"]],
                        headers={"Content-Disposition": disp, "Cache-Control": "private, max-age=600"})


PF_SHARE_COOKIE = "pfs"


def _pf_unlocked(request: Request, sh: dict) -> bool:
    if not sh["pass_hash"]:
        return True
    try:
        data = auth._serializer("pf-share").loads(request.cookies.get(PF_SHARE_COOKIE, ""), max_age=12 * 3600)
    except Exception:
        return False
    return data.get("t") == sh["token"] and data.get("fp") == auth._fp(sh["pass_hash"])


def _pf_public(request: Request, sh: dict | None, error: str = "", status: int = 200):
    ctx = {"user": auth.current_user(request), "is_admin": auth.is_admin(request), "page": "share", "error": error,
           "found": bool(sh), "locked": bool(sh) and not _pf_unlocked(request, sh)}
    if sh and not ctx["locked"]:
        ctx.update(owner=sh["full_name"] or sh["username"], organization=sh["organization"], token=sh["token"],
                   pdf=bool(sh["pdf_at"]) and portfolio_share.pdf_path(sh["user_id"]) is not None,
                   pdf_pages=sh["pdf_pages"], pdf_at=sh["pdf_at"], v=portfolio_share.view(sh["user_id"]))
    elif sh:
        ctx.update(token=sh["token"], owner=sh["full_name"] or sh["username"])
    response = templates.TemplateResponse(request, "portfolio_public.html", ctx, status_code=status if sh else 404)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@app.get("/p/{token}", response_class=HTMLResponse)
async def portfolio_public(token: str, request: Request):
    sh = await run_in_threadpool(portfolio_share.find, token)
    if sh and _pf_unlocked(request, sh):
        await run_in_threadpool(portfolio_share.mark_view, sh["user_id"])
    return await run_in_threadpool(_pf_public, request, sh)


@app.post("/p/{token}", response_class=HTMLResponse)
async def portfolio_public_unlock(token: str, request: Request):
    sh = await run_in_threadpool(portfolio_share.find, token)
    if not sh:
        return await run_in_threadpool(_pf_public, request, None)
    form = await request.form()
    if not _form_csrf_ok(request, form):
        return await run_in_threadpool(_pf_public, request, sh, auth.CSRF_MESSAGE, 403)
    account = f"pfshare{sh['user_id']}"
    if auth.locked_out(request, "share", account):
        return await run_in_threadpool(_pf_public, request, sh, "محاولات كثيرة، حاول بعد 5 دقائق.", 429)
    password = str(form.get("password") or "")[:portfolio_share.PASS_MAX]
    ok = bool(password) and bool(sh["pass_hash"]) and await run_in_threadpool(db.verify_secret, password, sh["pass_hash"])
    auth._record(request, "share", ok, account)
    if not ok:
        return await run_in_threadpool(_pf_public, request, sh, "رمز المرور غير صحيح." if password else "اكتب رمز المرور.", 401)
    response = RedirectResponse(f"/p/{token}", status_code=303)
    response.set_cookie(PF_SHARE_COOKIE, auth._serializer("pf-share").dumps({"t": token, "fp": auth._fp(sh["pass_hash"])}),
                        max_age=12 * 3600, httponly=True, samesite="lax", secure=auth._secure(request), path=f"/p/{token}")
    return response


@app.get("/p/{token}/f/{fid}")
async def portfolio_public_file(token: str, fid: str, request: Request):
    sh = await run_in_threadpool(portfolio_share.find, token)
    meta = await run_in_threadpool(portfolio_share.file_allowed, sh["user_id"], fid) if sh and _pf_unlocked(request, sh) else None
    owner = portfolio_evidence.Owner.user(sh["user_id"]) if meta else None
    path = portfolio_evidence.path_for(owner, fid, meta["ext"]) if meta else None
    if not path:
        raise HTTPException(404, "الملف غير موجود")
    inline = meta["ext"] in ("pdf", "png", "jpg", "jpeg", "webp")
    disp = _attach_header(meta["name"]).replace("attachment", "inline", 1) if inline else _attach_header(meta["name"])
    return FileResponse(path, media_type=portfolio_evidence.MEDIA[meta["ext"]],
                        headers={"Content-Disposition": disp, "Cache-Control": "private, max-age=600"})


@app.get("/p/{token}/pdf")
async def portfolio_public_pdf(token: str, request: Request):
    sh = await run_in_threadpool(portfolio_share.find, token)
    path = portfolio_share.pdf_path(sh["user_id"]) if sh and _pf_unlocked(request, sh) else None
    if not path:
        raise HTTPException(404, "الملف غير موجود")
    name = f"ملف-الإنجاز-{(sh['full_name'] or sh['username']).replace(' ', '-')}.pdf"
    return FileResponse(path, media_type="application/pdf",
                        headers={"Content-Disposition": _attach_header(name).replace("attachment", "inline", 1),
                                 "Cache-Control": "private, no-store"})


@app.post("/portfolio/api/files")
async def portfolio_upload(request: Request, file: UploadFile = File(...), role: str = Form("")):
    owner = _pf_owner(request)
    if role not in PF_FILE_ROLES:
        raise HTTPException(400, "نوع الملف المطلوب غير معروف.")
    try:
        limit = max(portfolio_evidence.MAX_BYTES.values())
        data = await file.read(limit + 1)
        name, ctype = file.filename or "", file.content_type or ""
    finally:
        await file.close()
    if len(data) > limit:
        raise HTTPException(413, "حجم الملف أكبر من المسموح.")
    try:
        meta = await run_in_threadpool(portfolio_evidence.store, owner, role, name, ctype, data)
    except PF_UPLOAD_ERRORS as exc:
        raise HTTPException(400, str(exc))
    storage.track("portfolio_upload")
    out = portfolio_evidence.public(meta)
    if role == "personal":  # a first guess of the document's kind from its name; the teacher can change it
        out["category"] = portfolio.guess_category(name)
    if role == "logo":  # the colours the files will take from it
        got = await run_in_threadpool(portfolio_evidence.read, owner, meta["id"])
        out["colors"] = await run_in_threadpool(portfolio_exporters.palette_json, got[1] if got else None)
    return {"ok": True, "file": out}


@app.post("/portfolio/api/files/check")
async def portfolio_files_check(request: Request):
    """Which of the listed files this owner no longer has (the page marks them so they are uploaded again)."""
    owner = _pf_owner(request)
    body = await _json_body(request)
    ids = [i for i in body.get("ids") or [] if isinstance(i, str)][:200] if isinstance(body, dict) else []
    missing = [i for i in ids if not await run_in_threadpool(portfolio_evidence.info, owner, i)]
    return {"missing": missing}


@app.get("/portfolio/api/files/{fid}")
async def portfolio_file(fid: str, request: Request):
    owner = _pf_owner(request)
    meta = await run_in_threadpool(portfolio_evidence.info, owner, fid)
    path = portfolio_evidence.path_for(owner, fid, meta["ext"]) if meta else None
    if not path:  # someone else's id, a made-up one or a removed file: all the same answer
        raise HTTPException(404, "الملف غير موجود")
    return _file_stream(path, meta["name"], portfolio_evidence.MEDIA[meta["ext"]])


@app.delete("/portfolio/api/files/{fid}")
async def portfolio_file_delete(fid: str, request: Request):
    owner = _pf_owner(request)
    if not await run_in_threadpool(portfolio_evidence.delete, owner, fid):
        raise HTTPException(404, "الملف غير موجود")
    return {"ok": True}


@app.post("/portfolio/api/colors")
async def portfolio_colors(request: Request):
    """The colours the files will really use for the picked ones (a pale pick is darkened to stay readable)."""
    body = await _json_body(request)
    if not portfolio_exporters.chosen_colors(body):
        raise HTTPException(400, "اختر لونًا صحيحًا.")
    return portfolio_exporters.palette_json(None, body)


@app.post("/portfolio/api/run/{step}")
async def portfolio_run(step: str, request: Request):
    if step not in portfolio.TOOL_OF:
        raise HTTPException(404, "خطوة غير معروفة")
    _pf_tool_ready(step)
    owner = _pf_owner(request)
    body = await _json_body(request)
    try:
        out = await run_in_threadpool(portfolio.run_step, step, owner, body)
    except (portfolio.PortfolioError, AnalysisError, ValueError) as exc:
        raise HTTPException(400, str(exc))
    storage.track(f"portfolio_{step}")
    return out


@app.post("/portfolio/api/demo")
async def portfolio_demo(request: Request):
    owner = _pf_owner(request)
    try:
        state = await run_in_threadpool(portfolio.demo, owner)
    except PF_UPLOAD_ERRORS as exc:
        raise HTTPException(400, str(exc))
    storage.track("portfolio_demo")
    return {"state": state}


def _pf_build(owner, state, user, wanted, bundles, keep=True):
    profile = {"full_name": user.get("full_name") or "", "organization": user.get("organization") or ""} if user else None
    if user:  # one account, one teacher: the cover carries the account's own name, whatever the page sent
        if not profile["full_name"]:
            raise portfolio.PortfolioError("اكتب اسمك الكامل في «الملف الشخصي» أولًا؛ يظهر على غلاف ملف الإنجاز.")
        cover = state.get("cover") if isinstance(state.get("cover"), dict) else {}
        state = {**state, "cover": {**cover, "name": profile["full_name"]}}
    logo = portfolio.chosen_logo(state, owner) or _profile_logo(user)  # a logo chosen for this file, else the profile's
    outputs = portfolio_exporters.build(state, logo, profile, wanted, bundles, owner)
    warnings = []
    gone = portfolio.missing_personal(state.get("personal"), owner)
    if gone:
        warnings.append("لم يُضمَّن في الملف: " + "، ".join(f"«{g}»" for g in gone) +
                        "؛ لم يعد موجودًا على الخادم. ارفعه مرة أخرى في الخطوة 1 ثم ولّد الملف من جديد.")
    gone_files = portfolio_school.missing(state, owner) if portfolio_school.is_school(state) else portfolio.missing_files(state, owner)
    for step, titles in gone_files:
        warnings.append("لم يُضمَّن في الملف: " + "، ".join(f"«{g}»" for g in titles[:8]) +
                        (f" و{len(titles) - 8} غيرها" if len(titles) > 8 else "") +
                        f"؛ لم يعد موجودًا على الخادم. ارفعه مرة أخرى في {step} ثم ولّد الملف من جديد.")
    for o in outputs:
        o["saved"] = None
        if keep and user and o["fmt"] in user_files.SAVED_FORMATS:  # each PDF also goes to «ملفاتي»
            try:
                rec = user_files.save(user, "portfolio_builder", "ملف الإنجاز", o["fmt"], o["name"], o["content"],
                                      {"title": o["title"]})
                o["saved"] = rec["id"] if rec else None
            except user_files.FileError as exc:
                if str(exc) not in warnings:
                    warnings.append(str(exc))
    return outputs, warnings


@app.post("/portfolio/api/build")
async def portfolio_build(request: Request):
    user = auth.current_user(request)
    owner = _pf_owner(request, user)
    body = await _json_body(request)
    state = body.get("state")
    if not isinstance(state, dict):
        raise HTTPException(400, "طلب غير صالح")
    wanted, bundles = [[str(x)[:20] for x in body.get(k)] if isinstance(body.get(k), list) else []
                       for k in ("outputs", "bundles")]
    try:
        outputs, warnings = await run_in_threadpool(_pf_build, owner, state, user, wanted, bundles)
        token = await run_in_threadpool(portfolio.save_build, owner, outputs)
    except (portfolio_exporters.ExportError, portfolio.PortfolioError, AnalysisError, LayoutError) as exc:
        raise HTTPException(400, str(exc) if not isinstance(exc, LayoutError) else
                            "تعذّر ترتيب محتوى طويل جدًا في صفحة واحدة؛ اختصر النصوص الطويلة ثم أعد التوليد.")
    finally:
        tempfiles.release_mupdf()
    storage.track("portfolio_build")
    return {"token": token, "warnings": warnings, "guest": not user,
            "outputs": [{k: o[k] for k in ("key", "name", "fmt", "pages", "size", "size_text", "title", "saved")}
                        for o in outputs]}


@app.get("/portfolio/api/build/{token}/{key}")
async def portfolio_build_file(token: str, key: str, request: Request):
    user = auth.current_user(request)
    owner = _pf_owner(request, user)
    if not await run_in_threadpool(billing.can_use, user["id"] if user else None, "portfolio"):
        raise HTTPException(402, "تنزيل ملف الإنجاز النهائي يحتاج اشتراكًا؛ المعاينة متاحة. التفاصيل في صفحة «الباقات».")
    got = await run_in_threadpool(portfolio.build_output, owner, token, key)
    if not got:
        raise HTTPException(404, "انتهت صلاحية الملف أو سبق تنزيله؛ أعد التوليد.")
    out, path = got
    # visitors keep nothing: the file is removed as soon as it has been sent
    return _file_stream(path, out["name"], portfolio_exporters.MEDIA[out["fmt"]], cleanup=None if user else path)


@app.get("/portfolio/api/build/{token}/{key}/preview")
async def portfolio_build_preview(token: str, key: str, request: Request):
    owner = _pf_owner(request)
    got = await run_in_threadpool(portfolio.build_output, owner, token, key)
    if not got or got[0]["fmt"] != "pdf":
        raise HTTPException(404, "انتهت صلاحية الملف أو سبق تنزيله؛ أعد التوليد.")
    out, path = got
    data = await run_in_threadpool(lambda: previews.render(path, "pdf", **_preview_args(request)))
    data["filename"] = out["name"]
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000)
