import bank_catalog
from tools.base import Tool


class WaitingClassTool(Tool):
    def __init__(self):
        super().__init__(
            id="waiting_class",
            name="حصة الانتظار",
            description="تدخل صفًا غير صفك؟ اختر الصف والمادة، فتجهز لك حصة كاملة على السبورة: فرق، ومسابقة، "
                        "وصح وخطأ، وسباق باللمس، وإعلان الفائز، بوقت محسوب ومن غير كشف طلاب.",
            icon="🕒",
            accept=[],
            template="tools/waiting_class.html",
            max_files=0,
        )

    def context(self):
        stages = {g: bank_catalog.subjects_of(g) for g in bank_catalog.GRADES}
        return {"wc_grades": bank_catalog.GRADES, "wc_subjects": stages}

    def process(self, files, options):
        raise ValueError("هذه الأداة لا تحتاج إلى رفع ملفات")
