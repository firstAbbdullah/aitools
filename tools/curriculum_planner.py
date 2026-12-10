from datetime import datetime

import curriculum_planner
import planner_exporters
from tools.base import Tool, ToolResult

FORMATS = {
    "xlsx": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", planner_exporters.to_excel),
    "pdf": ("pdf", "application/pdf", planner_exporters.to_pdf),
}


class CurriculumPlannerTool(Tool):
    def __init__(self):
        super().__init__(
            id="curriculum_planner",
            name="مُوزِّع المنهج والخطط الفصلية",
            description="وزّع دروس المنهج على أسابيع الفصل الدراسي وأيامه بالتاريخ الهجري أو الميلادي، واستخرج الدروس من فهرس الكتاب، وصدّر الخطة جاهزة للطباعة.",
            icon="🗓️",
            accept=[".pdf"],
            template="tools/curriculum_planner.html",
            max_files=1,
        )

    def context(self):
        return {"cp_default_weeks": curriculum_planner.DEFAULT_WEEKS, "cp_max_weeks": curriculum_planner.MAX_WEEKS,
                "cp_max_pages": curriculum_planner.MAX_TOC_PAGES}

    def process(self, files, options):
        return curriculum_planner.build(files, options)

    def action(self, name, payload):
        if name != "weeks":
            raise ValueError("الإجراء غير مدعوم")
        return curriculum_planner.weeks(payload.get("start_date"), payload.get("weeks"), payload.get("calendar"))

    def export(self, payload, fmt, logo):
        if fmt not in FORMATS:
            raise ValueError("صيغة غير مدعومة")
        try:
            plan = curriculum_planner.sanitize_plan(payload)
        except curriculum_planner.AnalysisError as exc:
            raise ValueError(str(exc))
        ext, media, fn = FORMATS[fmt]
        return ToolResult(fn(plan, logo), f"curriculum-plan-{datetime.now().strftime('%Y%m%d-%H%M')}.{ext}", media)
