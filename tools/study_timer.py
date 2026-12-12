from datetime import datetime

import study_timer
from tools.base import Tool, ToolResult

FORMATS = {
    "xlsx": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", study_timer.to_excel),
    "pdf": ("pdf", "application/pdf", study_timer.to_pdf),
}


class StudyTimerTool(Tool):
    def __init__(self):
        super().__init__(
            id="study_timer",
            name="مؤقت مذاكرة",
            description="مؤقت تركيز واستراحات قابل للضبط (25 أو 50 دقيقة أو مدة تختارها) مع تنبيه صوتي ومرئي، "
                        "وسجل لجلسات اليوم حسب الموضوع يُصدَّر بصيغة Excel أو PDF.",
            icon="⏱️",
            accept=[],
            template="tools/study_timer.html",
            max_files=0,
        )

    def context(self):
        return {"st_defaults": study_timer.DEFAULTS, "st_limits": study_timer.LIMITS, "st_presets": study_timer.PRESETS}

    def process(self, files, options):
        raise study_timer.TimerError("هذه الأداة لا تحتاج إلى رفع ملفات")

    def action(self, name, payload):
        if name != "summary":
            raise ValueError("الإجراء غير مدعوم")
        return study_timer.summary(payload)

    def export(self, payload, fmt, logo):
        if fmt not in FORMATS:
            raise ValueError("صيغة غير مدعومة")
        ext, media, fn = FORMATS[fmt]
        return ToolResult(fn(payload, logo), f"study-log-{datetime.now().strftime('%Y%m%d-%H%M')}.{ext}", media)
