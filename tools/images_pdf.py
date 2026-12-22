import images_pdf
from tools.base import Tool, ToolResult


class ImagesPdfTool(Tool):
    def __init__(self):
        super().__init__(
            id="images_pdf",
            name="تحويل الصور إلى PDF",
            description="اجمع صورك أو صفحاتك المصوّرة في ملف PDF واحد: رتّبها، وأدر ما يحتاج منها، واختر مقاس "
                        "الصفحة والهوامش، ثم عاين الملف قبل التنزيل.",
            icon="🖼️",
            accept=list(images_pdf.EXTS),
            template="tools/images_pdf.html",
            max_files=images_pdf.MAX_IMAGES,
            max_mb=10,  # each picture; the body limit is 50 x 10 MB
        )

    def context(self):
        return {"ip_max_images": images_pdf.MAX_IMAGES}

    def spool_dir(self):
        images_pdf.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        return images_pdf.CACHE_DIR

    def process(self, files, options):
        return images_pdf.start(files, options)

    def preview(self, payload):
        path, name, _ = images_pdf.output(payload)
        return ToolResult(b"", name, "application/pdf", path=path)

    def export(self, payload, fmt, logo):
        if fmt != "pdf":
            raise ValueError("صيغة غير مدعومة؛ التنزيل بصيغة PDF.")
        path, name, meta = images_pdf.output(payload)
        return ToolResult(b"", name, "application/pdf", summary=images_pdf.summary(meta), path=path)
