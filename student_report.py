"""تقرير ولي الأمر: one student's page from «صفوفي» — attendance, the grade books, points and the teacher's note.

Each student has at most one private link (a random token), which always shows what the teacher saved last; the
teacher sends it (WhatsApp, say), can stop it, and can download the same report as a PDF, or the whole class in a
ZIP. The link shows this one student only, never the class list."""
import io
import secrets
import zipfile
from datetime import datetime, timezone

import classes
import db
from branding import Identity

TOKEN_LEN = 22
MAX_NOTE = 600
MAX_DAYS_LISTED = 60


class ReportError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _fmt(x) -> str:
    return "" if x is None else (str(int(x)) if float(x).is_integer() else f"{x:g}")


def _clean_note(text) -> str:
    lines = [" ".join(l.split()) for l in str(text or "").replace("\r", "").split("\n")]
    return "\n".join(l for l in lines if l).strip()[:MAX_NOTE]


def roster(uid: int, gid: int) -> list[dict]:
    return db.class_doc(uid, gid, "students") or []


def build(uid: int, gid: int, sid: str, note: str | None = None) -> dict | None:
    """Everything the report shows for one student of a teacher's grade, or None if the student is not on its roster."""
    grade = db.own_grade(uid, gid)
    students = roster(uid, gid) if grade else []
    student = next((s for s in students if s["id"] == sid), None)
    if not student:
        return None
    days = db.attendance(uid, gid, "2000-01-01", "2100-12-31")
    att = classes.summary([student], days)[0]
    missed = [{"day": d, "status": m[sid], "name": classes.STATUSES[m[sid]]} for d, m in sorted(days.items(), reverse=True)
              if m.get(sid) in ("a", "e", "l")]
    books = []
    for b in classes.books(db.class_doc(uid, gid, "marks") or {}, students)["books"]:
        row = b["values"].get(sid, {})
        items = [{"name": c["name"], "value": row.get(c["id"]), "max": c["max"]} for c in b["columns"]]
        got = [i["value"] for i in items if i["value"] is not None]
        if not got:
            continue
        top = sum(i["max"] for i in items if i["value"] is not None)
        books.append({"name": b["name"], "items": items, "total": round(sum(got), 2), "max": top,
                      "rate": round(100 * sum(got) / top) if top else None})
    pts = classes.points(db.class_doc(uid, gid, "points"), students)
    score = pts["scores"].get(sid, {})
    reasons = [{"name": r["name"], "n": score.get(r["id"], 0)} for r in pts["reasons"] if score.get(r["id"])]
    if note is None:
        link = link_of(gid, sid)
        note = link["note"] if link else ""
    teacher = db.get_user(uid) or {}
    return {"student": student["name"], "grade": grade["name"], "teacher": teacher.get("full_name") or "",
            "organization": teacher.get("organization") or "", "attendance": att, "missed": missed[:MAX_DAYS_LISTED],
            "missed_more": max(0, len(missed) - MAX_DAYS_LISTED), "books": books, "points": sum(score.values()),
            "reasons": reasons, "note": note, "at": _now()[:10]}


# ---------------------------------------------------------------- the links

