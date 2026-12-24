import pdf_sign
from tools.base import Tool, ToolResult


class PdfSignTool(Tool):
    def __init__(self):
        super().__init__(
            id="pdf_sign",
            name="التوقيع والختم على PDF",
            description="ارسم توقيعك أو ارفع صورته، وأضف ختم الجهة، وضعهما بالسحب في المكان المناسب من أي صفحة "
                        "أو على كل الصفحات، ثم عاين الملف الموقّع قبل التنزيل.",
            icon="✍️",
            accept=[".pdf"],
            template="tools/pdf_sign.html",
            max_files=1,
            max_mb=pdf_sign.MAX_MB,
        )

    def context(self):
        return {"sign_max_mb": pdf_sign.MAX_MB, "sign_max_pages": pdf_sign.MAX_PAGES}

    def spool_dir(self):
        pdf_sign.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        return pdf_sign.CACHE_DIR

    def process(self, files, options):
        return pdf_sign.start(files, options)

    def action(self, name, payload):
        if name == "page":
            return pdf_sign.page(payload)
        if name == "apply":
            return pdf_sign.apply(payload)
        raise ValueError("الإجراء غير مدعوم")

    def preview(self, payload):
        path, name, _ = pdf_sign.output(payload)
        return ToolResult(b"", name, "application/pdf", path=path)

    def export(self, payload, fmt, logo):
        if fmt != "pdf":
            raise ValueError("صيغة غير مدعومة؛ التنزيل بصيغة PDF.")
        path, name, summary = pdf_sign.output(payload)
        return ToolResult(b"", name, "application/pdf", summary=summary, path=path)
