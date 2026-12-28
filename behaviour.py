"""سجل الملاحظات السلوكية: dated notes on each student, good or bad, from quick buttons the teacher edits or typed in
their own words. A good note gives the student a point on the honour board and a bad one takes a point away (counted
from the start of the board's term, so a new term starts from zero and a deleted note gives its point back). A PDF
report of one student's notes for any period, for the parents or the counsellor."""
import re
from xml.sax.saxutils import escape
import secrets
from datetime import date, datetime, timezone

import db
from branding import Identity, ar
from classes import ClassError, _pdf, _pdf_table, day, full_date, period, text

KINDS = {"good": "إيجابية", "bad": "سلبية"}
MAX_NOTES = 6000      # in one grade
MAX_TEXT = 300
MAX_LABEL = 40
MAX_PRESETS = 16
MAX_AT_ONCE = 80      # students one note is given to at once
DEFAULT_PRESETS = [("مشاركة متميزة", "good"), ("واجب مكتمل", "good"), ("تعاون مع زملائه", "good"), ("تحسّن ملحوظ", "good"),
                   ("إزعاج في الحصة", "bad"), ("لم يحل الواجب", "bad"), ("نسيان الكتاب", "bad"), ("تأخر عن الحصة", "bad")]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def presets(data) -> list[dict]:
    """The quick buttons: [{id, label, kind}]; nothing saved yet gives the default ones."""
    if not isinstance(data, list):
        return [{"id": f"p{i}", "label": l, "kind": k} for i, (l, k) in enumerate(DEFAULT_PRESETS)]
    out, seen = [], set()
    for p in data[:MAX_PRESETS]:
        if not isinstance(p, dict):
            continue
        label = text(p.get("label"), MAX_LABEL)
        if not label or label in seen:
            continue
        seen.add(label)
        pid = p.get("id") if isinstance(p.get("id"), str) and re.fullmatch(r"[A-Za-z0-9_-]{1,24}", p.get("id")) else secrets.token_hex(4)
        out.append({"id": pid, "label": label, "kind": p.get("kind") if p.get("kind") in KINDS else "good"})
    return out


def add(uid: int, gid: int, roster: list[dict], student_ids, kind: str, label: str, note: str, on: str | None) -> list[dict]:
    if kind not in KINDS:
        raise ClassError("اختر نوع الملاحظة.")
    ids = {s["id"] for s in roster}
    picked = [sid for sid in (student_ids if isinstance(student_ids, list) else []) if sid in ids][:MAX_AT_ONCE]
    if not picked:
        raise ClassError("اختر طالبًا واحدًا على الأقل.")
    label, note = text(label, MAX_LABEL), (note or "").strip()[:MAX_TEXT] if isinstance(note, str) else ""
    note = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", note)
    if not label and not note:
        raise ClassError("اختر ملاحظة جاهزة أو اكتب ملاحظتك.")
    d = day(on) if on else date.today().isoformat()
    with db.connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM class_notes WHERE user_id=? AND grade_id=?", (uid, gid)).fetchone()[0]
        if n + len(picked) > MAX_NOTES:
            raise ClassError(f"وصلت إلى الحد ({MAX_NOTES} ملاحظة في الصف)؛ احذف ملاحظات قديمة.")
        for sid in picked:
            conn.execute("INSERT INTO class_notes(user_id, grade_id, student_id, day, kind, label, text, created_at) VALUES(?,?,?,?,?,?,?,?)",
                         (uid, gid, sid, d, kind, label, note, _now()))
    return picked


def notes(uid: int, gid: int, student: str | None = None, start: str | None = None, end: str | None = None, limit: int = 400) -> list[dict]:
    q, args = "SELECT id, student_id, day, kind, label, text, created_at FROM class_notes WHERE user_id=? AND grade_id=?", [uid, gid]
    if student:
        q += " AND student_id=?"; args.append(student)
    if start:
        q += " AND day>=?"; args.append(start)
    if end:
        q += " AND day<=?"; args.append(end)
    q += " ORDER BY day DESC, id DESC LIMIT ?"; args.append(limit)
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(q, args)]


def counts(uid: int, gid: int, since: str | None = None) -> dict[str, dict]:
    """Per student: how many good and bad notes (since a day, if given)."""
    q, args = "SELECT student_id, kind, COUNT(*) AS n FROM class_notes WHERE user_id=? AND grade_id=?", [uid, gid]
    if since:
        q += " AND day>=?"; args.append(since)
    q += " GROUP BY student_id, kind"
    out: dict[str, dict] = {}
    with db.connect() as conn:
        for r in conn.execute(q, args):
            out.setdefault(r["student_id"], {"good": 0, "bad": 0})[r["kind"]] = r["n"]
    return out


def net(uid: int, gid: int, since: str | None) -> dict[str, int]:
    """The honour-board points the notes give: +1 a good note, -1 a bad one."""
    return {sid: c["good"] - c["bad"] for sid, c in counts(uid, gid, since).items() if c["good"] - c["bad"]}


def delete(uid: int, gid: int, nid: int) -> bool:
    with db.connect() as conn:
        return conn.execute("DELETE FROM class_notes WHERE id=? AND user_id=? AND grade_id=?", (nid, uid, gid)).rowcount > 0


def report(ident: Identity, grade: str, student: dict, items: list[dict], start: str, end: str, calendar: str = "hijri") -> bytes:
    """One student's notes for a period, oldest first, with how many of each kind."""
    a, b = period(start, end)
    items = sorted((n for n in items if a.isoformat() <= n["day"] <= b.isoformat()), key=lambda n: (n["day"], n["id"]))
    good = sum(n["kind"] == "good" for n in items)
    ident.title = ident.title or "تقرير الملاحظات السلوكية"
    ident.extra = [("الطالب", student["name"]), ("الصف", grade),
                   ("الفترة", f"من {full_date(a, calendar)} إلى {full_date(b, calendar)}"),
                   ("الملاحظات", f"إيجابية {good} · سلبية {len(items) - good}")]

    def story(width):
        from reportlab.lib import colors
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.enums import TA_RIGHT, TA_CENTER
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, TableStyle
        if not items:
            return [Paragraph(ar("لا توجد ملاحظات لهذا الطالب في هذه الفترة."), ParagraphStyle("e", fontName="Amiri", fontSize=13, alignment=TA_CENTER))]
        cell = ParagraphStyle("c", fontName="Amiri", fontSize=10.5, leading=15, alignment=TA_RIGHT)
        rows = [["التاريخ", "النوع", "الملاحظة"]]
        for n in items:
            what = " — ".join(x for x in (n["label"], n["text"]) if x)
            rows.append([full_date(date.fromisoformat(n["day"]), calendar), KINDS[n["kind"]], Paragraph(escape(ar(what)), cell)])
        t = _pdf_table(rows, [32 * mm, 22 * mm, width - 54 * mm], ident, 10.5, first_wide=0)
        extra = [("ALIGN", (0, 1), (0, -1), "RIGHT")]
        for k, n in enumerate(items, 1):
            extra.append(("TEXTCOLOR", (1, k), (1, k), colors.HexColor("#2F8A4E" if n["kind"] == "good" else "#C0392B")))
        t.setStyle(TableStyle(extra))
        return [t]

    return _pdf(ident, story, landscape_=False)