def link_of(gid: int, sid: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM student_reports WHERE grade_id=? AND student_id=?", (gid, sid)).fetchone()
    return dict(row) if row else None


def links(uid: int, gid: int) -> dict:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM student_reports WHERE user_id=? AND grade_id=?", (uid, gid)).fetchall()
    ids = {s["id"] for s in roster(uid, gid)}
    return {r["student_id"]: dict(r) for r in rows if r["student_id"] in ids}


def make(uid: int, gid: int, sid: str, note=None) -> dict:
    """The student's link (kept if there is one) and, when given, the teacher's note on the report."""
    if not db.own_grade(uid, gid) or sid not in {s["id"] for s in roster(uid, gid)}:
        raise ReportError("الطالب غير موجود في هذا الصف.")
    with db.connect() as conn:
        row = conn.execute("SELECT token FROM student_reports WHERE grade_id=? AND student_id=?", (gid, sid)).fetchone()
        if not row:
            conn.execute("INSERT INTO student_reports (user_id, grade_id, student_id, token, note, created_at) VALUES (?,?,?,?,?,?)",
                         (uid, gid, sid, secrets.token_urlsafe(18)[:TOKEN_LEN], _clean_note(note), _now()))
        elif note is not None:
            conn.execute("UPDATE student_reports SET note=? WHERE grade_id=? AND student_id=?", (_clean_note(note), gid, sid))
    return link_of(gid, sid)


def make_all(uid: int, gid: int) -> dict:
    for s in roster(uid, gid):
        if not link_of(gid, s["id"]):
            make(uid, gid, s["id"])
    return links(uid, gid)


def stop(uid: int, gid: int, sid: str | None = None) -> None:
    with db.connect() as conn:
        if sid is None:
            conn.execute("DELETE FROM student_reports WHERE user_id=? AND grade_id=?", (uid, gid))
        else:
            conn.execute("DELETE FROM student_reports WHERE user_id=? AND grade_id=? AND student_id=?", (uid, gid, sid))


def find(token: str) -> dict | None:
    if not isinstance(token, str) or not 10 <= len(token) <= 40 or not token.replace("-", "").replace("_", "").isalnum():
        return None
    with db.connect() as conn:
        row = conn.execute("SELECT r.* FROM student_reports r JOIN users u ON u.id=r.user_id "
                           "JOIN qb_grades g ON g.id=r.grade_id AND g.user_id=r.user_id WHERE r.token=? AND u.is_active=1",
                           (token,)).fetchone()
    return dict(row) if row else None


def mark_view(gid: int, sid: str) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE student_reports SET views=views+1, last_view=? WHERE grade_id=? AND student_id=?", (_now(), gid, sid))


# ---------------------------------------------------------------- the PDF

def pdf(ident: Identity, r: dict) -> bytes:
    from branding import MUTED, pdf_paragraph
    from reportlab.lib.units import mm
    from reportlab.platypus import Spacer
    ident.title = ident.title or "تقرير الطالب"
    ident.extra = [("الطالب", r["student"]), ("الصف", r["grade"])]

    def story(width):
        out = []
        h = lambda t: [Spacer(1, 4 * mm), pdf_paragraph(t, "Amiri-Bold", 13), Spacer(1, 2 * mm)]
        a = r["attendance"]
        out += h("الحضور والغياب")
        if a["recorded"]:
            c = a["counts"]
            out.append(classes._pdf_table([["الأيام المسجلة", "حاضر", "متأخر", "غائب بعذر", "غائب", "نسبة الحضور"],
                                           [str(a["recorded"]), str(c["p"]), str(c["l"]), str(c["e"]), str(c["a"]), f"{a['rate']}%"]],
                                          [width / 6] * 6, ident, 10.5, 0))
            if r["missed"]:
                out.append(Spacer(1, 2 * mm))
                rows = [["التاريخ", "الحالة"]] + [[m["day"], m["name"]] for m in r["missed"]]
                out.append(classes._pdf_table(rows, [width / 2] * 2, ident, 9.5, 0))
        else:
            out.append(pdf_paragraph("لم يُسجَّل حضور بعد.", color=MUTED))
        out += h("الدرجات")
        if r["books"]:
            for b in r["books"]:
                out.append(pdf_paragraph(b["name"], "Amiri-Bold", 11))
                rows = [["البند", "الدرجة", "من"]] + [[i["name"], _fmt(i["value"]) or "—", _fmt(i["max"])] for i in b["items"]]
                rows.append(["المجموع", _fmt(b["total"]), _fmt(b["max"]) + (f" ({b['rate']}%)" if b["rate"] is not None else "")])
                out.append(classes._pdf_table(rows, [width * .5, width * .25, width * .25], ident, 10, 1))
                out.append(Spacer(1, 3 * mm))
        else:
            out.append(pdf_paragraph("لا درجات مرصودة بعد.", color=MUTED))
        if r["reasons"]:
            out += h(f"النقاط: {r['points']}")
            out.append(pdf_paragraph("، ".join(f"{x['name']} ({x['n']})" for x in r["reasons"]), width=width))
        if r["note"]:
            out += h("ملاحظة المعلم")
            out.append(pdf_paragraph(r["note"], width=width))
        return out

    return classes._pdf(ident, story, landscape_=False)


def zip_all(ident_fn, uid: int, gid: int) -> tuple[bytes, int]:
    """Every student's report of the grade in one ZIP; ident_fn() gives a fresh identity for each PDF."""
    buf, n = io.BytesIO(), 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, s in enumerate(roster(uid, gid), 1):
            r = build(uid, gid, s["id"])
            if r:
                z.writestr(f"{i:02d}-{s['name'].replace('/', '-')}.pdf", pdf(ident_fn(), r))
                n += 1
    if not n:
        raise ReportError("أضف طلاب الصف أولًا في «كشف الطلاب».")
    return buf.getvalue(), n
