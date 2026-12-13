import re
from datetime import datetime

import lesson_builder
import exporters
import lesson_exporters
import storage
from tools.base import Tool, ToolResult

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FORMATS = {
    "pptx": ("presentation", "pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    "pdf": ("question-bank", "pdf", "application/pdf"),
    "kahoot": ("kahoot-quiz", "xlsx", XLSX),
    "quizizz": ("quizizz-quiz", "xlsx", XLSX),
    "wordwall": ("wordwall-content", "txt", "text/plain; charset=utf-8"),
}
STEP_MESSAGES = {
    "pptx": "تعذّر إنشاء العرض التقديمي (PowerPoint)؛ يرجى المحاولة مرة أخرى.",
    "pdf": "تعذّر إنشاء ملف PDF؛ تحقق من النصوص ثم أعد المحاولة.",
    "kahoot": "تعذّر إنشاء ملف Excel لمسابقة Kahoot؛ يرجى المحاولة مرة أخرى.",
    "quizizz": "تعذّر إنشاء ملف Excel لمسابقة Quizizz؛ يرجى المحاولة مرة أخرى.",
    "wordwall": "تعذّر إنشاء ملف محتوى Wordwall؛ يرجى المحاولة مرة أخرى.",
}


def _usable_logo(logo: bytes | None) -> bytes | None:
    """A logo that cannot be opened as an image must not cost the teacher the whole file: log it and go on without it."""
    if not logo:
        return None
    try:
        exporters._logo_image(logo, 50, 50)
        return logo
    except Exception as exc:
        storage.log_error("lesson_builder.logo", exc, {"bytes": len(logo)})
        return None


def _check_pdf_fonts() -> None:
    try:
        exporters._register_fonts()
    except Exception as exc:
        storage.log_error("lesson_builder.fonts", exc, {"dir": str(exporters.FONT_DIR)})
        raise ValueError("تعذّر تحميل الخط العربي (Amiri) اللازم لملف PDF؛ يرجى إبلاغ إدارة المنصة.") from exc


class LessonBuilderTool(Tool):
    def __init__(self):
        super().__init__(
            id="lesson_builder",
            name="مُعدّ الدروس والعروض والأنشطة التفاعلية",
            description="ارفع كتابًا أو مذكرة PDF واحصل على بنك أسئلة بإجاباته، وعرض تقديمي، ومسابقات تفاعلية، واستراتيجيات تدريس جاهزة للتنفيذ.",
            icon="📚",
            accept=[".pdf"],
            template="tools/lesson_builder.html",
            max_files=1,
        )

    def context(self):
        return {"lesson_max_pages": lesson_builder.MAX_PAGES}

    def process(self, files, options):
        return lesson_builder.build(files, options)

    def export(self, payload, fmt, logo):
        if fmt not in FORMATS:
            raise ValueError("صيغة غير مدعومة")
        if not isinstance(payload.get("pack"), dict):
            raise ValueError("لا توجد بيانات درس للتصدير؛ أعد إعداد المحتوى أولًا ثم اختر صيغة التصدير.")
        pack = lesson_builder.normalize(payload.get("pack") or {})
        meta = (payload.get("pack") or {}).get("meta")
        pack["meta"] = dict(meta) if isinstance(meta, dict) else {}
        for key, limit in (("organization", 120), ("author", 80)):
            pack["meta"][key] = re.sub(r"\s+", " ", str(payload.get(key) or "")).strip()[:limit]
        if not (pack["mcq"] or pack["slides"] or pack["quiz"]):
            raise ValueError("لا توجد أسئلة أو شرائح للتصدير؛ أعد إعداد المحتوى أولًا.")
        title = re.sub(r"\s+", " ", str(payload.get("title") or "")).strip()[:150]
        if fmt in ("kahoot", "quizizz") and not pack["quiz"]:
            raise ValueError("لا توجد أسئلة مسابقات للتصدير؛ أضف أسئلة اختيار من متعدد أو وسّع نطاق الصفحات.")
        logo = _usable_logo(logo) if fmt in ("pptx", "pdf") else None
        if fmt == "pdf":
            _check_pdf_fonts()
        try:
            if fmt == "pptx":
                data = lesson_exporters.to_pptx(pack, logo, title)
            elif fmt == "pdf":
                data = lesson_exporters.to_pdf(pack, logo, title)
            else:
                data = {"kahoot": lesson_exporters.to_kahoot, "quizizz": lesson_exporters.to_quizizz,
                        "wordwall": lesson_exporters.to_wordwall}[fmt](pack)
        except Exception as exc:  # the real cause goes to the server log; the teacher gets a sentence about this step
            storage.log_error(f"lesson_builder.export.{fmt}", exc, {"mcq": len(pack["mcq"]), "slides": len(pack["slides"]),
                                                                     "quiz": len(pack["quiz"]), "logo": bool(logo)})
            raise ValueError(STEP_MESSAGES[fmt]) from exc
        stem, ext, media = FORMATS[fmt]
        return ToolResult(data, f"{stem}-{datetime.now().strftime('%Y%m%d-%H%M')}.{ext}", media)
