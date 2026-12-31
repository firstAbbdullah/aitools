from datetime import datetime

import data_cleaner
from tools.base import Tool, ToolResult

MEDIA = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
}


class DataCleanerTool(Tool):
    def __init__(self):
        super().__init__(
            id="data_cleaner",
            name="مُنظّم ومُنسّق بيانات Excel و CSV",
            description="ارفع جدول Excel أو CSV لتنظيفه: حذف الصفوف الفارغة والمكررة، وتوحيد المسافات والأرقام والجوالات والتواريخ، "
                        "واختيار الأعمدة وترتيبها وفرزها، ثم صدّره Excel منسقًا من اليمين لليسار أو CSV يعمل مباشرة في Excel.",
            icon="🧹",
            accept=[".xlsx", ".xls", ".csv"],
            template="tools/data_cleaner.html",
            max_files=1,
            max_mb=20,  # a sheet is read whole into memory, where it takes many times its size
        )

    def context(self):
        return {"dc_max_rows": data_cleaner.MAX_ROWS, "dc_preview_rows": data_cleaner.PREVIEW_ROWS}

    def process(self, files, options):
        return data_cleaner.build(files, options)

    def action(self, name, payload):
        if name != "preview":
            raise ValueError("الإجراء غير مدعوم")
        return data_cleaner.preview_action(payload)

    def export(self, payload, fmt, logo):
        if fmt not in MEDIA:
            raise ValueError("صيغة غير مدعومة")
        content, ext, summary = data_cleaner.export_with_summary(payload, fmt, logo)
        return ToolResult(content, f"cleaned-data-{datetime.now().strftime('%Y%m%d-%H%M')}.{ext}", MEDIA[ext], summary=summary)
