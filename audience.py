"""Who a tool is for. The home page shows each user the tools of their kind of work first and hides the rest
(hidden, never blocked: «عرض كل الأدوات» and the quick-jump palette, Ctrl+K, reach every tool)."""

AUDIENCES = (("teacher", "معلم أو مدرب"), ("student", "طالب"), ("staff", "موظف أو إداري"))
CHOICES = tuple(k for k, _ in AUDIENCES) + ("all",)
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


def of(tool_id: str) -> str:
    """The audiences of a tool, space separated, for the card's data-aud attribute (a new tool: everyone)."""
    return " ".join(sorted(TOOLS.get(tool_id, _EVERYONE)))
