"""Who a tool is for. The home page shows each user the tools of their kind of work first and hides the rest
(hidden, never blocked: «عرض كل الأدوات» and the quick-jump palette, Ctrl+K, reach every tool)."""

AUDIENCES = (("teacher", "معلم أو مدرب"), ("student", "طالب"), ("staff", "موظف أو إداري"))
# the sign-up asks معلم or مدرب apart: the same tools (a trainer is shown the teacher's), the trainer with an institute's words
# (طالب and موظف are no longer offered: the platform is for teachers and trainers; a saved one is dropped)
CHOICES = ("teacher", "trainer")
TEACHING = ("teacher", "trainer")
LABELS = dict(AUDIENCES) | {"all": "كل الأدوات"}

_EVERYONE = {k for k, _ in AUDIENCES}
_FILES = {"pdf_ocr", "pdf_splitter", "doc_convert", "images_pdf", "pdf_merge", "pdf_compress", "pdf_stamp",
          "pdf_images", "office_pdf", "pdf_tables", "pdf_sign"}

TOOLS: dict[str, set[str]] = {
    "portfolio": {"teacher"},
    "trainer_schedule": {"teacher", "staff"},
    "lesson_builder": {"teacher"},
    "curriculum_planner": {"teacher"},
    "class_activities": {"teacher"},
    "exam_builder": {"teacher"},
    "slides_template": {"teacher"},
    "grade_calculator": {"teacher", "student"},
    "study_timer": {"student"},
    "study_planner": {"student"},
    "data_cleaner": _EVERYONE,  # the data organiser is for everyone
    **{t: _EVERYONE for t in _FILES},
}


# a school teacher has no trainers to schedule: that tool is an institute's (its staff still find it under «كل الأدوات»)
INSTITUTE_ONLY = {"trainer_schedule"}


def of(tool_id: str, kind: str = "") -> str:
    """The audiences of a tool, space separated, for the card's data-aud attribute (a new tool: everyone).
    kind: the account's 'school' or 'institute' (terms.current()), which moves an institute's tool out of a school
    teacher's first tools."""
    got = TOOLS.get(tool_id, _EVERYONE)
    if kind == "school" and tool_id in INSTITUTE_ONLY:
        got = got - {"teacher"}
    return " ".join(sorted(got))


# the home page's category chips: what a tool works on (a tool may sit in two)
CATEGORIES = (("teach", "التدريس والصفوف"), ("pdf", "ملفات PDF"), ("office", "Word و Excel والعروض"), ("study", "الدراسة والتنظيم"))
_CATS: dict[str, set[str]] = {
    "portfolio": {"teach"}, "lesson_builder": {"teach"}, "curriculum_planner": {"teach"}, "class_activities": {"teach"},
    "exam_builder": {"teach", "office"}, "slides_template": {"teach", "office"}, "trainer_schedule": {"teach", "study"},
    "grade_calculator": {"teach", "study"}, "study_timer": {"study"}, "study_planner": {"study"},
    "data_cleaner": {"office"}, "doc_convert": {"office", "pdf"}, "office_pdf": {"office", "pdf"}, "pdf_tables": {"pdf", "office"},
    "pdf_ocr": {"pdf"}, "pdf_splitter": {"pdf"}, "images_pdf": {"pdf"}, "pdf_merge": {"pdf"}, "pdf_compress": {"pdf"},
    "pdf_stamp": {"pdf"}, "pdf_images": {"pdf"}, "pdf_sign": {"pdf"},
}


def cats(tool_id: str) -> str:
    """The categories of a tool, space separated, for the card's data-cat attribute (a new tool: PDF files)."""
    return " ".join(sorted(_CATS.get(tool_id, {"pdf"})))
