"""The account activity log: what happened, when, and from roughly where (masked address, browser and system).
Never records passwords, tokens, link addresses or file contents; details are short, plain descriptions."""
import ipaddress
import re

import db

# event -> (label shown to the user, tone: "" normal, "warn" worth a look, "good" a protective change)
EVENTS = {
    "register": ("إنشاء الحساب", ""),
    "login": ("تسجيل الدخول", ""),
    "login_failed": ("محاولة دخول بكلمة مرور خاطئة", "warn"),
    "logout": ("تسجيل الخروج", ""),
    "device_evicted": ("خروج تلقائي من جهاز قديم: فُتح الحساب على جهاز جديد", "warn"),
    "devices_signed_out": ("تسجيل الخروج من الأجهزة الأخرى", "good"),
    "password_changed": ("تغيير كلمة المرور", "good"),
    "password_failed": ("محاولة تغيير كلمة المرور بكلمة حالية خاطئة", "warn"),
    "password_reset": ("أعاد المشرف تعيين كلمة المرور", "warn"),
    "account_status": ("غيّر المشرف حالة الحساب", "warn"),
    "password_recovered": ("تعيين كلمة مرور جديدة برمز الاسترداد", "warn"),
    "password_request": ("طلب استعادة كلمة المرور من الإدارة", "warn"),
    "recovery_code": ("إنشاء رمز استرداد جديد", "good"),
    "deletion_requested": ("طلب حذف الحساب والبيانات", "warn"),
    "deletion_cancelled": ("إلغاء طلب حذف الحساب", ""),
    "profile_updated": ("تحديث الاسم أو الجهة", ""),
    "plan_activated": ("تفعيل اشتراك برمز", "good"),
    "school_joined": ("الانضمام إلى مدرسة", ""),
    "school_left": ("الخروج من مدرسة", ""),
    "file_deleted": ("حذف ملف", ""),
    "files_cleanup": ("تنظيف الملفات القديمة", ""),
    "account_export": ("تحميل أرشيف الحساب", ""),
    "share_created": ("إنشاء رابط مشاركة", ""),
    "share_revoked": ("تعطيل رابط مشاركة", "good"),
    "share_downloaded": ("تنزيل ملف عبر رابط مشاركة", ""),
    "share_password_failed": ("رمز مرور خاطئ على رابط مشاركة", "warn"),
    "portfolio_shared": ("إنشاء رابط ملف الإنجاز", ""),
}
# the filter chips in the profile page
GROUPS = {
    "access": ("register", "login", "login_failed", "logout", "device_evicted", "devices_signed_out"),
    "security": ("password_changed", "password_failed", "password_reset", "account_status", "password_recovered",
                 "password_request", "recovery_code", "deletion_requested", "deletion_cancelled"),
    "files": ("file_deleted", "files_cleanup", "account_export", "profile_updated", "plan_activated", "school_joined", "school_left"),
    "shares": ("share_created", "share_revoked", "share_downloaded", "share_password_failed", "portfolio_shared"),
}
_CTRL = re.compile(r"[\x00-\x1f\x7f\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def mask_ip(raw: str) -> str:
    """Enough to recognise a network, not to identify a person: 203.0.113.x / 2001:db8:1:x."""
    try:
        ip = ipaddress.ip_address((raw or "").strip())
    except ValueError:
        return ""
    if ip.is_loopback:
        return "هذا الجهاز (محلي)"
    if ip.version == 4:
        return ".".join(str(ip).split(".")[:3]) + ".x"
    return ":".join(ip.exploded.split(":")[:3]) + ":x"


def device(agent: str) -> str:
    """A short "browser · system" from the User-Agent (no version numbers, nothing unique)."""
    ua = agent or ""
    browser = next((name for key, name in (("Edg/", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"),
                                           ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari"))
                    if key in ua), "")
    system = next((name for key, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                                          ("Windows", "Windows"), ("Mac OS X", "macOS"), ("Linux", "Linux"))
                   if key in ua), "")
    if not (browser or system):
        return "برنامج آخر" if ua else ""
    return " · ".join(x for x in (browser, system) if x)


def clean(text) -> str:
    return _CTRL.sub("", str(text or "")).strip()[:300]


def record(request, uid: int | None, event: str, detail: str = "") -> None:
    if not uid or event not in EVENTS:
        return
    ip = request.client.host if request is not None and request.client else ""
    agent = request.headers.get("user-agent", "") if request is not None else ""
    db.audit(uid, event, clean(detail), mask_ip(ip), device(agent))


def listing(uid: int, before: int | None = None, limit: int = 30, group: str = "") -> dict:
    rows = db.list_audit(uid, before, limit + 1, GROUPS.get(group, ()))
    more = len(rows) > limit
    items = [{"id": r["id"], "event": r["event"], "label": EVENTS.get(r["event"], (r["event"], ""))[0],
              "tone": EVENTS.get(r["event"], ("", ""))[1], "detail": r["detail"], "ip": r["ip"], "device": r["agent"],
              "at": r["created_at"]} for r in rows[:limit]]
    return {"items": items, "more": more}


def cleanup_text(removed: dict | None, auto: bool = False) -> str:
    r = removed or {}
    text = f"{r.get('files', 0)} ملف و{r.get('drafts', 0)} مسودة"
    return text + (" — تلقائيًا" if auto else "")
