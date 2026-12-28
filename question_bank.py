"""بنك الأسئلة: the teacher's own questions. The teacher adds their grades (any names: «أول متوسط»، «شعبة أ»، a
course), the subjects of each grade, and in each subject, for each term, units, lessons and questions; then draws
from them in «معد الأسئلة» (so many true/false, so many multiple choice… from the lessons picked).

One subject is one JSON document: {"terms": {"1": {"units": [{"id", "name", "lessons": [{"id", "name",
"questions": [{"id", "kind", "text", "choices", "answer", "level", "lines"}]}]}]}, "2": …, "3": …}}; the page
sends it whole and it is checked and cut to the limits here before it is kept."""
import json
import re
import secrets

from analyzer import AnalysisError

TERMS = {"1": "الفصل الدراسي الأول", "2": "الفصل الدراسي الثاني", "3": "الفصل الدراسي الثالث"}
KINDS = {"mcq": "اختيار من متعدد", "tf": "صح وخطأ", "essay": "مقالي"}
LEVELS = {"easy": "سهل", "medium": "متوسط", "hard": "صعب"}
MAX_GRADES = 100
MAX_SUBJECTS = 40  # in one grade
MAX_ALL_SUBJECTS = 400
MAX_UNITS = 30  # in one term
MAX_LESSONS = 40
MAX_QUESTIONS = 300  # in one lesson
MAX_TOTAL = 3000  # in one subject (all its terms)
MAX_NAME = 80
MAX_TEXT = 1200
MAX_CHOICE = 300
MAX_CHOICES = 6
MAX_LINES = 15
MAX_BYTES = 2 * 1024 * 1024
_ID = re.compile(r"^[A-Za-z0-9_-]{1,24}$")


def _id(value) -> str:
    return value if isinstance(value, str) and _ID.match(value) else secrets.token_hex(5)


def _text(value, limit: int, lines: bool = False) -> str:
    text = str(value or "") if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text.replace("\r", ""))
    if not lines:
        text = re.sub(r"\s+", " ", text)
    else:
        text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:limit].strip()


def name(value, label: str) -> str:
    text = _text(value, MAX_NAME)
    if not text:
        raise AnalysisError(f"اختر {label} أو اكتبه.")
    return text


def _question(q) -> dict | None:
    if not isinstance(q, dict):
        return None
    kind = q.get("kind") if q.get("kind") in KINDS else "essay"
    text = _text(q.get("text"), MAX_TEXT, lines=True)
    if not text:
        return None
    out = {"id": _id(q.get("id")), "kind": kind, "text": text,
           "level": q.get("level") if q.get("level") in LEVELS else ""}
    by = _text(q.get("by"), 60)  # who wrote it, on a question taken from a shared bank
    if by:
        out["by"] = by
    if kind == "mcq":
        raw = q.get("choices") if isinstance(q.get("choices"), list) else []
        choices = [_text(c, MAX_CHOICE) for c in raw[:MAX_CHOICES]]
        out["choices"] = choices
        a = q.get("answer")
        out["answer"] = a if isinstance(a, int) and not isinstance(a, bool) and 0 <= a < len(choices) and choices[a] else None
    elif kind == "tf":
        a = q.get("answer")
        out["answer"] = a if isinstance(a, bool) else None
    else:
        lines = q.get("lines")
        out["lines"] = lines if isinstance(lines, int) and not isinstance(lines, bool) and 0 <= lines <= MAX_LINES else 3
        out["answer"] = _text(q.get("answer"), MAX_TEXT, lines=True) or None
    return out


def _units(units_in, seen: set, total: list) -> list:
    if not isinstance(units_in, list):
        return []
    if len(units_in) > MAX_UNITS:
        raise AnalysisError(f"الحد {MAX_UNITS} وحدة في الفصل الدراسي.")
    units = []
    for u in units_in:
        if not isinstance(u, dict):
            continue
        lessons_in = u.get("lessons") if isinstance(u.get("lessons"), list) else []
        if len(lessons_in) > MAX_LESSONS:
            raise AnalysisError(f"الحد {MAX_LESSONS} درسًا في الوحدة.")
        lessons = []
        for le in lessons_in:
            if not isinstance(le, dict):
                continue
            qs_in = le.get("questions") if isinstance(le.get("questions"), list) else []
            if len(qs_in) > MAX_QUESTIONS:
                raise AnalysisError(f"الحد {MAX_QUESTIONS} سؤال في الدرس الواحد.")
            qs = []
            for q in qs_in:
                q = _question(q)
                if not q:
                    continue
                while q["id"] in seen:  # each question has its own id in the subject
                    q["id"] = secrets.token_hex(5)
                seen.add(q["id"])
                qs.append(q)
            total[0] += len(qs)
            if total[0] > MAX_TOTAL:
                raise AnalysisError(f"الحد {MAX_TOTAL} سؤال في المادة الواحدة.")
            lessons.append({"id": _id(le.get("id")), "name": _text(le.get("name"), MAX_NAME) or f"الدرس {len(lessons) + 1}",
                            "questions": qs})
        units.append({"id": _id(u.get("id")), "name": _text(u.get("name"), MAX_NAME) or f"الوحدة {len(units) + 1}",
                      "lessons": lessons})
    return units


def clean(data) -> dict:
    """A subject's terms from the page, checked and cut to the limits. Raises AnalysisError with a message."""
    data = data if isinstance(data, dict) else {}
    terms_in = data.get("terms") if isinstance(data.get("terms"), dict) else {}
    seen, total = set(), [0]
    terms = {}
    for key in TERMS:
        t = terms_in.get(key) if isinstance(terms_in.get(key), dict) else {}
        terms[key] = {"units": _units(t.get("units"), seen, total)}
    out = {"terms": terms}
    if len(json.dumps(out, ensure_ascii=False).encode()) > MAX_BYTES:
        raise AnalysisError("المادة كبيرة جدًا؛ وزّع أسئلتها على أكثر من مادة.")
    return out


def empty() -> dict:
    return {"terms": {k: {"units": []} for k in TERMS}}


def counts(data: dict) -> dict:
    """How many questions, in all and in each term, for the cards."""
    kinds = {k: 0 for k in KINDS}
    per_term = {}
    for key, t in (data.get("terms") or {}).items():
        n = 0
        for u in t.get("units", []):
            for le in u.get("lessons", []):
                for q in le.get("questions", []):
                    kinds[q["kind"]] = kinds.get(q["kind"], 0) + 1
                    n += 1
        per_term[key] = n
    return {"questions": sum(kinds.values()), "kinds": kinds, "terms": per_term}
