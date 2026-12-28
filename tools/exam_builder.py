import exam_builder
from tools.base import Tool, ToolResult


class ExamBuilderTool(Tool):
    def __init__(self):
        super().__init__(
            id="exam_builder",
            name="معد الأسئلة",
            description="ارفع نموذج الاختبار المعتمد في مدرستك، واكتب الأسئلة أو أملِها بصوتك: اختيار من متعدد "
                        "وصح وخطأ ومقالي، فتُرتَّب وتُرقَّم في النموذج نفسه، وتنزّله Word أو PDF.",
            icon="📝",
            accept=[".docx"],
            template="tools/exam_builder.html",
            max_files=1,
            max_mb=exam_builder.MAX_MB,
        )

    def context(self):
        return {"eb_max_mb": exam_builder.MAX_MB, "eb_kinds": exam_builder.KINDS,
                "eb_instructions": exam_builder.INSTRUCTIONS, "eb_closing": exam_builder.CLOSING, "eb_headers": exam_builder.HEADERS,
                "eb_limits": {"parts": exam_builder.MAX_PARTS, "items": exam_builder.MAX_ITEMS,
                              "choices": exam_builder.MAX_CHOICES, "lines": exam_builder.MAX_LINES,
                              "text": exam_builder.MAX_TEXT, "choice": exam_builder.MAX_CHOICE}}

    def spool_dir(self):
        exam_builder.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        return exam_builder.CACHE_DIR

    def process(self, files, options):
        return exam_builder.start(files, options)

    def action(self, name, payload):
        if name == "build":
            return exam_builder.build(payload)
        raise ValueError("الإجراء غير مدعوم")

    def preview(self, payload):
        path, name, _media, _summary = exam_builder.output(payload, "pdf")
        return ToolResult(b"", name, "application/pdf", path=path)

    def export(self, payload, fmt, logo):
        path, name, media, summary = exam_builder.output(payload, fmt)
        return ToolResult(b"", name, media, summary=summary, path=path)
