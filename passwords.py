"""Password policy for user accounts and the admin passcode. The same rules run in the browser
(static/js/password_policy.js) for live feedback; the server is the one that decides.

Rules: 8-128 characters with an uppercase letter (A-Z), a lowercase letter (a-z), a digit and a symbol
(any character that is not a letter, a digit or a space), and not an obvious weak password: one character
repeated, a keyboard or alphabet run, a very common password (also with digits or symbols added), the
username itself, or too few different characters.

Messages name the rule that failed and never repeat the password."""
from __future__ import annotations

import re
import unicodedata

MIN_LENGTH = 8
MAX_LENGTH = 128
MIN_UNIQUE = 5  # different characters

RULES = (
    ("length", f"{MIN_LENGTH} خانات على الأقل"),
    ("upper", "حرف إنجليزي كبير (A-Z)"),
    ("lower", "حرف إنجليزي صغير (a-z)"),
    ("digit", "رقم (0-9)"),
    ("symbol", "رمز مثل @ # $ % ! & * ? - _"),
)
RULE_TEXT = dict(RULES)
WEAK = {
    "space": "لا تبدأ كلمة المرور أو تنتهي بمسافة.",
    "repeat": "كلمة المرور تكرر المحرف نفسه أربع مرات متتالية أو أكثر.",
    "unique": f"كلمة المرور تحتوي محارف مختلفة قليلة؛ استخدم {MIN_UNIQUE} محارف مختلفة على الأقل.",
    "common": "كلمة المرور شائعة وسهلة التخمين؛ اختر عبارة خاصة بك.",
    "run": "كلمة المرور معظمها تسلسل سهل التخمين مثل 1234 أو abcd أو qwer.",
    "username": "لا تستخدم اسم المستخدم داخل كلمة المرور.",
}

# very common passwords, compared on their letters only and lower-cased ("P@ssw0rd!" -> "psswrd" is not in it,
# but "Password1!" -> "password" is). Kept short and obvious: a guessable base word, not a dictionary check.
COMMON = frozenset("""
password passw passwd pass pwd secret admin administrator root user guest login welcome hello letmein
qwerty qwertyuiop asdf asdfgh asdfghjkl zxcvbn zxcvbnm qazwsx abc abcd abcdef abcdefg abcdefgh iloveyou loveyou
love monkey dragon master sunshine princess football baseball soccer shadow superman batman trustno starwars
whatever freedom computer internet changeme default test testing temp mypass mypassword access
""".split())

# runs that are easy to type in order: alphabet, digits and the keyboard rows
_RUNS = ("abcdefghijklmnopqrstuvwxyz", "0123456789", "qwertyuiop", "asdfghjkl", "zxcvbnm", "1qaz2wsx3edc")
_REPEAT = re.compile(r"(.)\1{3,}")  # the same character four times in a row


def _is_symbol(ch: str) -> bool:
    return not ch.isalnum() and not ch.isspace() and unicodedata.category(ch)[0] not in ("C",)


def _longest_run(text: str) -> int:
    """Length of the longest piece typed in order (abcd, 4321, qwer...)."""
    seqs = [seq for run in _RUNS for seq in (run, run[::-1])]
    best, i = 0, 0
    while i < len(text):
        j = i + 1
        while j <= len(text) and any(text[i:j] in seq for seq in seqs):
            j += 1
        best = max(best, j - 1 - i)
        i += 1
    return best


def _mostly_run(pw: str) -> bool:
    """The letters and digits are mostly one easy run: "Abcdefg1!" or "Aa@12345678"; "Tamr#1234x" is fine."""
    core = re.sub(r"[^a-z0-9]", "", pw.lower())
    run = _longest_run(core)
    return run >= 4 and run >= 0.6 * len(core)


def check(password: str, username: str = "") -> dict:
    """{"missing": [rule ids not met], "weak": reason or "", "ok": bool, "too_long": bool}."""
    pw = password or ""
    missing = []
    if len(pw) < MIN_LENGTH:
        missing.append("length")
    if not re.search(r"[A-Z]", pw):
        missing.append("upper")
    if not re.search(r"[a-z]", pw):
        missing.append("lower")
    if not any(ch.isdigit() for ch in pw):
        missing.append("digit")
    if not any(_is_symbol(ch) for ch in pw):
        missing.append("symbol")
    too_long = len(pw) > MAX_LENGTH
    weak = ""
    if not missing and not too_long:
        base = re.sub(r"^[^a-z]+|[^a-z]+$", "", pw.lower().replace("@", "a").replace("$", "s"))  # drop number/symbol tails
        letters = re.sub(r"[^a-z]", "", base.replace("0", "o").replace("1", "l"))
        plain = re.sub(r"[^a-z]", "", pw.lower())
        name = (username or "").strip().lower()
        if pw.strip() != pw:
            weak = WEAK["space"]
        elif _REPEAT.search(pw):
            weak = WEAK["repeat"]
        elif len(set(pw)) < MIN_UNIQUE:
            weak = WEAK["unique"]
        elif plain in COMMON or letters in COMMON:
            weak = WEAK["common"]
        elif _mostly_run(pw):
            weak = WEAK["run"]
        elif len(name) >= 3 and name in pw.lower():
            weak = WEAK["username"]
    return {"missing": missing, "weak": weak, "too_long": too_long, "ok": not missing and not weak and not too_long}


def problem(password: str, username: str = "", label: str = "كلمة المرور") -> str | None:
    """The message to show when a password is refused, or None when it is acceptable."""
    res = check(password, username)
    if res["too_long"]:
        return f"طول {label} أكبر من المسموح ({MAX_LENGTH} خانة كحد أقصى)."
    if res["missing"]:
        needs = [RULE_TEXT[k] for k in res["missing"]]
        joined = needs[0] if len(needs) == 1 else "، ".join(needs[:-1]) + " و" + needs[-1]
        return f"لم تُستوفَ شروط {label}؛ المطلوب إضافة: {joined}."
    if res["weak"]:
        return res["weak"]
    return None


def policy() -> dict:
    """What the page needs to show the same rules live."""
    return {"min": MIN_LENGTH, "max": MAX_LENGTH, "unique": MIN_UNIQUE, "rules": [list(r) for r in RULES],
            "weak": WEAK, "common": sorted(COMMON), "runs": list(_RUNS)}
