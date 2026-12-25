import slides_template
from tools.base import Tool, ToolResult


class SlidesTemplateTool(Tool):
    def __init__(self):
        super().__init__(
            id="slides_template",
            name="عرض بقالب المدرسة",
            description="ارفع قالب PowerPoint المعتمد في مدرستك، واكتب الشرائح أو أملِها بصوتك، فيُرتَّب المحتوى في "
                        "شرائح القالب نفسه بألوانه وخطوطه وشعاره، وتنزّله PowerPoint أو PDF.",
            icon="📊",
            accept=[".pptx", ".potx", ".ppsx"],
            template="tools/slides_template.html",
            max_files=1,
            max_mb=slides_template.MAX_MB,
        )

    def context(self):
        st = slides_template
        return {"sl_max_mb": st.MAX_MB, "sl_roles": st.ROLES, "sl_kinds": st.KINDS,
                "sl_limits": {"slides": st.MAX_SLIDES, "points": st.MAX_POINTS, "title": st.MAX_TITLE,
                              "point": st.MAX_POINT, "notes": st.MAX_NOTES, "images": st.MAX_IMAGES,
                              "image_mb": st.IMAGE_MAX_BYTES // 1048576}}

    def spool_dir(self):
        slides_template.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        return slides_template.CACHE_DIR

    def process(self, files, options):
        return slides_template.start(files, options)

    def action(self, name, payload):
        if name == "build":
            return slides_template.build(payload)
        raise ValueError("الإجراء غير مدعوم")

    def preview(self, payload):
        path, name, _media, _summary = slides_template.output(payload, "pdf")
        return ToolResult(b"", name, "application/pdf", path=path)

    def export(self, payload, fmt, logo):
        path, name, media, summary = slides_template.output(payload, fmt)
        return ToolResult(b"", name, media, summary=summary, path=path)
