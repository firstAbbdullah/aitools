import re
from datetime import datetime

import lesson_builder
import lesson_exporters
from tools.base import Tool, ToolResult

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FORMATS = {
    "pptx": ("presentation", "pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    "pdf": ("question-bank", "pdf", "application/pdf"),
    "kahoot": ("kahoot-quiz", "xlsx", XLSX),
    "quizizz": ("quizizz-quiz", "xlsx", XLSX),
    "wordwall": ("wordwall-content", "txt", "text/plain; charset=utf-8"),
}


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
        pack = lesson_builder.normalize(payload.get("pack") or {})
        meta = (payload.get("pack") or {}).get("meta")
        pack["meta"] = dict(meta) if isinstance(meta, dict) else {}
        for key, limit in (("organization", 120), ("author", 80)):
            pack["meta"][key] = re.sub(r"\s+", " ", str(payload.get(key) or "")).strip()[:limit]
        if not (pack["mcq"] or pack["slides"] or pack["quiz"]):
            raise ValueError("لا توجد بيانات للتصدير")
        title = re.sub(r"\s+", " ", str(payload.get("title") or "")).strip()[:150]
        if fmt == "pptx":
            data = lesson_exporters.to_pptx(pack, logo, title)
        elif fmt == "pdf":
            data = lesson_exporters.to_pdf(pack, logo, title)
        elif fmt in ("kahoot", "quizizz") and not pack["quiz"]:
            raise ValueError("لا توجد أسئلة مسابقات للتصدير")
        else:
            data = {"kahoot": lesson_exporters.to_kahoot, "quizizz": lesson_exporters.to_quizizz,
                    "wordwall": lesson_exporters.to_wordwall}[fmt](pack)
        stem, ext, media = FORMATS[fmt]
        return ToolResult(data, f"{stem}-{datetime.now().strftime('%Y%m%d-%H%M')}.{ext}", media)
