import pdf_splitter
from tools.base import Tool, ToolResult


class PdfSplitterTool(Tool):
    def __init__(self):
        super().__init__(
            id="pdf_splitter",
            name="مُقسِّم ملفات PDF",
            description="ارفع ملف PDF واختر صفحاته بالنقر على المصغّرات أو بكتابة النطاقات، ثم ادمجها بالترتيب الذي تريده في "
                        "ملف واحد، أو قسّمها إلى ملفات مستقلة، وعاينها قبل التنزيل.",
            icon="✂️",
            accept=[".pdf"],
            template="tools/pdf_splitter.html",
            max_files=1,
            max_mb=pdf_splitter.MAX_MB,
        )

    def context(self):
        return {"split_max_pages": pdf_splitter.MAX_PAGES, "split_max_outputs": pdf_splitter.MAX_OUTPUTS,
                "split_max_mb": pdf_splitter.MAX_MB}

    def spool_dir(self):
        pdf_splitter.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        return pdf_splitter.CACHE_DIR

    def process(self, files, options):
        return pdf_splitter.start(files, options)

    def action(self, name, payload):
        if name == "thumbs":
            return pdf_splitter.thumbs(payload)
        if name == "prepare":
            return pdf_splitter.prepare(payload)
        raise ValueError("الإجراء غير مدعوم")

    def preview(self, payload):
        path, name = pdf_splitter.output(payload)
        return ToolResult(b"", name, "application/pdf", path=path)

    def export(self, payload, fmt, logo):
        if fmt == "pdf":  # large files: sent and saved from disk
            path, name = pdf_splitter.output(payload)
            return ToolResult(b"", name, "application/pdf", summary=pdf_splitter.summary(payload), path=path)
        if fmt == "zip":
            path, name, files = pdf_splitter.zip_all(payload)
            return ToolResult(b"", name, "application/zip", parts=files, summary=pdf_splitter.summary(payload, True),
                              path=path)
        raise ValueError("صيغة غير مدعومة؛ التنزيل بصيغة PDF أو حزمة ZIP لعدة ملفات.")
