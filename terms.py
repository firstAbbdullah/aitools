"""The words of the classes area for each kind of account. In an institute (معهد أو مركز تدريب) the teacher is a
trainer, the students are trainees and a grade is a course; in a school the words are only the school's (no «أو مدرب»,
no «أو الدورات»). One list of rules, used by the PDFs here and sent to the pages (static/js/terms.js), so a page and its
file always say the same thing. Accounts in neither keep the platform's general words.

The kind of the signed-in account is kept per request (auth.current_user sets UID), so a PDF made deep inside a tool
knows it without being passed it."""
import re
from contextvars import ContextVar

UID: ContextVar[int | None] = ContextVar("terms_uid", default=None)
_KIND: ContextVar[tuple | None] = ContextVar("terms_kind", default=None)

AR = "\u0621-\u065F\u0670-\u06D3\u06FA-\u06FF"  # letters and marks only: ، ؛ ؟ end a word
# whole phrases first: agreement after «الصف» (masculine) becomes «الدورة» (feminine), and the roles
INSTITUTE_PHRASES = [
    ("الموجّه الطلابي", "منسق شؤون المتدربين"), ("الموجه الطلابي", "منسق شؤون المتدربين"),
    ("المرشد الطلابي", "منسق شؤون المتدربين"), ("مرشد طلابي", "منسق شؤون المتدربين"),
    ("أولياء الأمور", "المتدربين"), ("ولي الأمر", "المتدرب"), ("وليّ الأمر", "المتدرب"),
    ("الصفوف أو الشُّعب أو الدورات", "الدورات أو المجموعات"), ("الصفوف أو الشعب أو الدورات", "الدورات أو المجموعات"),
    ("الصفوف أو الشُّعب", "الدورات أو المجموعات"), ("الصفوف والشعب", "الدورات والمجموعات"),
    ("للمعلم والمدرب", "للمدرب"), ("المعلم والمدرب", "المدرب"), ("معلم أو مدرب", "مدرب"), ("المعلمين والمدربين", "المدربين"),
    ("معلم المادة", "المدرب"), ("معلّم المادة", "المدرب"), ("معلمي المادة", "المدربين"),
    ("هذا الصف", "هذه الدورة"), ("ذلك الصف", "تلك الدورة"), ("صف واحد", "دورة واحدة"), ("صفًا واحدًا", "دورةً واحدة"),
    ("الصف المؤرشف", "الدورة المؤرشفة"), ("صف مؤرشف", "دورة مؤرشفة"), ("الصف الجديد", "الدورة الجديدة"),
    ("صف جديد", "دورة جديدة"), ("الصف الحالي", "الدورة الحالية"), ("الصف نفسه", "الدورة نفسها"),
    ("الصف كله", "الدورة كلها"), ("صفان", "دورتان"), ("صفّان", "دورتان"),
    ("الصف الدراسي", "الدورة"), ("العام الدراسي", "العام التدريبي"), ("الفصل الدراسي", "الفصل التدريبي"),
    ("الفصول الدراسية", "الفصول التدريبية"), ("التقويم الدراسي", "التقويم التدريبي"), ("اليوم الدراسي", "اليوم التدريبي"),
    ("أيام الدراسة", "أيام التدريب"), ("عام دراسي", "عام تدريبي"), ("أسبوعًا دراسيًا", "أسبوعًا تدريبيًا"),
    ("فصل دراسي", "فصل تدريبي"), ("فصلًا دراسيًا", "فصلًا تدريبيًا"),
    ("مدير المدرسة", "مدير المعهد"), ("الطالب المثالي", "المتدرب المثالي"), ("الطالبة المثالية", "المتدربة المثالية"),
    ("لوحة شرف الصف", "لوحة شرف الدورة"), ("صف تدرّسه", "دورة تدرّسها"), ("صف تدرسه", "دورة تدرسها"),
    ("الصف الأول", "الدورة الأولى"), ("الصف الثاني", "الدورة الثانية"),
    ("لهذا الصف", "لهذه الدورة"), ("بهذا الصف", "بهذه الدورة"), ("وهذا الصف", "وهذه الدورة"), ("فهذا الصف", "فهذه الدورة"),
    ("الصف غير موجود", "الدورة غير موجودة"), ("المدرسة غير موجودة", "المعهد غير موجود"),
    ("أرجعه من الأرشيف لتعدّل فيه", "أرجعها من الأرشيف لتعدّل فيها"), ("افتح الصف لتجد أدواته", "افتح الدورة لتجد أدواتها"),
    ("حُذف الصف", "حُذفت الدورة"), ("حذف الصف أو", "حُذفت الدورة أو"), ("صفًا أو أرشفه", "دورةً أو أرشفها"),
    ("يوجد طلاب", "يوجد متدربون"), ("الطلاب المشمولون", "المتدربون المشمولون"),
    ("مثال: أول متوسط، أو شعبة أ، أو دورة الإسعافات", "مثال: دورة الإسعافات، أو مجموعة أ"),
]
# «طلاب الصف» is «متدربي الدورة» (a noun before a definite one loses its ن)
INSTITUTE_CONSTRUCT = {"طلاب": "متدربي", "معلمين": "مدربي", "طالبين": "متدربي"}
# single words (after an optional و/ف/ب/ل/ك and «ال»); «لل» is handled as ل + ال
INSTITUTE_WORDS = {
    "طالب": "متدرب", "طالبة": "متدربة", "طلاب": "متدربين", "طالبات": "متدربات", "طالبان": "متدربان",
    "طالبين": "متدربين", "طالبَين": "متدربَين", "طالبًا": "متدربًا", "طالبا": "متدربا", "طلابه": "متدربيه",
    "طلابك": "متدربيك", "طلابي": "متدربيّ", "طلابها": "متدربيها", "طلابهم": "متدربيهم", "طالبتان": "متدربتان",
    "صف": "دورة", "صفّ": "دورة", "صفوف": "دورات", "صفوفي": "دوراتي", "صفوفك": "دوراتك", "صفوفه": "دوراته",
    "صفوفًا": "دوراتٍ", "صفًا": "دورةً", "صفا": "دورة", "صفي": "دورتي", "صفّي": "دورتي", "صفك": "دورتك", "صفه": "دورته",
    "صفها": "دورتها", "صفين": "دورتين",
    "معلم": "مدرب", "معلّم": "مدرّب", "معلمة": "مدربة", "معلمين": "مدربين", "معلمون": "مدربون", "معلمك": "مدربك",
    "معلمه": "مدربه", "معلمو": "مدربو", "معلمي": "مدربي", "معلمات": "مدربات", "معلمًا": "مدربًا", "معلما": "مدربا",
    "مدرسة": "معهد", "مدرستي": "معهدي", "مدرستك": "معهدك", "مدرسته": "معهده", "مدرستها": "معهدها", "مدارس": "معاهد",
    "دراسي": "تدريبي", "دراسية": "تدريبية", "دراسيًا": "تدريبيًا",
}
SCHOOL_PHRASES = [  # inside a school: the school's words only
    ("مثال: أول متوسط، أو شعبة أ، أو دورة الإسعافات", "مثال: أول متوسط، أو شعبة أ"),
    ("الصفوف أو الشُّعب أو الدورات", "الصفوف أو الشُّعب"), ("الصفوف أو الشعب أو الدورات", "الصفوف أو الشُّعب"),
    ("للمعلم والمدرب", "للمعلم"), ("المعلم والمدرب", "المعلم"), ("معلم أو مدرب", "معلم"), ("المعلمين والمدربين", "المعلمين"),
    ("المعلمون والمدربون", "المعلمون"), ("أو الدورات", ""), ("أو الدورة", ""), ("الصف أو الدورة", "الصف"),
    ("المتدربين أو الطلاب", "الطلاب"), ("الطلاب أو المتدربين", "الطلاب"), ("الطالب أو المتدرب", "الطالب"),
]

