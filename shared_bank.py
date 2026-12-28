"""The shared question banks beside the teacher's own: «بنك منجزي», published by the admin for a curriculum subject
(bank_catalog), and «بنك المدرسة», which the teachers of a school fill together for each subject. Both are kept in the
teacher's bank format (question_bank: terms → units → lessons → questions). A teacher copies from them into their own
bank (the copy is theirs to change), and shares a lesson of their own into their school's."""
import json
import re
import secrets
from pathlib import Path
from datetime import datetime, timezone

import bank_catalog
import db
import question_bank
from analyzer import AnalysisError, norm

SOURCES = {"public": "بنك منجزي", "school": "بنك المدرسة"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _key(text: str) -> str:
    return re.sub(r"\s+", " ", norm(text or "")).strip()


# ---------- reading and writing the banks ----------

def _load(table: str, where: str, args: tuple) -> dict:
    with db.connect() as conn:
        row = conn.execute(f"SELECT data FROM {table} WHERE {where}", args).fetchone()
    return json.loads(row[0]) if row else question_bank.empty()


def public(catalog: str) -> dict:
    return _load("bank_public", "catalog=?", (catalog,))


def school(school_id: int, catalog: str) -> dict:
    return _load("bank_school", "school_id=? AND catalog=?", (school_id, catalog))


def _save_public(catalog: str, data: dict) -> None:
    with db.connect() as conn:
        conn.execute("INSERT INTO bank_public(catalog, data, updated_at) VALUES(?,?,?) ON CONFLICT(catalog) DO UPDATE "
                     "SET data=excluded.data, updated_at=excluded.updated_at",
                     (catalog, json.dumps(question_bank.clean(data), ensure_ascii=False), _now()))


def _save_school(school_id: int, catalog: str, data: dict) -> None:
    with db.connect() as conn:
        conn.execute("INSERT INTO bank_school(school_id, catalog, data, updated_at) VALUES(?,?,?,?) ON CONFLICT(school_id, catalog) "
                     "DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                     (school_id, catalog, json.dumps(question_bank.clean(data), ensure_ascii=False), _now()))


def source(user: dict, src: str, catalog: str) -> dict:
    if src == "public":
        return public(catalog)
    if src == "school" and user.get("school_id"):
        return school(user["school_id"], catalog)
    raise AnalysisError("هذا البنك غير متاح لك.")


# ---------- merging ----------

def merge(target: dict, term: str, units: list[dict], by: str = "") -> int:
    """Add units → lessons → questions into a subject's term: a unit or a lesson of the same name is joined, a question
    already there (by its words) is skipped. Returns how many questions were added."""
    t = target["terms"].setdefault(term, {"units": []})
    added = 0
    for u in units:
        unit = next((x for x in t["units"] if _key(x["name"]) == _key(u.get("name"))), None)
        if unit is None:
            unit = {"id": secrets.token_hex(5), "name": u.get("name") or f"الوحدة {len(t['units']) + 1}", "lessons": []}
            t["units"].append(unit)
        for le in u.get("lessons") or []:
            lesson = next((x for x in unit["lessons"] if _key(x["name"]) == _key(le.get("name"))), None)
            if lesson is None:
                lesson = {"id": secrets.token_hex(5), "name": le.get("name") or f"الدرس {len(unit['lessons']) + 1}", "questions": []}
                unit["lessons"].append(lesson)
            have = {_key(q["text"]) for q in lesson["questions"]}
            for q in le.get("questions") or []:
                if not q.get("text") or _key(q["text"]) in have:
                    continue
                q = dict(q, id=secrets.token_hex(5))
                if by and not q.get("by"):
                    q["by"] = by
                lesson["questions"].append(q)
                have.add(_key(q["text"]))
                added += 1
    return added


def _pick(data: dict, term: str, unit_id: str, lesson_id: str, ids: list[str] | None) -> list[dict]:
    """The one lesson asked for (all its questions, or those whose ids are listed), as units to merge."""
    for u in data["terms"].get(term, {}).get("units", []):
        if u["id"] != unit_id:
            continue
        for le in u["lessons"]:
            if le["id"] == lesson_id:
                qs = [q for q in le["questions"] if ids is None or q["id"] in ids]
                return [{"name": u["name"], "lessons": [{"name": le["name"], "questions": qs}]}]
    raise AnalysisError("الدرس غير موجود في البنك؛ حدّث الصفحة.")


def summary(data: dict) -> dict:
    """Each term's units and lessons with their counts, without the questions (the panel's tree)."""
    return {k: [{"id": u["id"], "name": u["name"],
                 "lessons": [{"id": le["id"], "name": le["name"], "n": len(le["questions"])} for le in u["lessons"]]}
                for u in t.get("units", [])] for k, t in data["terms"].items()}


def lesson(data: dict, term: str, unit_id: str, lesson_id: str) -> dict:
    units = _pick(data, term, unit_id, lesson_id, None)
    return {"unit": units[0]["name"], "lesson": units[0]["lessons"][0]["name"], "questions": units[0]["lessons"][0]["questions"]}


# ---------- what the teacher does ----------

def take(user: dict, subject: dict, src: str, term: str, unit_id: str, lesson_id: str, ids: list[str] | None) -> tuple[dict, int]:
    """Copy a lesson's questions (all or some) from a shared bank into the teacher's subject; the subject's new data."""
    if not subject.get("catalog"):
        raise AnalysisError("اربط المادة بالمنهج أولًا.")
    if term not in question_bank.TERMS:
        raise AnalysisError("الفصل الدراسي غير معروف.")
    units = _pick(source(user, src, subject["catalog"]), term, unit_id, lesson_id, ids)
    data = json.loads(json.dumps(subject["data"]))
    n = merge(data, term, units)
    return question_bank.clean(data), n


def share(user: dict, subject: dict, term: str, unit_id: str, lesson_id: str) -> int:
    """Put one of the teacher's lessons into their school's bank, with their name on its questions."""
    if not user.get("school_id"):
        raise AnalysisError("المشاركة لمعلمي المدارس.")
    if not subject.get("catalog"):
        raise AnalysisError("اربط المادة بالمنهج أولًا، ليجدها زملاؤك في نفس المادة.")
    units = _pick(subject["data"], term, unit_id, lesson_id, None)
    if not units[0]["lessons"][0]["questions"]:
        raise AnalysisError("لا أسئلة في هذا الدرس لمشاركتها.")
    data = school(user["school_id"], subject["catalog"])
    by = (user.get("full_name") or user.get("username") or "").strip()
    n = merge(data, term, [{"name": u["name"], "lessons": [{"name": le["name"], "questions": [dict(q, by=q.get("by") or by)
                                                                                         for q in le["questions"]]}
                                                         for le in u["lessons"]]} for u in units])
    _save_school(user["school_id"], subject["catalog"], data)
    return n


def drop_school_question(user: dict, catalog: str, term: str, question_id: str) -> bool:
    """A question leaves the school's bank: by its writer, or by the principal or the vice."""
    if not user.get("school_id"):
        return False
    data = school(user["school_id"], catalog)
    head = user.get("school_role") in ("principal", "vice")
    me = (user.get("full_name") or user.get("username") or "").strip()
    for u in data["terms"].get(term, {}).get("units", []):
        for le in u["lessons"]:
            for i, q in enumerate(le["questions"]):
                if q["id"] == question_id:
                    if not head and q.get("by") != me:
                        raise AnalysisError("تحذف أسئلتك فقط؛ ويحذف المدير أو الوكيل أي سؤال.")
                    le["questions"].pop(i)
                    le_empty = not le["questions"]
                    if le_empty:
                        u["lessons"].remove(le)
                    if not u["lessons"]:
                        data["terms"][term]["units"].remove(u)
                    _save_school(user["school_id"], catalog, data)
                    return True
    return False


def counts_for(user: dict, catalog: str) -> dict:
    """How many questions each bank holds for a subject, by term (the panel's tabs)."""
    out = {"public": question_bank.counts(public(catalog))["terms"]}
    if user.get("school_id"):
        out["school"] = question_bank.counts(school(user["school_id"], catalog))["terms"]
    return out


# ---------- the admin's drafts and «بنك منجزي» ----------

def add_draft(catalog: str, term: str, source_name: str, units: list[dict]) -> int:
    data = question_bank.empty()
    merge(data, term, units)
    data = question_bank.clean(data)
    with db.connect() as conn:
        return conn.execute("INSERT INTO bank_drafts(catalog, term, source, data, created_at) VALUES(?,?,?,?,?)",
                            (catalog, term, source_name[:120], json.dumps(data, ensure_ascii=False), _now())).lastrowid


def drafts() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT id, catalog, term, source, data, created_at FROM bank_drafts ORDER BY id DESC").fetchall()
    return [{"id": r["id"], "catalog": r["catalog"], "label": bank_catalog.label(r["catalog"]), "term": r["term"],
             "source": r["source"], "created_at": r["created_at"], "data": json.loads(r["data"])} for r in rows]


def _draft(draft_id: int) -> dict | None:
    return next((d for d in drafts() if d["id"] == draft_id), None)


def save_draft(draft_id: int, data: dict) -> bool:
    data = question_bank.clean(data)
    with db.connect() as conn:
        return conn.execute("UPDATE bank_drafts SET data=? WHERE id=?",
                            (json.dumps(data, ensure_ascii=False), draft_id)).rowcount > 0


def drop_draft(draft_id: int) -> bool:
    with db.connect() as conn:
        return conn.execute("DELETE FROM bank_drafts WHERE id=?", (draft_id,)).rowcount > 0


def publish(draft_id: int) -> int:
    """A reviewed draft joins «بنك منجزي» for its subject and term, and leaves the drafts."""
    d = _draft(draft_id)
    if not d:
        raise AnalysisError("المسودة غير موجودة.")
    data = public(d["catalog"])
    n = merge(data, d["term"], d["data"]["terms"][d["term"]]["units"])
    _save_public(d["catalog"], data)
    drop_draft(draft_id)
    return n


def public_listing() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT catalog, data, updated_at FROM bank_public ORDER BY catalog").fetchall()
    return [{"catalog": r["catalog"], "label": bank_catalog.label(r["catalog"]), "updated_at": r["updated_at"],
             "terms": question_bank.counts(json.loads(r["data"]))["terms"]} for r in rows]


def clear_public(catalog: str, term: str) -> None:
    data = public(catalog)
    if term in data["terms"]:
        data["terms"][term] = {"units": []}
    _save_public(catalog, data)


# ---------- ready question files shipped with the platform ----------
SEED_DIR = Path(__file__).with_name("bank_seed")
# drafts of ready files that were taken back (the science questions for the second intermediate grade, first term)
RETIRED = [("m2:science", "1", "أسئلة منجزي الجاهزة — للمراجعة")]


def add_seeds(folder: Path = SEED_DIR) -> int:
    """Each bank_seed/*.json ({catalog, term, source, units}) not added before becomes a draft for the admin to review
    and publish; a file is added once, even if its draft is later deleted. Returns how many drafts were added."""
    with db.connect() as conn:  # a ready file taken back: its draft goes too, unless the admin already published it
        for catalog, term, source in RETIRED:
            conn.execute("DELETE FROM bank_drafts WHERE catalog=? AND term=? AND source=?", (catalog, term, source))
    added = 0
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        with db.connect() as conn:
            if conn.execute("SELECT 1 FROM bank_seeds WHERE name=?", (path.name,)).fetchone():
                continue
        try:
            seed = json.loads(path.read_text(encoding="utf-8"))
            if not bank_catalog.valid(seed.get("catalog")) or seed.get("term") not in question_bank.TERMS:
                raise ValueError("catalog or term")
            add_draft(seed["catalog"], seed["term"], seed.get("source") or "أسئلة منجزي الجاهزة", seed.get("units") or [])
        except (ValueError, AnalysisError) as exc:
            import storage
            storage.log_error("bank.seed", exc, {"file": path.name})
            continue
        with db.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO bank_seeds(name, added_at) VALUES(?,?)", (path.name, _now()))
        added += 1
    return added
