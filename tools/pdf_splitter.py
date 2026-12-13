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
        )

    def context(self):
        return {"split_max_pages": pdf_splitter.MAX_PAGES, "split_max_outputs": pdf_splitter.MAX_OUTPUTS}

    def process(self, files, options):
        return pdf_splitter.start(files, options)

    def action(self, name, payload):
        if name == "thumbs":
            return pdf_splitter.thumbs(payload)
        if name == "prepare":
            return pdf_splitter.prepare(payload)
        raise ValueError("الإجراء غير مدعوم")

    def preview(self, payload):
        data, name = pdf_splitter.output(payload)
        return ToolResult(data, name, "application/pdf")

    def export(self, payload, fmt, logo):
        if fmt == "pdf":
            data, name = pdf_splitter.output(payload)
            return ToolResult(data, name, "application/pdf", summary=pdf_splitter.summary(payload))
        if fmt == "zip":
            data, name, files = pdf_splitter.zip_all(payload)
            return ToolResult(data, name, "application/zip", parts=files, summary=pdf_splitter.summary(payload, True))
        raise ValueError("صيغة غير مدعومة؛ التنزيل بصيغة PDF أو حزمة ZIP لعدة ملفات.")
