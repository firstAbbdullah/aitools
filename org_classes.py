"""الشعب والصفوف: the institute's training supervisor or the school's vice (and the manager) prepares each section —
its diploma and level (institutes), its name, its students and its subjects, each subject with the member who
teaches it — and sends it. Each member gets the section in their own «صفوفي» with its students and their own
subjects; they can still change and add to it, and a later send only adds what is new (nothing of theirs is removed).
Kept with the school (column ``sections`` of ``schools``) as JSON: {"sections": [{id, diploma, level, name,
students: [name], subjects: [{name, member}], sent_at}]}."""
import json
import secrets

import billing
import classes
import db
import question_bank
from classes import ClassError, text

MAX_SECTIONS = 300
MAX_SUBJECTS = 20
PLACE_LEN = 60


def _load(sid: int) -> dict:
    with db.connect() as conn:
        row = conn.execute("SELECT sections FROM schools WHERE id=?", (sid,)).fetchone()
    try:
        data = json.loads(row["sections"]) if row and row["sections"] else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def _store(sid: int, data: dict) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE schools SET sections=? WHERE id=?", (json.dumps(data, ensure_ascii=False), sid))


def _members(sid: int) -> dict:
    school = billing.get_school(sid) or {"members": []}
    return {m["id"]: m for m in school["members"]}


def clean(raw, members: dict, institute: bool) -> dict:
    """One section as the editor sent it: names trimmed, the same student once, subjects of known members."""
    raw = raw if isinstance(raw, dict) else {}
    name = text(raw.get("name"), question_bank.MAX_NAME)
    if not name:
        raise ClassError("اكتب اسم الشعبة." if institute else "اكتب اسم الصف.")
    diploma = text(raw.get("diploma"), PLACE_LEN) if institute else ""
    level = text(raw.get("level"), PLACE_LEN) if diploma else ""
    students = [s["name"] for s in classes.students([{"name": n} for n in (raw.get("students") or [])
                                                     if isinstance(n, str)][:classes.MAX_STUDENTS * 2])]
    subjects, seen = [], set()
    for s in raw.get("subjects") if isinstance(raw.get("subjects"), list) else []:
        if not isinstance(s, dict):
            continue
        sub = text(s.get("name"), 40)
        try:
            member = int(s.get("member") or 0)
        except (TypeError, ValueError):
            member = 0
        if not sub or (sub, member) in seen:
            continue
        seen.add((sub, member))
        subjects.append({"name": sub, "member": member if member in members else 0})
    if len(subjects) > MAX_SUBJECTS:
        raise ClassError(f"الحد {MAX_SUBJECTS} مادة في الشعبة الواحدة.")
    return {"diploma": diploma, "level": level, "name": name, "students": students, "subjects": subjects}


def state(sid: int) -> dict:
    data, members = _load(sid), _members(sid)
    out = []
    for s in data.get("sections") or []:
        if isinstance(s, dict) and s.get("id"):
            s = dict(s, subjects=[dict(x, member=x["member"] if x.get("member") in members else 0) for x in s.get("subjects") or []])
            out.append(s)
    return {"sections": out, "people": [{"id": m["id"], "name": m.get("full_name") or m["username"], "role": m["role"]}
                                        for m in members.values()]}


def save(sid: int, sec_id: str | None, raw, institute: bool) -> dict:
    data, members = _load(sid), _members(sid)
    sections = [s for s in data.get("sections") or [] if isinstance(s, dict) and s.get("id")]
    sec = clean(raw, members, institute)
    old = next((s for s in sections if s["id"] == sec_id), None) if sec_id else None
    if any(s["name"] == sec["name"] and s.get("diploma", "") == sec["diploma"] and s.get("level", "") == sec["level"]
           and s is not old for s in sections):
        raise ClassError("فيه شعبة بنفس الاسم والمكان." if institute else "فيه صف بنفس الاسم.")
    if old:
        old.update(sec)
    else:
        if len(sections) >= MAX_SECTIONS:
            raise ClassError(f"الحد {MAX_SECTIONS} شعبة.")
        old = dict(sec, id=secrets.token_hex(4), sent_at="")
        sections.append(old)
    data["sections"] = sections
    _store(sid, data)
    return old


def delete(sid: int, sec_id: str) -> bool:
    """Only the prepared copy goes; what was sent stays with the members."""
    data = _load(sid)
    before = data.get("sections") or []
    data["sections"] = [s for s in before if not (isinstance(s, dict) and s.get("id") == sec_id)]
    _store(sid, data)
    return len(data["sections"]) < len(before)


def send(sid: int, sec_id: str, by: str) -> dict:
    """Each member of the section's subjects gets it: the course (made, or placed under its diploma and level when it
    had none), the students they lack added to its roster, and their own subjects in its question bank."""
    data, members = _load(sid), _members(sid)
    sec = next((s for s in data.get("sections") or [] if isinstance(s, dict) and s.get("id") == sec_id), None)
    if not sec:
        raise LookupError("section not found")
    mine: dict[int, list[str]] = {}
    for s in sec.get("subjects") or []:
        if s.get("member") in members:
            mine.setdefault(s["member"], []).append(s["name"])
    if not mine:
        raise ClassError("اختر لكل مادة من يدرّسها قبل الإرسال.")
    report = []
    for uid, subjects in mine.items():
        grades = [g for g in db.bank_tree(uid) if not g["archived"]]
        g = next((x for x in grades if x["name"] == sec["name"]), None)
        made = False
        if not g:
            try:
                g = dict(db.add_grade(uid, sec["name"], question_bank.MAX_GRADES, sec.get("diploma", ""), sec.get("level", "")),
                         subjects=[])
                made = True
            except ValueError:
                report.append({"member": uid, "name": members[uid].get("full_name") or members[uid]["username"],
                               "error": "عنده العدد الأعلى من الصفوف"})
                continue
        elif sec.get("diploma") and not g.get("diploma"):
            db.place_grade(uid, g["id"], sec["diploma"], sec.get("level", ""))
        roster = db.class_doc(uid, g["id"], "students") or []
        have = {r["name"] for r in roster}
        new = [n for n in sec.get("students") or [] if n not in have]
        if new:
            try:
                db.save_class_doc(uid, g["id"], "students", classes.students(roster + [{"name": n} for n in new]))
            except ClassError:
                new = []
        added = []
        names = {x["name"] for x in g.get("subjects") or []}
        for sub in subjects:
            if sub in names:
                continue
            try:
                if db.add_subject(uid, g["id"], sub, question_bank.empty(), question_bank.MAX_SUBJECTS, question_bank.MAX_ALL_SUBJECTS):
                    added.append(sub)
                    names.add(sub)
            except ValueError:
                pass
        report.append({"member": uid, "name": members[uid].get("full_name") or members[uid]["username"], "made": made,
                       "students": len(new), "subjects": added})
    sec["sent_at"] = db._now()
    sec["sent_by"] = text(by, 80)
    _store(sid, data)
    return {"section": sec, "report": report}


def names_for(sid: int, member_id: int) -> list[str]:
    """The sections a member teaches in, for the timetable's list of courses."""
    return [s["name"] for s in _load(sid).get("sections") or []
            if isinstance(s, dict) and any(x.get("member") == member_id for x in s.get("subjects") or [])]
