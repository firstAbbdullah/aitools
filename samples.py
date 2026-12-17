"""Ready-made sample files ("جرّب بملف تجريبي"): each tool that takes a file can be tried at once.

Every sample is generated here from fixed, invented content (no real people, places or data), built in memory and
kept in memory: nothing is written to disk, and each one is made once per process. What a tool does with a sample
afterwards goes through its normal upload path, with that tool's own temporary files and their cleanup.
"""
from __future__ import annotations

import csv
import io
import threading

from openpyxl import Workbook
from openpyxl.styles import Font

SAMPLE_PROFILE = {"organization": "مدرسة الأمل التجريبية", "full_name": "معلم تجريبي"}

LESSON = """دورة الماء في الطبيعة

الماء مادة أساسية للحياة على الأرض، ويغطي نحو سبعين في المئة من سطحها. ينتقل الماء باستمرار بين المحيطات والهواء واليابسة في رحلة لا تتوقف تسمى دورة الماء.

التبخر هو تحول الماء من الحالة السائلة إلى الحالة الغازية بفعل حرارة الشمس. يتبخر الماء من سطح البحار والمحيطات والبحيرات والأنهار، ويصعد بخار الماء إلى طبقات الجو العليا.

النتح هو خروج بخار الماء من أوراق النباتات عبر فتحات صغيرة تسمى الثغور. يضيف النتح كميات كبيرة من بخار الماء إلى الهواء، خاصة في الغابات الكثيفة.

التكاثف هو تحول بخار الماء إلى قطرات ماء صغيرة عندما يبرد الهواء في طبقات الجو العليا. تتجمع هذه القطرات حول ذرات الغبار فتتكون السحب.

الهطول هو سقوط الماء من السحب إلى سطح الأرض على شكل مطر أو ثلج أو برد. يحدث الهطول عندما تكبر قطرات الماء في السحب ويزداد وزنها فلا يستطيع الهواء حملها.

الجريان السطحي هو حركة مياه الأمطار فوق سطح الأرض نحو الأودية والأنهار ثم إلى البحار. ويتسرب جزء من مياه الأمطار إلى باطن الأرض فيكوّن المياه الجوفية التي نستخرجها من الآبار.

تحافظ دورة الماء على توازن كمية الماء في الطبيعة، وتنقل الحرارة من مكان إلى آخر، وتوفر المياه العذبة للإنسان والحيوان والنبات. لذلك يجب أن نحافظ على الماء ولا نسرف في استخدامه.

أسئلة للمراجعة
س: ما التبخر؟
ج: تحول الماء من الحالة السائلة إلى الحالة الغازية بفعل حرارة الشمس.
س: أين تتكون السحب؟
ج: في طبقات الجو العليا عندما يتكاثف بخار الماء حول ذرات الغبار.
س: ما أشكال الهطول؟
ج: المطر والثلج والبرد.
س: من أين تأتي المياه الجوفية؟
ج: من تسرب جزء من مياه الأمطار إلى باطن الأرض."""

CONTENTS = [
    ("الوحدة الأولى: المادة وخصائصها", ["الدرس الأول: حالات المادة", "الدرس الثاني: الخصائص الفيزيائية للمادة",
                                        "الدرس الثالث: التغيرات الكيميائية"]),
    ("الوحدة الثانية: الطاقة", ["الدرس الأول: أشكال الطاقة", "الدرس الثاني: تحولات الطاقة",
                                 "الدرس الثالث: الحرارة وانتقالها", "الدرس الرابع: الضوء والظلال"]),
    ("الوحدة الثالثة: الأرض والفضاء", ["الدرس الأول: طبقات الأرض", "الدرس الثاني: دورة الماء في الطبيعة",
                                         "الدرس الثالث: الطقس والمناخ", "الدرس الرابع: المجموعة الشمسية"]),
    ("الوحدة الرابعة: الكائنات الحية", ["الدرس الأول: الخلية", "الدرس الثاني: تصنيف الكائنات الحية",
                                          "الدرس الثالث: السلاسل الغذائية"]),
]

