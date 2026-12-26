"""جدول حصصي: the teacher's week (Sunday to Thursday) and the times of the periods, each period a grade of theirs and a
subject. The site shows the period now and the next one in a bar on every page, and the browser can tell them a few
minutes before a period starts while the site is open."""
import re

from classes import text

TOOL_ID = "classes_timetable"
DAYS = ["الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس"]
MAX_PERIODS = 10
NOTIFY = (0, 3, 5, 10, 15)
_TIME = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
# a common Saudi school day: seven periods of 45 minutes from 6:45, a break after the third
DEFAULT_PERIODS = [("06:45", "07:30"), ("07:30", "08:15"), ("08:15", "09:00"), ("09:25", "10:10"),
                   ("10:10", "10:55"), ("10:55", "11:40"), ("11:40", "12:25")]


def _mins(t: str) -> int:
    return int(t[:2]) * 60 + int(t[3:])


def clean(data, grade_ids: set[int]) -> dict:
    data = data if isinstance(data, dict) else {}
    periods = []
    raw = data.get("periods") if isinstance(data.get("periods"), list) else [{"start": a, "end": b} for a, b in DEFAULT_PERIODS]
    for p in raw[:MAX_PERIODS]:
        if not isinstance(p, dict):
            continue
        a, b = str(p.get("start") or ""), str(p.get("end") or "")
        if _TIME.fullmatch(a) and _TIME.fullmatch(b) and _mins(b) > _mins(a):
            periods.append({"start": a, "end": b})
    cells = {}
    got = data.get("cells") if isinstance(data.get("cells"), dict) else {}
    for key, c in got.items():
        m = re.fullmatch(r"(\d)-(\d{1,2})", str(key))
        if not m or not isinstance(c, dict) or int(m[1]) >= len(DAYS) or int(m[2]) >= len(periods):
            continue
        try:
            gid = int(c.get("grade"))
        except (TypeError, ValueError):
            continue
        if gid in grade_ids:
            cells[key] = {"grade": gid, "subject": text(c.get("subject"), 40)}
            if text(c.get("room"), 30):
                cells[key]["room"] = text(c.get("room"), 30)
    try:
        notify = int(data.get("notify", 5))
    except (TypeError, ValueError):
        notify = 5
    out = {"periods": periods, "cells": cells, "notify": notify if notify in NOTIFY else 5, "bar": data.get("bar") is not False}
    sent = data.get("sent")  # the week the vice or the training supervisor sent (org_timetable.py)
    if isinstance(sent, dict) and sent.get("at"):
        out["sent"] = {"by": text(sent.get("by"), 80), "at": text(sent.get("at"), 40)}
    return out