_PRE = "(?:[وف]?(?:[بك]?ال|لل|[بلك])?|[وف])"


def _compile():
    rules = {}
    words = "|".join(sorted(map(re.escape, INSTITUTE_WORDS), key=len, reverse=True))
    construct = [(re.compile(rf"(?<![{AR}])([وف]?[بلك]?){a}(?= ال)"), rf"\g<1>{b}") for a, b in INSTITUTE_CONSTRUCT.items()]
    # «الطلاب يحلّون» → «المتدربون يحلّون» (the subject before its verb)
    construct.append((re.compile(rf"(?<![{AR}])([وف]?)الطلاب(?= [يت][{AR}]*ون(?![{AR}]))"), r"\g<1>المتدربون"))
    rules["institute"] = ([(re.compile(rf"(?<![{AR}]){re.escape(a)}(?![{AR}])"), b) for a, b in INSTITUTE_PHRASES] + construct,
                          re.compile(rf"(?<![{AR}])({_PRE})({words})(?![{AR}])"))
    rules["school"] = ([(re.compile(rf"\s?(?<![{AR}]){re.escape(a)}(?![{AR}])" if not b else rf"(?<![{AR}]){re.escape(a)}(?![{AR}])"), b)
                        for a, b in SCHOOL_PHRASES], None)
    return rules


RULES = _compile()


def _word(m: re.Match) -> str:
    pre, w = m.group(1), m.group(2)
    return pre + INSTITUTE_WORDS[w]


def apply(text: str, kind: str | None = None) -> str:
    """The text in the words of `kind` ('institute', 'school'; the current account's when None)."""
    kind = current() if kind is None else kind
    if not text or kind not in RULES or not isinstance(text, str):
        return text
    phrases, words = RULES[kind]
    for rx, b in phrases:
        text = rx.sub(b, text)
    if words is not None:
        text = words.sub(_word, text)
    return text


def current() -> str:
    """The kind of the signed-in account of this request: 'institute', 'school' or ''."""
    uid = UID.get()
    if not uid:
        return ""
    got = _KIND.get()
    if got and got[0] == uid:
        return got[1]
    import billing
    try:
        kind = billing.kind_for(uid)
    except Exception:
        kind = ""
    _KIND.set((uid, kind))
    return kind


def for_js() -> dict:
    """The same rules for static/js/terms.js."""
    return {"ar": AR, "pre": _PRE, "institute": {"phrases": INSTITUTE_PHRASES, "construct": INSTITUTE_CONSTRUCT,
                                                 "words": INSTITUTE_WORDS}, "school": {"phrases": SCHOOL_PHRASES}}
