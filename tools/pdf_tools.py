import pdf_tools
from tools.base import Tool, ToolResult


class PdfToolsTool(Tool):
    """One of the PDF toolbox's tools: its own card and page, the shared engine in pdf_tools.py."""

    def __init__(self, op: str, **kw):
        kw.setdefault("template", "tools/pdf_tools.html")
        kw.setdefault("accept", [".pdf"])
        kw.setdefault("max_files", 1)
        kw.setdefault("max_mb", pdf_tools.MAX_MB)
        super().__init__(**kw)
        self.op = op

    def context(self):
        # shared by the six tools (the home page merges every tool's context): each page reads its own
        # settings from the tool itself (`t` in the page template)
        return {"pt_max_pages": pdf_tools.MAX_PAGES,
                "pt_limits": {"merge_pages": pdf_tools.MERGE_MAX_PAGES, "images_pages": pdf_tools.IMAGES_MAX_PAGES,
                              "tables_pages": pdf_tools.TABLES_MAX_PAGES}}

    def spool_dir(self):
        pdf_tools.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        return pdf_tools.CACHE_DIR

    def process(self, files, options):
        return pdf_tools.start(self.op, files, options)

    def preview(self, payload):
        path, name, media = pdf_tools.preview(payload)
        return ToolResult(b"", name, media, path=path)

    def export(self, payload, fmt, logo):
        path, name, media, meta = pdf_tools.output(payload)
        if fmt == "zip" and not name.lower().endswith(".zip"):  # every result of the request in one ZIP
            path, name, files = pdf_tools.zip_all(payload)
            return ToolResult(b"", name, "application/zip", parts=files, summary=pdf_tools.summary(meta), path=path)
        if not name.lower().endswith("." + fmt):
            raise ValueError("صيغة غير مدعومة لهذا الملف.")
        return ToolResult(b"", name, media, summary=pdf_tools.summary(meta), path=path)


def all_tools() -> list[PdfToolsTool]:
    return [
        PdfToolsTool("merge", id="pdf_merge", name="دمج ملفات PDF", icon="📎",
                     description="اجمع عدة ملفات PDF في ملف واحد بالترتيب الذي تختاره، مع فهرس جانبي باسم كل ملف، "
                                 "وعاين الملف قبل التنزيل.",
                     max_files=pdf_tools.MERGE_MAX_FILES),
        PdfToolsTool("compress", id="pdf_compress", name="ضغط ملف PDF", icon="🗜️",
                     description="صغّر حجم ملف PDF ليسهل إرساله ورفعه: اختر مستوى الضغط، وشاهد الحجم قبل وبعد، "
                                 "وعاين الملف قبل التنزيل."),
        PdfToolsTool("stamp", id="pdf_stamp", name="ترقيم الصفحات والعلامة المائية", icon="🔢",
                     description="أضف أرقام الصفحات بالموضع والشكل الذي تريده، وعلامة مائية نصية مثل «سري» أو اسم "
                                 "الجهة، على كل صفحات ملف PDF."),
        PdfToolsTool("images", id="pdf_images", name="تحويل PDF إلى صور", icon="🖼️",
                     description="حوّل صفحات ملف PDF إلى صور PNG أو JPG بالدقة التي تختارها، صورة لكل صفحة، "
                                 "وتنزل كلها في ملف ZIP واحد."),
        PdfToolsTool("office", id="office_pdf", name="تحويل PowerPoint و Excel إلى PDF", icon="📽️",
                     description="حوّل العروض التقديمية وجداول Excel إلى PDF بتنسيقها كما هو، حتى "
                                 f"{pdf_tools.OFFICE_MAX_FILES} ملفات في المرة، وعاين كل ملف قبل التنزيل.",
                     accept=list(pdf_tools.OFFICE_EXT), max_files=pdf_tools.OFFICE_MAX_FILES,
                     max_mb=pdf_tools.OFFICE_MAX_MB),
        PdfToolsTool("tables", id="pdf_tables", name="استخراج الجداول من PDF إلى Excel", icon="📊",
                     description="انقل الجداول من ملف PDF إلى ملف Excel تعدّله وتحسب عليه: جدول في كل ورقة، "
                                 "والأرقام أرقام حقيقية، مع معاينة قبل التنزيل."),
    ]
