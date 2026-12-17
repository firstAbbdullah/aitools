"""Step 6 of the portfolio wizard: test questions from Google Forms.

The main path needs nothing from Google: a CSV/XLSX the teacher exported from Google Forms (responses) or
Google Sheets (a question bank), or JSON (the Forms API's own shape, or a plain list), parsed into questions
the teacher then reviews and edits. Optionally, with an access token the user saved in their profile, a form
is read straight from the Google Forms API; when no token is set that path simply isn't offered.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import urllib.error
import urllib.request
from collections import Counter

import data_cleaner

TYPES = {"choice": "اختيار من متعدد", "checkbox": "اختيار أكثر من إجابة", "short": "إجابة قصيرة",
         "paragraph": "إجابة مطوّلة", "truefalse": "صواب أو خطأ"}
MAX_QUESTIONS = 150
MAX_OPTIONS = 10
MAX_TEXT = 600
MAX_IMPORT_BYTES = 5 * 1024 * 1024

META_COLS = re.compile(r"^(timestamp|time ?stamp|email( address)?|score|total score|points|username|"
                       r"طابع زمني|الطابع الزمني|البريد الإلكتروني|عنوان البريد الإلكتروني|النتيجة|الدرجة|الدرجة الكلية|"
                       r"اسم المستخدم)$", re.I)
KEY_ROW = re.compile(r"answer ?key|مفتاح الإجابة|مفتاح الاجابة|الإجابة النموذجية|الاجابة النموذجية|الإجابات الصحيحة|"
                     r"الاجابات الصحيحة", re.I)
BANK_QUESTION = re.compile(r"^(question|السؤال|نص السؤال|الأسئلة|سؤال)$", re.I)
BANK_TYPE = re.compile(r"^(type|question type|النوع|نوع السؤال)$", re.I)
BANK_OPTIONS = re.compile(r"^(options|choices|الخيارات|البدائل)$", re.I)
BANK_OPTION_N = re.compile(r"^(option|choice|الخيار|البديل|خيار)\s*_?\s*([0-9٠-٩]+|[a-dأ-د])$", re.I)
BANK_ANSWER = re.compile(r"^(answer|correct( answer)?|correct answers|الإجابة|الاجابة|الإجابة الصحيحة|"
                         r"الاجابة الصحيحة)$", re.I)
TRUE_WORDS = {"صح", "صواب", "true", "نعم", "صحيح", "✓"}
FALSE_WORDS = {"خطأ", "خطا", "false", "لا", "غير صحيح", "✗"}
TYPE_WORDS = {
    "choice": ("multiple_choice", "multiple choice", "radio", "choice", "mcq", "اختيار من متعدد", "اختيار", "متعدد"),
    "checkbox": ("checkbox", "checkboxes", "اختيار أكثر من إجابة", "مربعات اختيار", "متعدد الإجابات"),
    "truefalse": ("true_false", "true/false", "truefalse", "صح وخطأ", "صواب أو خطأ", "صح أو خطأ", "صواب وخطأ"),
    "paragraph": ("paragraph", "long", "essay", "مقالي", "إجابة مطوّلة", "فقرة"),
    "short": ("short", "short_answer", "text", "إجابة قصيرة", "قصير"),
}


class FormsError(ValueError):
    pass


def _t(value, limit: int = MAX_TEXT) -> str:
    text = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
    return text[:limit]


def _type_of(word: str) -> str | None:
    w = _t(word).lower()
    if not w:
        return None
    for kind, words in TYPE_WORDS.items():
        if w in words:
            return kind
    for kind, words in TYPE_WORDS.items():
        if any(x in w for x in words if len(x) > 4):
            return kind
    return None


def sanitize(questions) -> list[dict]:
    """The one shape every source ends in (and what the client sends back after editing)."""
    out = []
    for q in questions if isinstance(questions, list) else []:
        if not isinstance(q, dict):
            continue
        text = _t(q.get("text"))
        if not text:
            continue
        kind = q.get("type") if q.get("type") in TYPES else "short"
        opts, seen = [], set()
        for o in q.get("options") or []:
            o = _t(o, 200)
            if o and o not in seen:
                seen.add(o)
                opts.append(o)
        opts = opts[:MAX_OPTIONS]
        answer = q.get("answer")
        if isinstance(answer, list):
            answer = [a for a in (_t(x, 200) for x in answer) if a][:MAX_OPTIONS]
            answer = "؛ ".join(answer)
        answer = _t(answer, 400)
        if kind == "truefalse":
            opts = ["صواب", "خطأ"]
            low = answer.lower()
            answer = "صواب" if low in TRUE_WORDS else "خطأ" if low in FALSE_WORDS else ""
        elif kind in ("choice", "checkbox") and len(opts) < 2:
            kind = "short"
            opts = []
        elif kind in ("short", "paragraph"):
            opts = []
        try:
            points = max(0, min(100, int(q.get("points") or 0)))
        except (TypeError, ValueError):
            points = 0
        out.append({"text": text, "type": kind, "options": opts, "answer": answer, "points": points})
        if len(out) >= MAX_QUESTIONS:
            break
    return out


# ---------------------------------------------------------------- CSV / XLSX

def _rows(name: str, data: bytes) -> list[list[str]]:
    try:
        src = data_cleaner.read_source(name, data)
        grid = src["grids"][0] if src["kind"] == "csv" else data_cleaner._sheet_grid(src, data, 0)
    except data_cleaner.AnalysisError as exc:
        raise FormsError(str(exc))
    rows = [[_t(c, 2000) for c in row] for row in grid.values.tolist()]
    return [r for r in rows if any(r)]


def _from_bank(header: list[str], body: list[list[str]]) -> list[dict] | None:
    """A question bank: one question per row (question, type, options or option1..n, answer)."""
    col = lambda rx: next((i for i, h in enumerate(header) if rx.match(h)), None)  # noqa: E731
    qi = col(BANK_QUESTION)
    if qi is None:
        return None
    ti, oi, ai = col(BANK_TYPE), col(BANK_OPTIONS), col(BANK_ANSWER)
    numbered = [i for i, h in enumerate(header) if BANK_OPTION_N.match(h)]
    out = []
    for row in body:
        cell = lambda i: row[i] if i is not None and i < len(row) else ""  # noqa: E731
        text = cell(qi)
        if not text:
            continue
        opts = [cell(i) for i in numbered if cell(i)]
        if oi is not None and cell(oi):
            opts += [o.strip() for o in re.split(r"[;؛|\n]", cell(oi)) if o.strip()]
        answer = cell(ai)
        kind = _type_of(cell(ti)) if ti is not None else None
        if not kind:
            if answer.lower() in TRUE_WORDS | FALSE_WORDS and len(opts) <= 2:
                kind = "truefalse"
            elif len(opts) >= 2:
                kind = "checkbox" if re.search(r"[;؛]", answer) else "choice"
            else:
                kind = "short"
        if answer and kind in ("choice", "checkbox") and re.fullmatch(r"[0-9٠-٩]+|[a-dA-Dأ-د]", answer):
            idx = _option_index(answer)  # "2" / "b" / "ب" → that option
            if idx is not None and idx < len(opts):
                answer = opts[idx]
        out.append({"text": text, "type": kind, "options": opts,
                    "answer": [a.strip() for a in re.split(r"[;؛]", answer)] if kind == "checkbox" else answer})
    return out


def _option_index(token: str) -> int | None:
    token = token.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")).strip().lower()
    if token.isdigit():
        return int(token) - 1
    letters = {"a": 0, "b": 1, "c": 2, "d": 3, "أ": 0, "ب": 1, "ج": 2, "د": 3}
    return letters.get(token)


def _from_responses(header: list[str], body: list[list[str]]) -> list[dict]:
    """Google Forms responses: a column per question, a row per respondent. Choices are recovered from the
    answers people gave; a row marked as the answer key (in any cell) gives the correct answers."""
    key = None
    rows = []
    for row in body:
        if key is None and any(KEY_ROW.search(c) for c in row):
            key = row
        else:
            rows.append(row)
    out = []
    for i, title in enumerate(header):
        if not title or META_COLS.match(title):
            continue
        answers = [r[i] for r in rows if i < len(r) and r[i]]
        parts = Counter()
        multi = False
        for a in answers:
            bits = [b.strip() for b in a.split(";") if b.strip()]
            multi = multi or len(bits) > 1
            parts.update(bits)
        correct = key[i] if key is not None and i < len(key) else ""
        if correct:
            parts.update(b.strip() for b in correct.split(";") if b.strip())
        lows = {p.lower() for p in parts}
        if parts and lows <= TRUE_WORDS | FALSE_WORDS:
            kind, opts = "truefalse", ["صواب", "خطأ"]
        elif parts and len(parts) <= 8 and (multi or len(answers) > len(parts) or (correct and len(parts) >= 2)) \
                and max(len(p) for p in parts) <= 120:
            kind = "checkbox" if multi or ";" in correct else "choice"
            opts = [p for p, _ in parts.most_common()]
        elif answers and sum(len(a) for a in answers) / len(answers) > 50:
            kind, opts = "paragraph", []
        else:
            kind, opts = "short", []
        out.append({"text": title, "type": kind, "options": opts,
                    "answer": [b.strip() for b in correct.split(";") if b.strip()] if kind == "checkbox" else correct})
    return out


def from_table(name: str, data: bytes) -> list[dict]:
    rows = _rows(name, data)
    if not rows:
        raise FormsError("الملف لا يحتوي على بيانات.")
    header, body = rows[0], rows[1:]
    questions = _from_bank(header, body)
    if questions is None:
        questions = _from_responses(header, body)
    return sanitize(questions)


# ---------------------------------------------------------------- JSON

def _from_api_item(item: dict) -> dict | None:
    """One item of a Google Forms API form (forms.get), questionItem only."""
    q = (item.get("questionItem") or {}).get("question") or {}
    text = item.get("title") or ""
    if not q or not text:
        return None
    grading = q.get("grading") or {}
    correct = [a.get("value", "") for a in (grading.get("correctAnswers") or {}).get("answers", []) if isinstance(a, dict)]
    if "choiceQuestion" in q:
        cq = q["choiceQuestion"] or {}
        opts = [o.get("value", "") for o in cq.get("options", []) if isinstance(o, dict) and not o.get("isOther")]
        kind = "checkbox" if cq.get("type") == "CHECKBOX" else "choice"
        return {"text": text, "type": kind, "options": opts, "answer": correct if kind == "checkbox" else
                (correct[0] if correct else ""), "points": grading.get("pointValue", 0)}
    if "textQuestion" in q:
        kind = "paragraph" if (q["textQuestion"] or {}).get("paragraph") else "short"
        return {"text": text, "type": kind, "options": [], "answer": correct[0] if correct else "",
                "points": grading.get("pointValue", 0)}
    return {"text": text, "type": "short", "options": [], "answer": ""}


def from_json(data: bytes) -> list[dict]:
    try:
        doc = json.loads(data_cleaner._decode(data)[0])
    except (ValueError, RecursionError):
        raise FormsError("ملف JSON غير صالح.")
    if isinstance(doc, dict) and isinstance(doc.get("items"), list):
        return sanitize([q for q in (_from_api_item(i) for i in doc["items"] if isinstance(i, dict)) if q])
    if isinstance(doc, dict) and isinstance(doc.get("questions"), list):
        doc = doc["questions"]
    if not isinstance(doc, list):
        raise FormsError("لم نتعرف على بنية ملف JSON؛ المتوقع قائمة أسئلة أو استمارة Google Forms.")
    out = []
    for q in doc:
        if not isinstance(q, dict):
            continue
        text = q.get("text") or q.get("question") or q.get("title") or q.get("السؤال")
        opts = q.get("options") or q.get("choices") or q.get("الخيارات") or []
        opts = [o.get("value", "") if isinstance(o, dict) else o for o in opts] if isinstance(opts, list) else []
        answer = q.get("answer", q.get("correct", q.get("الإجابة", "")))
        if isinstance(answer, int) and not isinstance(answer, bool) and 0 <= answer < len(opts):
            answer = opts[answer]
        if isinstance(answer, bool):
            answer = "صواب" if answer else "خطأ"
        kind = _type_of(str(q.get("type", ""))) or ("choice" if len(opts) >= 2 else "short")
        out.append({"text": text, "type": kind, "options": opts, "answer": answer, "points": q.get("points", 0)})
    return sanitize(out)


def parse(name: str, data: bytes) -> list[dict]:
    if len(data) > MAX_IMPORT_BYTES:
        raise FormsError("حجم ملف الأسئلة أكبر من 5 ميجابايت.")
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if ext == "json":
        questions = from_json(data)
    elif ext in ("csv", "xlsx", "xls"):
        import safety
        if not safety.signature_ok(f"x.{ext}", data):
            raise FormsError(safety.signature_message(name))
        questions = from_table(f"x.{ext}", data)
    else:
        raise FormsError("صيغة غير مدعومة؛ ارفع ملف CSV أو XLSX أو JSON مُصدَّرًا من Google Forms أو Google Sheets.")
    if not questions:
        raise FormsError("لم نجد أسئلة في الملف. تأكد أن الصف الأول يحتوي عناوين الأسئلة.")
    return questions


# ---------------------------------------------------------------- optional: Google Forms API

FORM_ID = re.compile(r"^[A-Za-z0-9_-]{20,80}$")
API_URL = "https://forms.googleapis.com/v1/forms/{}"


def form_id(text: str) -> str | None:
    text = (text or "").strip()
    m = re.search(r"/forms/d/(?:e/)?([A-Za-z0-9_-]{20,80})", text)
    fid = m.group(1) if m else text
    return fid if FORM_ID.match(fid) else None


def _fernet(secret: str):
    from cryptography.fernet import Fernet
    key = hashlib.sha256(("gforms-token:" + secret).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def seal(token: str, secret: str) -> str:
    return _fernet(secret).encrypt(token.encode()).decode()


def unseal(sealed: str, secret: str) -> str | None:
    from cryptography.fernet import InvalidToken
    try:
        return _fernet(secret).decrypt(sealed.encode()).decode()
    except (InvalidToken, ValueError):
        return None


def fetch_form(form: str, token: str, timeout: float = 12.0) -> tuple[str, list[dict]]:
    """Reads a form with the user's own access token. Returns (form title, questions)."""
    fid = form_id(form)
    if not fid:
        raise FormsError("رابط الاستمارة أو معرّفها غير صحيح.")
    req = urllib.request.Request(API_URL.format(fid), headers={"Authorization": f"Bearer {token}",
                                                                "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https host
            body = resp.read(MAX_IMPORT_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise FormsError("رفضت Google الوصول؛ حدّث رمز الوصول في الملف الشخصي أو تأكد من صلاحيته لهذه الاستمارة.")
        if exc.code == 404:
            raise FormsError("لم يُعثر على الاستمارة.")
        raise FormsError("تعذر قراءة الاستمارة من Google حاليًا.")
    except (urllib.error.URLError, TimeoutError, OSError):
        raise FormsError("تعذر الاتصال بخدمة Google Forms؛ استخدم الاستيراد من ملف CSV بدلًا من ذلك.")
    if len(body) > MAX_IMPORT_BYTES:
        raise FormsError("الاستمارة كبيرة جدًا.")
    try:
        doc = json.loads(body)
    except ValueError:
        raise FormsError("ردّ غير متوقع من Google Forms.")
    title = _t(((doc.get("info") or {}).get("title")) or "", 200) if isinstance(doc, dict) else ""
    questions = sanitize([q for q in (_from_api_item(i) for i in (doc.get("items") or []) if isinstance(i, dict)) if q])
    if not questions:
        raise FormsError("الاستمارة لا تحتوي على أسئلة.")
    return title, questions
