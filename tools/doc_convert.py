import doc_convert
from tools.base import Tool, ToolResult


class DocConvertTool(Tool):
    def __init__(self):
        super().__init__(
            id="doc_convert",
            name="تحويل Word و PDF",
            description="حوّل ملفات Word إلى PDF بتنسيقها كما هو، أو حوّل ملف PDF إلى مستند Word قابل للتعديل "
                        "بنصّه العربي وجداوله وصوره، وعاين الناتج قبل التنزيل.",
            icon="🔁",
            accept=[".docx", ".doc", ".pdf"],
            template="tools/doc_convert.html",
            max_files=doc_convert.MAX_FILES,
            max_mb=doc_convert.MAX_MB,
        )

    def context(self):
        return {"dc_max_mb": doc_convert.MAX_MB, "dc_max_files": doc_convert.MAX_FILES,
                "dc_max_pages": doc_convert.MAX_PDF_PAGES, "dc_word_ready": doc_convert.word_available()}

    def spool_dir(self):
        doc_convert.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        return doc_convert.CACHE_DIR

    def process(self, files, options):
        return doc_convert.start(files, options)

    def preview(self, payload):
        path, name = doc_convert.preview(payload)
        return ToolResult(b"", name, "application/pdf", path=path)

    def export(self, payload, fmt, logo):
        if fmt in ("pdf", "docx"):
            path, name, media = doc_convert.output(payload)
            if not name.lower().endswith("." + fmt):
                raise ValueError("صيغة غير مدعومة لهذا الملف.")
            return ToolResult(b"", name, media, summary=doc_convert.summary(payload), path=path)
        if fmt == "zip":
            path, name, files = doc_convert.zip_all(payload)
            return ToolResult(b"", name, "application/zip", parts=files, summary=doc_convert.summary(payload, True),
                              path=path)
        raise ValueError("صيغة غير مدعومة؛ التنزيل بصيغة PDF أو Word أو حزمة ZIP لعدة ملفات.")