CHAPTERS = [
    ("الفصل الأول: مقدمة التقرير", "يعرض هذا التقرير التجريبي نتائج نشاط مدرسي افتراضي، وهو مقسم إلى فصول قصيرة لتجربة تقسيم الصفحات واختيارها."),
    ("الفصل الثاني: الأهداف", "تهدف الخطة إلى تحسين مهارات القراءة لدى الطلاب، وتنظيم وقت المذاكرة، ومتابعة التقدم أسبوعيًا."),
    ("الفصل الثالث: الأنشطة المنفذة", "نُفذت أنشطة قرائية أسبوعية، ومسابقات ثقافية، وزيارات إلى مكتبة المدرسة."),
    ("الفصل الرابع: النتائج", "تحسن متوسط درجات القراءة بنسبة خمسة عشر في المئة خلال الفصل الدراسي."),
    ("الفصل الخامس: التوصيات", "يُوصى بالاستمرار في الأنشطة القرائية وتوسيعها لتشمل جميع الصفوف."),
    ("الفصل السادس: الملاحق", "تتضمن الملاحق نماذج الاستبانات وجداول الحضور التجريبية."),
]

SCAN_TEXT = """إشعار لأولياء الأمور

نود إعلامكم بأن الاختبارات النهائية للفصل الدراسي ستبدأ يوم الأحد القادم.
يرجى الحرص على حضور الطلاب قبل الساعة 7:15 صباحًا.
للاستفسار يرجى التواصل مع إدارة المدرسة.

جدول الاختبارات
الأحد: العلوم
الاثنين: الرياضيات
الثلاثاء: اللغة العربية
الأربعاء: اللغة الإنجليزية"""

TRAINERS = [
    ("أ. سالم الحربي", "الأحد", "08:00 - 09:30", "101", "مقدمة في الحاسب", "قاعة 3"),
    ("أ. سالم الحربي", "الثلاثاء", "10:00 - 11:30", "102", "مقدمة في الحاسب", "قاعة 3"),
    ("أ. سالم الحربي", "الأربعاء", "08:00 - 09:30", "103", "قواعد البيانات", "معمل 1"),
    ("أ. نورة القحطاني", "الأحد", "10:00 - 11:30", "201", "مهارات الاتصال", "قاعة 5"),
    ("أ. نورة القحطاني", "الاثنين", "08:00 - 09:30", "202", "مهارات الاتصال", "قاعة 5"),
    ("أ. نورة القحطاني", "الخميس", "12:00 - 01:30", "203", "إدارة المشاريع", "قاعة 2"),
    ("أ. فهد العتيبي", "الاثنين", "10:00 - 11:30", "301", "الشبكات", "معمل 2"),
    ("أ. فهد العتيبي", "الثلاثاء", "08:00 - 09:30", "302", "الشبكات", "معمل 2"),
    ("أ. فهد العتيبي", "الأربعاء", "12:00 - 01:30", "303", "أمن المعلومات", "معمل 2"),
    ("أ. ريم الشهري", "الأحد", "12:00 - 01:30", "401", "التصميم الجرافيكي", "معمل 3"),
    ("أ. ريم الشهري", "الأربعاء", "10:00 - 11:30", "402", "التصميم الجرافيكي", "معمل 3"),
    ("أ. ريم الشهري", "الخميس", "08:00 - 09:30", "403", "تطوير المواقع", "معمل 1"),
]

PEOPLE = [  # invented names; phone numbers in the 0500000xxx test range, never real subscribers
    ("محمد أحمد", "0500000101", "2026-09-01", "الأول", "95"),
    ("  سارة   خالد ", "966500000102", "05/09/2026", "الأول", "88"),
    ("عبدالله سعد", "+966 50 000 0103", "2026/09/03", "الثاني", "٧٦"),
    ("محمد أحمد", "0500000101", "2026-09-01", "الأول", "95"),
    ("", "", "", "", ""),
    ("ليان فهد", "050-000-0104", "1 سبتمبر 2026", "الثاني", "91"),
    ("يوسف ناصر ", "0500000105", "2026-09-07", "الثالث", "  82"),
    ("هند علي", "00966500000106", "2026-09-08", "الثالث", "79"),
    ("", "", "", "", ""),
    ("ريم ماجد", "0500000107", "10/09/2026", "الأول", "٩٩"),
    ("عبدالله سعد", "+966 50 000 0103", "2026/09/03", "الثاني", "٧٦"),
]


def _doc(title: str, text: str) -> bytes:
    import pipelines
    data, _ = pipelines.render_doc({"title": title, "text": text, "size": "normal", "logo": False}, SAMPLE_PROFILE, None)
    return data


def lesson_pdf() -> bytes:
    return _doc("درس تجريبي: دورة الماء", LESSON)


