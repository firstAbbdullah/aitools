from datetime import datetime

import analyzer
import branding
import exporters
from tools.base import Tool, ToolResult

MEDIA = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}


class TrainerScheduleTool(Tool):
    def __init__(self):
        super().__init__(
            id="trainer_schedule",
            name="تنظيم وتقسيم جداول المدربين",
            description="ارفع الجدول العام للتخصصات (Excel أو PDF أو صورة) واحصل على جدول مستقل ومنسق لكل مدرب جاهز للطباعة.",
            icon="🗓️",
            accept=[".xlsx", ".xls", ".pdf", ".png", ".jpg", ".jpeg", ".webp"],
            template="tools/trainer_schedule.html",
            max_mb=20,  # up to 10 files, each read whole into memory
        )

    def process(self, files, options):
        return analyzer.analyze(files)

    def export(self, payload, fmt, logo):
        entries = analyzer.sanitize(payload.get("entries"))
        if not entries:
            raise ValueError("لا توجد بيانات للتصدير")
        title = str(payload.get("title") or exporters.TITLE)[:120]
        ident = branding.Identity.from_payload(payload, title)  # a field left out of the request: the profile's
        org, author = ident.organization[:120], ident.author[:80]
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        if fmt == "xlsx":
            data = exporters.to_excel(entries, logo, title, org, author)
        elif fmt == "pdf":
            data = exporters.to_pdf(entries, logo, title, org, author)
        else:
            raise ValueError("صيغة غير مدعومة")
        found = analyzer.conflicts(entries)
        trainers = len({e["trainer"] for e in entries})
        summary = {"facts": [("الحصص", str(len(entries))), ("المدربون", str(trainers))],
                   "warnings": [f"يوجد {len(found)} تعارض في أوقات المدربين، وهي مظللة في الملف."] if found else []}
        return ToolResult(data, f"trainer-schedules-{stamp}.{fmt}", MEDIA[fmt], summary=summary)
