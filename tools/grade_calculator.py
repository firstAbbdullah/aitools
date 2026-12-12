from datetime import datetime

import grade_calc
from tools.base import Tool, ToolResult

FORMATS = {
    "xlsx": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", grade_calc.to_excel),
    "pdf": ("pdf", "application/pdf", grade_calc.to_pdf),
}


class GradeCalculatorTool(Tool):
    def __init__(self):
        super().__init__(
            id="grade_calculator",
            name="حاسبة المعدل والدرجات",
            description="احسب مجموع درجات المواد ونسبتها المئوية وتقديرها، أو المعدل الفصلي والتراكمي من 4 أو من 5 بالساعات المعتمدة، "
                        "مع نتائج فورية أثناء الكتابة وكشف جاهز بصيغة Excel أو PDF.",
            icon="🧮",
            accept=[],
            template="tools/grade_calculator.html",
            max_files=0,
        )

    def context(self):
        return {"gc_letters": grade_calc.scale_table(5), "gc_letters4": grade_calc.scale_table(4),
                "gc_max_rows": grade_calc.MAX_ROWS}

    def process(self, files, options):
        raise grade_calc.CalcError("هذه الأداة لا تحتاج إلى رفع ملفات")

    def action(self, name, payload):
        if name != "calculate":
            raise ValueError("الإجراء غير مدعوم")
        return grade_calc.calculate(payload)

    def export(self, payload, fmt, logo):
        if fmt not in FORMATS:
            raise ValueError("صيغة غير مدعومة")
        ext, media, fn = FORMATS[fmt]
        mode = "grades" if payload.get("mode") == "grades" else "gpa"
        return ToolResult(fn(payload, logo), f"{mode}-report-{datetime.now().strftime('%Y%m%d-%H%M')}.{ext}", media)
