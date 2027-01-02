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
    "waiting_class": {"teacher"},
    "robot_maze": {"teacher"},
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


# the home page's chips: the job a tool does for the teacher (a tool may sit in two; the first is the one its card names)
CATEGORIES = (("prep", "أجهّز درسي"), ("assess", "أقيّم طلابي"), ("record", "أوثّق إنجازي"), ("files", "أرتّب ملفاتي"), ("time", "أنظّم وقتي"))
_CATS: dict[str, tuple[str, ...]] = {
    "portfolio": ("record",), "lesson_builder": ("prep",), "curriculum_planner": ("prep", "time"), "class_activities": ("prep",), "waiting_class": ("prep",), "robot_maze": ("prep",),
    "slides_template": ("prep",), "exam_builder": ("assess", "prep"), "grade_calculator": ("assess",),
    "trainer_schedule": ("time",), "study_timer": ("time",), "study_planner": ("time",),
    "data_cleaner": ("files",), "doc_convert": ("files",), "office_pdf": ("files",), "pdf_tables": ("files",),
    "pdf_ocr": ("files",), "pdf_splitter": ("files",), "images_pdf": ("files", "record"), "pdf_merge": ("files", "record"),
    "pdf_compress": ("files",), "pdf_stamp": ("files",), "pdf_images": ("files",), "pdf_sign": ("files", "record"),
}


def job(tool_id: str) -> tuple[str, str]:
    """The job a tool's card and page name: its key and its label (a new tool: arranging files)."""
    key = _CATS.get(tool_id, ("files",))[0]
    return key, dict(CATEGORIES)[key]


def cats(tool_id: str) -> str:
    """The categories of a tool, space separated, for the card's data-cat attribute (a new tool: arranging files)."""
    return " ".join(_CATS.get(tool_id, ("files",)))
