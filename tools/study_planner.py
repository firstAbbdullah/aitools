from datetime import datetime

import study_planner
from tools.base import Tool, ToolResult

FORMATS = {
    "xlsx": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", study_planner.to_excel),
    "pdf": ("pdf", "application/pdf", study_planner.to_pdf),
}


class StudyPlannerTool(Tool):
    def __init__(self):
        super().__init__(
            id="study_planner",
            name="مخطط جدول الاختبارات والمهام الدراسية",
            description="رتّب اختباراتك حسب التاريخ والوقت مع تمييز القريب منها، وتابع مهامك الدراسية بالأولوية وتاريخ الاستحقاق، "
                        "ثم صدّر الجدول والقائمة بصيغة Excel أو PDF جاهزة للطباعة.",
            icon="📅",
            accept=[],
            template="tools/study_planner.html",
            max_files=0,
        )

    def context(self):
        return {"sp_priority": study_planner.PRIORITY, "sp_kinds": study_planner.EXAM_KINDS, "sp_max": study_planner.MAX_ITEMS}

    def process(self, files, options):
        raise study_planner.PlannerError("هذه الأداة لا تحتاج إلى رفع ملفات")

    def action(self, name, payload):
        if name != "plan":
            raise ValueError("الإجراء غير مدعوم")
        return study_planner.plan(payload)

    def export(self, payload, fmt, logo):
        if fmt not in FORMATS:
            raise ValueError("صيغة غير مدعومة")
        ext, media, fn = FORMATS[fmt]
        return ToolResult(fn(payload, logo), f"study-plan-{datetime.now().strftime('%Y%m%d-%H%M')}.{ext}", media)
