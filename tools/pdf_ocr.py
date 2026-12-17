from datetime import datetime

import pdf_ocr
import pdf_text
from tools.base import Tool, ToolResult


class PdfOcrTool(Tool):
    def __init__(self):
        super().__init__(
            id="pdf_ocr",
            name="مُحوِّل PDF إلى نصي قابل للبحث",
            description="ارفع ملف PDF ممسوحًا ضوئيًا أو مختلطًا ليُقرأ بالتعرف الضوئي صفحةً صفحة (عربي وإنجليزي)، مع الحفاظ على "
                        "صفوف الجداول والأرقام والرموز، ثم حمّل ملف PDF يمكن البحث فيه ونسخ نصه، أو النص وحده.",
            icon="🔎",
            accept=[".pdf"],
            template="tools/pdf_ocr.html",
            max_files=1,
        )

    def context(self):
        return {"ocr_max_pages": pdf_ocr.MAX_PAGES, "ocr_langs": pdf_ocr.LANGS, "ocr_dpis": pdf_ocr.DPI_CHOICES,
                "ocr_dpi": pdf_ocr.DEFAULT_DPI, "ocr_timeouts": pdf_ocr.TIMEOUT_CHOICES, "ocr_timeout": pdf_ocr.DEFAULT_TIMEOUT,
                "ocr_ready": pdf_text.ocr_available()}

    def process(self, files, options):
        return pdf_ocr.start(files, options)

    def action(self, name, payload):
        if name == "page":
            return pdf_ocr.run_page(payload)
        if name == "view":
            return pdf_ocr.page_view(payload)
        if name == "text":
            return pdf_ocr.full_text(payload)
        raise ValueError("الإجراء غير مدعوم")

    def export(self, payload, fmt, logo):
        if fmt != "pdf":
            raise ValueError("صيغة غير مدعومة")
        data, stats = pdf_ocr.build_pdf(payload)
        return ToolResult(data, f"searchable-{datetime.now().strftime('%Y%m%d-%H%M')}.pdf", "application/pdf",
                          summary=pdf_ocr.summary(stats))