def contents_pdf() -> bytes:
    lines = ["فهرس المحتويات", ""]
    for unit, lessons in CONTENTS:
        lines += [unit, *lessons, ""]
    return _doc("كتاب العلوم التجريبي — الفهرس", "\n".join(lines))


def chapters_pdf() -> bytes:
    import pymupdf
    out = pymupdf.open()
    for title, body in CHAPTERS:
        part = pymupdf.open(stream=_doc(title, f"{title}\n\n{body}"), filetype="pdf")
        out.insert_pdf(part)
        part.close()
    data = out.tobytes(garbage=3, deflate=True)
    out.close()
    return data


def scanned_pdf() -> bytes:
    """A two-page PDF: page 1 is a picture of a page (like a scan, no text layer), page 2 has normal text."""
    import pymupdf
    from PIL import Image, ImageFilter
    text_doc = pymupdf.open(stream=_doc("إشعار تجريبي", SCAN_TEXT), filetype="pdf")
    page = text_doc[0]
    pix = page.get_pixmap(dpi=150, colorspace=pymupdf.csGRAY)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples).rotate(0.6, fillcolor=255, resample=Image.BICUBIC)
    img = img.filter(ImageFilter.GaussianBlur(0.4))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=82)
    out = pymupdf.open()
    scan = out.new_page(width=page.rect.width, height=page.rect.height)
    scan.insert_image(scan.rect, stream=buf.getvalue())
    out.insert_pdf(pymupdf.open(stream=_doc("ملحق نصي", "هذه الصفحة نصية أصلًا، فلا تحتاج إلى تعرف ضوئي، ويُحفظ نصها كما هو."), filetype="pdf"))
    data = out.tobytes(garbage=3, deflate=True)
    out.close()
    text_doc.close()
    return data


def trainers_xlsx() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "الجدول"
    ws.sheet_view.rightToLeft = True
    ws.append(["اسم المدرب", "اليوم", "الوقت", "الشعبة", "المقرر", "القاعة"])
    for c in ws[1]:
        c.font = Font(bold=True)
    for row in TRAINERS:
        ws.append(list(row))
    for col, width in zip("ABCDEF", (20, 12, 16, 10, 22, 12)):
        ws.column_dimensions[col].width = width
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def people_csv() -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["الاسم", "الجوال", "تاريخ التسجيل", "الفصل", "الدرجة", "ملاحظات"])
    for row in PEOPLE:
        w.writerow([*row, ""])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# tool id -> (file name, media type, builder, what is in it)
SAMPLES = {
    "trainer_schedule": ("عينة - جدول المدربين.xlsx", XLSX, trainers_xlsx, "جدول تجريبي لأربعة مدربين بأسماء وهمية"),
    "lesson_builder": ("عينة - درس دورة الماء.pdf", "application/pdf", lesson_pdf, "درس علوم قصير عن دورة الماء"),
    "class_activities": ("عينة - درس دورة الماء.pdf", "application/pdf", lesson_pdf, "درس علوم قصير مع أسئلة وأجوبة"),
    "curriculum_planner": ("عينة - فهرس كتاب العلوم.pdf", "application/pdf", contents_pdf, "فهرس كتاب علوم بأربع وحدات"),
    "data_cleaner": ("عينة - كشف طلاب غير مرتب.csv", "text/csv", people_csv, "كشف بأسماء وهمية فيه تكرار وفراغات وأرقام بصيغ مختلفة"),
    "pdf_ocr": ("عينة - إشعار ممسوح ضوئيًا.pdf", "application/pdf", scanned_pdf, "صفحة مصوّرة بلا نص وصفحة نصية"),
    "pdf_splitter": ("عينة - تقرير من ستة فصول.pdf", "application/pdf", chapters_pdf, "تقرير من ست صفحات لتجربة التقسيم والترتيب"),
}

_made: dict[str, bytes] = {}
_lock = threading.Lock()


def available(tool_id: str) -> bool:
    return tool_id in SAMPLES


def info(tool_id: str) -> dict | None:
    s = SAMPLES.get(tool_id)
    return {"name": s[0], "about": s[3]} if s else None


def get(tool_id: str) -> tuple[str, str, bytes]:
    """(file name, media type, content) of the tool's sample, made once and kept in memory."""
    if tool_id not in SAMPLES:
        raise KeyError(tool_id)
    name, media, build, _ = SAMPLES[tool_id]
    with _lock:
        if tool_id not in _made:
            _made[tool_id] = build()
        return name, media, _made[tool_id]
