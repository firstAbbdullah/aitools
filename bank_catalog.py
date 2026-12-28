"""The curriculum a subject can be tied to: a grade of the Saudi general education and a subject of it. A tied
subject sees «بنك منجزي» (what the admin publishes for it) and its school's bank; a key is «m2:science»."""

GRADES = {
    "p1": "الصف الأول الابتدائي", "p2": "الصف الثاني الابتدائي", "p3": "الصف الثالث الابتدائي",
    "p4": "الصف الرابع الابتدائي", "p5": "الصف الخامس الابتدائي", "p6": "الصف السادس الابتدائي",
    "m1": "الصف الأول المتوسط", "m2": "الصف الثاني المتوسط", "m3": "الصف الثالث المتوسط",
    "s1": "الصف الأول الثانوي", "s2": "الصف الثاني الثانوي", "s3": "الصف الثالث الثانوي",
}
STAGES = {"p": "المرحلة الابتدائية", "m": "المرحلة المتوسطة", "s": "المرحلة الثانوية"}

_COMMON = {"quran": "القرآن الكريم", "islamic": "الدراسات الإسلامية", "math": "الرياضيات", "english": "اللغة الإنجليزية",
           "digital": "المهارات الرقمية", "art": "التربية الفنية", "pe": "التربية البدنية والدفاع عن النفس"}
SUBJECTS = {
    "p": {**_COMMON, "arabic": "لغتي", "science": "العلوم", "social": "الدراسات الاجتماعية", "life": "المهارات الحياتية والأسرية"},
    "m": {**_COMMON, "arabic": "لغتي الخالدة", "science": "العلوم", "social": "الدراسات الاجتماعية",
          "critical": "التفكير الناقد", "life": "المهارات الحياتية والأسرية"},
    "s": {"quran": "القرآن الكريم", "tawheed": "التوحيد", "fiqh": "الفقه", "hadith": "الحديث", "tafseer": "التفسير",
          "arabic": "الكفايات اللغوية", "math": "الرياضيات", "physics": "الفيزياء", "chemistry": "الكيمياء",
          "biology": "الأحياء", "earth": "علم الأرض والفضاء", "ecology": "علم البيئة", "english": "اللغة الإنجليزية",
          "history": "التاريخ", "geography": "الجغرافيا", "social": "الدراسات الاجتماعية", "digital": "التقنية الرقمية",
          "cs": "علوم الحاسب والهندسة", "ai": "الذكاء الاصطناعي", "critical": "التفكير الناقد", "finance": "الإدارة المالية",
          "life": "المهارات الحياتية", "career": "التربية المهنية", "law": "مبادئ القانون", "health": "التربية الصحية والبدنية"},
}


def subjects_of(grade: str) -> dict:
    return SUBJECTS.get(grade[:1], {}) if grade in GRADES else {}


def valid(key: str) -> bool:
    grade, _, subject = (key or "").partition(":")
    return subject in subjects_of(grade)


def label(key: str) -> str:
    """«العلوم — الصف الثاني المتوسط», or '' for a key the list lacks."""
    if not valid(key):
        return ""
    grade, _, subject = key.partition(":")
    return f"{subjects_of(grade)[subject]} — {GRADES[grade]}"


def for_page() -> dict:
    """What the pickers show: the grades by stage, and the subjects of each grade."""
    return {"stages": STAGES, "grades": GRADES, "subjects": {g: subjects_of(g) for g in GRADES}}
