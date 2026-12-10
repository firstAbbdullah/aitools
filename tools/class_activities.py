from datetime import datetime

import activity_exporters
import class_activities
from tools.base import Tool, ToolResult

FORMATS = {
    "pdf": ("pdf", "application/pdf", activity_exporters.to_pdf),
    "xlsx": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", activity_exporters.to_excel),
}


class ClassActivitiesTool(Tool):
    def __init__(self):
        super().__init__(
            id="class_activities",
            name="مُعدّ أنشطة الصف والمجموعات",
            description="حوّل نص الدرس أو ملف PDF إلى بطاقات مراجعة للقص، وتحدٍّ للمجموعات بجدول نقاط، ونشاط صح أم خطأ وربط مفاهيم، مع دليل تنفيذ للمعلم.",
            icon="🧩",
            accept=[".pdf"],
            template="tools/class_activities.html",
            max_files=1,
        )

    def context(self):
        return {"ca_max_pages": class_activities.MAX_PAGES}

    def process(self, files, options):
        return class_activities.build(files, options)

    def action(self, name, payload):
        if name != "generate":
            raise ValueError("الإجراء غير مدعوم")
        return class_activities.from_text(payload)

    def export(self, payload, fmt, logo):
        if fmt not in FORMATS:
            raise ValueError("صيغة غير مدعومة")
        pack = class_activities.normalize(payload.get("pack") or {})
        if not (pack["cards"] or pack["rounds"] or pack["true_false"] or pack["matching"]):
            raise ValueError("لا توجد أنشطة للتصدير")
        ext, media, fn = FORMATS[fmt]
        return ToolResult(fn(pack, logo), f"class-activities-{datetime.now().strftime('%Y%m%d-%H%M')}.{ext}", media)
