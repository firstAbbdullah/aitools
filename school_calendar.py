"""التقويم الدراسي: the official Saudi school year (terms, holidays, exams), kept by the admin in one setting so a change by
the ministry is one edit for everyone, and each teacher's own days on top (a holiday for rain, a test). Used to show the
term's week and the next holiday, to skip the holidays in «توزيع المنهج», in the attendance report and in the
timetable bar."""
import json
import re
import secrets
from datetime import date, timedelta

import db
from classes import ClassError, text

SETTING = "school_calendar"
OWN_TOOL = "school_calendar_own"
KINDS = {"holiday": "إجازة", "exam": "اختبارات", "other": "مناسبة"}
MAX_TERMS = 4
MAX_EVENTS = 60
MAX_OWN = 60
MAX_SPAN_DAYS = 120
# 1448هـ (2026–2027): two terms. From the ministry's calendar as published; the admin corrects it in «لوحة الإدارة».
DEFAULT = {
    "year": "1448هـ (2026–2027م)",
    "terms": [{"name": "الفصل الدراسي الأول", "start": "2026-08-23", "end": "2027-01-07"},
              {"name": "الفصل الدراسي الثاني", "start": "2027-01-17", "end": "2027-06-24"}],
    "events": [
        {"title": "إجازة اليوم الوطني", "start": "2026-09-23", "end": "2026-09-24", "kind": "holiday"},
        {"title": "إجازة الخريف", "start": "2026-11-19", "end": "2026-11-28", "kind": "holiday"},
        {"title": "اختبارات نهاية الفصل الأول", "start": "2027-01-03", "end": "2027-01-07", "kind": "exam"},
        {"title": "إجازة منتصف العام", "start": "2027-01-08", "end": "2027-01-16", "kind": "holiday"},
        {"title": "إجازة يوم التأسيس", "start": "2027-02-21", "end": "2027-02-22", "kind": "holiday"},
        {"title": "إجازة عيد الفطر", "start": "2027-02-26", "end": "2027-03-13", "kind": "holiday"},
        {"title": "إجازة عيد الأضحى", "start": "2027-05-07", "end": "2027-05-22", "kind": "holiday"},
    ],
}


