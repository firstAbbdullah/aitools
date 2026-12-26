"""جداول المعلمين/المدربين: the school's vice or the institute's training supervisor (and the manager) sets each member's
week, with the rooms (قاعة 1، قاعة 2… as many as they add), and sends it: it lands in the member's own «جدول حصصي»,
which the member can still change. Kept with the school (column ``timetable`` of ``schools``) as JSON:
{"rooms": [...], "periods": [...], "members": {"<uid>": {"cells": {"d-p": {course, subject, room}}, "sent_at": iso}}}."""
import json
import re

import billing
import db
import question_bank
import timetable
from classes import ClassError, text

MAX_ROOMS = 80
ROOM_LEN = 30
COURSE_LEN = 60
EDITORS = ("principal", "vice")  # المدير، والوكيل أو مشرف التدريب
_KEY = re.compile(r"(\d)-(\d{1,2})")


def _load(sid: int) -> dict:
    with db.connect() as conn:
        row = conn.execute("SELECT timetable FROM schools WHERE id=?", (sid,)).fetchone()
    try:
        data = json.loads(row["timetable"]) if row and row["timetable"] else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def _store(sid: int, data: dict) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE schools SET timetable=? WHERE id=?", (json.dumps(data, ensure_ascii=False), sid))


def clean_rooms(raw) -> list[str]:
    out = []
    for r in raw if isinstance(raw, list) else []:
        name = text(r, ROOM_LEN)
        if name and name not in out:
            out.append(name)
    return out[:MAX_ROOMS]


def _periods(data: dict) -> list[dict]:
    return timetable.clean({"periods": data.get("periods")} if isinstance(data.get("periods"), list) else {}, set())["periods"]


def _cells(raw, n_periods: int, rooms: list[str]) -> dict:
    out = {}
    for key, c in (raw.items() if isinstance(raw, dict) else []):
        m = _KEY.fullmatch(str(key))
        if not m or not isinstance(c, dict) or int(m[1]) >= len(timetable.DAYS) or int(m[2]) >= n_periods:
            continue
        course = text(c.get("course"), COURSE_LEN)
        if not course:
            continue
        room = text(c.get("room"), ROOM_LEN)
        out[key] = {"course": course, "subject": text(c.get("subject"), 40), "room": room if room in rooms else ""}
    return out


def state(sid: int) -> dict:
    """Everything the editor needs: rooms, period times, each member's week and the room bookings."""
    data = _load(sid)
    rooms = clean_rooms(data.get("rooms"))
    periods = _periods(data)
    school = billing.get_school(sid)
    ids = {str(m["id"]) for m in school["members"]}
    members = {}
    for uid, m in (data.get("members") or {}).items():
        if uid in ids and isinstance(m, dict):
            members[uid] = {"cells": _cells(m.get("cells"), len(periods), rooms), "sent_at": m.get("sent_at") or ""}
    return {"rooms": rooms, "periods": periods, "members": members, "days": timetable.DAYS, "max_periods": timetable.MAX_PERIODS,
            "max_rooms": MAX_ROOMS, "people": [{"id": m["id"], "name": m["full_name"] or m["username"], "role": m["role_name"]}
                                                for m in school["members"]]}


def set_setup(sid: int, rooms=None, periods=None) -> dict:
    data = _load(sid)
    if rooms is not None:
        data["rooms"] = clean_rooms(rooms)
    if periods is not None:
        got = timetable.clean({"periods": periods}, set())["periods"]
        if not got:
            raise ClassError("أضف وقت حصة واحدة على الأقل.")
        data["periods"] = got
    _store(sid, data)
    return state(sid)


def conflicts(st: dict, member_id: int, cells: dict) -> list[dict]:
    """Rooms that another member already has at the same day and period."""
    names = {str(p["id"]): p["name"] for p in st["people"]}
    out = []
    for key, c in cells.items():
        if not c["room"]:
            continue
        for uid, m in st["members"].items():
            if uid != str(member_id) and (m["cells"].get(key) or {}).get("room") == c["room"]:
                d, p = map(int, key.split("-"))
                out.append({"key": key, "room": c["room"], "with": names.get(uid, ""), "day": timetable.DAYS[d], "period": p + 1})
    return out


def send(sid: int, member_id: int, raw_cells, by: str) -> dict:
    """Keep the member's week with the school and write it into their own «جدول حصصي»: the period times of the school,
    each course matched to the member's course of that name (made for them when they have none)."""
    st = state(sid)
    if str(member_id) not in {str(p["id"]) for p in st["people"]}:
        raise ClassError("هذا الحساب ليس من الأعضاء.")
    cells = _cells(raw_cells, len(st["periods"]), st["rooms"])
    data = _load(sid)
    now = db._now()
    data.setdefault("members", {})[str(member_id)] = {"cells": cells, "sent_at": now}
    _store(sid, data)
    # the member's own timetable
    grades = {g["name"]: g for g in db.bank_tree(member_id)}
    made, skipped, mine, subjects = [], [], {}, []
    for key, c in cells.items():
        g = grades.get(c["course"])
        if g and g["archived"]:
            skipped.append(c["course"]); continue
        if not g:
            try:
                g = dict(db.add_grade(member_id, c["course"], question_bank.MAX_GRADES), archived=None)
            except ValueError:
                skipped.append(c["course"]); continue
            grades[c["course"]] = g
            made.append(c["course"])
        mine[key] = {"grade": g["id"], "subject": c["subject"], "room": c["room"]}
        # the subjects the supervisor (or the vice) set are made in the member's course too, for its question bank
        sub = (c.get("subject") or "").strip()
        if sub and sub not in {x["name"] for x in g.get("subjects") or []}:
            try:
                if db.add_subject(member_id, g["id"], sub[:question_bank.MAX_NAME], question_bank.empty(),
                                  question_bank.MAX_SUBJECTS, question_bank.MAX_ALL_SUBJECTS):
                    subjects.append(f"{sub} ({c['course']})")
            except ValueError:  # already there, or the course is full
                pass
            g.setdefault("subjects", []).append({"name": sub})
    saved = db.get_tool_data(member_id, timetable.TOOL_ID)
    old = saved["data"] if saved and isinstance(saved["data"], dict) else {}
    tt = timetable.clean(dict(old, periods=st["periods"], cells=mine, sent={"by": text(by, 80), "at": now}),
                         {g["id"] for g in grades.values() if not g["archived"]})
    db.set_tool_data(member_id, timetable.TOOL_ID, tt)
    st = state(sid)
    return {"state": st, "made": sorted(set(made)), "subjects": subjects, "skipped": sorted(set(skipped)),
            "conflicts": conflicts(st, member_id, cells)}