def _day(v) -> str:
    v = str(v or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        raise ClassError("تاريخ غير صحيح.")
    try:
        d = date.fromisoformat(v)
    except ValueError:
        raise ClassError("تاريخ غير صحيح.")
    if not 2000 <= d.year <= 2100:
        raise ClassError("تاريخ خارج النطاق.")
    return v


def _range(item: dict) -> tuple[str, str]:
    a = _day(item.get("start"))
    b = _day(item.get("end") or a)
    if b < a:
        a, b = b, a
    if (date.fromisoformat(b) - date.fromisoformat(a)).days > MAX_SPAN_DAYS * 2:
        raise ClassError("المدة أطول من المسموح.")
    return a, b


def _event(e, strict: bool, own: bool = False) -> dict | None:
    if not isinstance(e, dict):
        return None
    title = text(e.get("title"), 80)
    try:
        if not title:
            raise ClassError("اكتب اسم المناسبة.")
        a, b = _range(e)
    except ClassError:
        if strict:
            raise
        return None
    out = {"title": title, "start": a, "end": b, "kind": e.get("kind") if e.get("kind") in KINDS else "holiday"}
    if own:
        out["id"] = e["id"] if isinstance(e.get("id"), str) and re.fullmatch(r"[a-f0-9]{8,16}", e["id"]) else secrets.token_hex(5)
    return out


def clean(data, strict: bool = False) -> dict:
    data = data if isinstance(data, dict) else {}
    terms = []
    for t in (data.get("terms") if isinstance(data.get("terms"), list) else [])[:MAX_TERMS]:
        if not isinstance(t, dict):
            continue
        try:
            name = text(t.get("name"), 60) or f"الفصل {len(terms) + 1}"
            a, b = _range(t)
        except ClassError:
            if strict:
                raise ClassError(f"تواريخ «{text(t.get('name'), 60) or 'الفصل'}» غير صحيحة.")
            continue
        terms.append({"name": name, "start": a, "end": b})
    events = [e for e in (_event(x, strict) for x in (data.get("events") if isinstance(data.get("events"), list) else [])[:MAX_EVENTS]) if e]
    terms.sort(key=lambda t: t["start"])
    events.sort(key=lambda e: e["start"])
    return {"year": text(data.get("year"), 60), "terms": terms, "events": events}


def official() -> dict:
    raw = db.get_setting(SETTING)
    if raw:
        try:
            return clean(json.loads(raw))
        except ValueError:
            pass
    return clean(DEFAULT)


SYSTEMS = {"semester": "نظام فصلي (فصلان)", "quarter": "نظام ربعي (أربعة أرباع)", "other": "نظام آخر"}


def calendar_for(uid: int | None) -> dict:
    """The year an account works by: an institute's own (set by its manager), or the official school year."""
    if uid:
        import billing
        org = billing.org_of(uid)
        if org and org.get("kind") == "institute":
            return institute(org["id"])
    return official()


def institute(sid: int) -> dict:
    import billing
    raw = billing.org_calendar(sid)
    try:
        cal = clean(json.loads(raw)) if raw else None
        system = json.loads(raw).get("system") if raw else None
    except ValueError:
        cal, system = None, None
    cal = cal or {"year": "", "terms": [], "events": []}
    cal["system"] = system if system in SYSTEMS else "semester"
    cal["institute"] = True
    return cal


# a ready year for an institute: (weeks of training, weeks of break after it) per term
_PLANS = {"semester": ((18, 2), (18, 0)), "quarter": ((11, 1), (11, 1), (11, 1), (11, 0))}
_TERM_NAMES = {"semester": ("الفصل التدريبي الأول", "الفصل التدريبي الثاني"),
               "quarter": ("الربع الأول", "الربع الثاني", "الربع الثالث", "الربع الرابع")}
_PUBLIC = re.compile(r"اليوم الوطني|يوم التأسيس|عيد")


def template(system: str, start: str) -> dict:
    """A ready year from its first day: two semesters of 18 weeks, or four quarters of 11 weeks with a week's break
    between them; terms start on a Sunday, and the public holidays of the official year that fall in it are kept."""
    if system not in _PLANS:
        raise ClassError("اختر النظام: فصلي أو ربعي.")
    day = _sunday(date.fromisoformat(_day(start)))
    terms, events = [], []
    for name, (weeks, rest) in zip(_TERM_NAMES[system], _PLANS[system]):
        end = day + timedelta(weeks=weeks) - timedelta(days=3)  # the term ends on a Thursday
        terms.append({"name": name, "start": day.isoformat(), "end": end.isoformat()})
        if rest:
            b = end + timedelta(days=1)
            events.append({"title": f"إجازة بعد {name}", "start": b.isoformat(),
                           "end": (b + timedelta(weeks=rest) - timedelta(days=1)).isoformat(), "kind": "holiday"})
        day = end + timedelta(days=3) + timedelta(weeks=rest)
    first, last = terms[0]["start"], terms[-1]["end"]
    for e in official().get("events") or []:
        if _PUBLIC.search(e.get("title") or "") and e["end"] >= first and e["start"] <= last:
            events.append({"title": e["title"], "start": e["start"], "end": e["end"], "kind": "holiday"})
    events.sort(key=lambda e: e["start"])
    a, b = date.fromisoformat(first), date.fromisoformat(last)
    year = f"{a.year}–{b.year}م" if a.year != b.year else f"{a.year}م"
    return {"year": year, "system": system, "terms": terms, "events": events}


def set_institute(sid: int, data) -> dict:
    import billing
    cal = clean(data, strict=True)
    if not cal["terms"]:
        raise ClassError("أضف فصلًا تدريبيًا واحدًا على الأقل بتاريخ بدايته ونهايته.")
    cal["system"] = data.get("system") if isinstance(data, dict) and data.get("system") in SYSTEMS else "semester"
    billing.set_org_calendar(sid, json.dumps(cal, ensure_ascii=False))
    return institute(sid)


def set_official(data) -> dict:
    cal = clean(data, strict=True)
    if not cal["terms"]:
        raise ClassError("أضف فصلًا دراسيًا واحدًا على الأقل.")
    db.set_setting(SETTING, json.dumps(cal, ensure_ascii=False))
    return cal


def reset_official() -> dict:
    db.set_setting(SETTING, json.dumps(clean(DEFAULT), ensure_ascii=False))
    return official()


def own(uid: int) -> list[dict]:
    saved = db.get_tool_data(uid, OWN_TOOL)
    items = saved["data"] if saved and isinstance(saved["data"], list) else []
    return sorted([e for e in (_event(x, False, True) for x in items[:MAX_OWN]) if e], key=lambda e: e["start"])


def add_own(uid: int, item) -> dict:
    items = own(uid)
    if len(items) >= MAX_OWN:
        raise ClassError(f"وصلت إلى الحد ({MAX_OWN} يومًا خاصًا)؛ احذف القديم.")
    e = _event(item, True, True)
    e["id"] = secrets.token_hex(5)
    db.set_tool_data(uid, OWN_TOOL, items + [e])
    return e


def delete_own(uid: int, eid: str) -> bool:
    items = own(uid)
    left = [e for e in items if e["id"] != eid]
    if len(left) == len(items):
        return False
    db.set_tool_data(uid, OWN_TOOL, left)
    return True


def _days(a: str, b: str):
    d, end = date.fromisoformat(a), date.fromisoformat(b)
    while d <= end:
        yield d
        d += timedelta(days=1)


def off_days(uid: int | None = None, cal: dict | None = None) -> dict[str, str]:
    """Every holiday day (official, and the teacher's own) → its name."""
    cal = cal or calendar_for(uid)
    out = {}
    for e in cal["events"] + (own(uid) if uid else []):
        if e["kind"] == "holiday":
            for d in _days(e["start"], e["end"]):
                out.setdefault(d.isoformat(), e["title"])
    return out


def holidays(uid: int | None = None, cal: dict | None = None) -> list[list[str]]:
    """The holiday ranges [[start, end, title]], for the pages to check a day without the whole list of days."""
    cal = cal or calendar_for(uid)
    return [[e["start"], e["end"], e["title"]] for e in cal["events"] + (own(uid) if uid else []) if e["kind"] == "holiday"]


def _sunday(d: date) -> date:
    return d - timedelta(days=(d.weekday() + 1) % 7)


def school_weeks(term: dict, off: dict[str, str]) -> list[str]:
    """The Sundays of the term's weeks that have at least one school day (Sunday to Thursday, not a holiday)."""
    out, s = [], _sunday(date.fromisoformat(term["start"]))
    end = date.fromisoformat(term["end"])
    while s <= end:
        days = [s + timedelta(days=k) for k in range(5)]
        if any(date.fromisoformat(term["start"]) <= d <= end and d.isoformat() not in off for d in days):
            out.append(s.isoformat())
        s += timedelta(days=7)
    return out


def summary(uid: int | None, today: date | None = None) -> dict:
    """What the page shows: the year, every term with its school weeks, all events, and where today falls."""
    today = today or date.today()
    cal = calendar_for(uid)
    mine = own(uid) if uid else []
    off = off_days(uid, cal)
    terms = [{**t, "weeks": school_weeks(t, off)} for t in cal["terms"]]
    now = {"day": today.isoformat(), "off": off.get(today.isoformat(), "")}
    for t in terms:
        if t["start"] <= now["day"] <= t["end"]:
            now["term"] = t["name"]
            sun = _sunday(today).isoformat()
            if sun in t["weeks"]:
                now["week"] = t["weeks"].index(sun) + 1
                now["weeks"] = len(t["weeks"])
    nxt = next((e for e in sorted(cal["events"] + mine, key=lambda e: e["start"]) if e["kind"] == "holiday" and e["start"] > now["day"]), None)
    if nxt:
        now["next_holiday"] = {"title": nxt["title"], "start": nxt["start"], "in_days": (date.fromisoformat(nxt["start"]) - today).days}
    return {"year": cal["year"], "terms": terms, "events": cal["events"], "own": mine, "now": now,
            "holidays": holidays(uid, cal), "kinds": KINDS, "institute": bool(cal.get("institute")),
            "system": SYSTEMS.get(cal.get("system"), "") if cal.get("institute") else ""}
