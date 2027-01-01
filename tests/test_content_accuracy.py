"""What the lesson builder and the curriculum planner take from a file must be what the file says: no page
head made into a definition, no question made into a choice, no running head made into a unit or a lesson."""
import pymupdf

import branding
import curriculum_planner
import lesson_local
import pdf_text
import pipelines
import samples

PAGE_HEAD = "الجهة: مدرسة الأمل التجريبية • إعداد: معلم تجريبي • تاريخ الإصدار: 01-01-2027"

LESSON = f"""[صفحة 1]
{PAGE_HEAD}
الدرس 2-1 حالات المادة
المادة: كل شيء له كتلة ويشغل حيزًا من الفراغ.
دورة الماء في الطبيعة
الحالة الصلبة هي حالة المادة التي يكون لها شكل ثابت وحجم ثابت.
الانصهار هو تحول المادة من الحالة الصلبة إلى الحالة السائلة عند اكتسابها الحرارة.
التجمد هو تحول المادة من الحالة السائلة إلى الحالة الصلبة عند فقدها الحرارة.
ماذا قرأت؟ ما الذي يميز المادة الصلبة؟
أسئلة للمراجعة
س: ما التبخر؟
ج: تحول الماء من الحالة السائلة إلى الحالة الغازية.
صفحة 1 من 1
"""


def _all_text(pack: dict) -> list[str]:
    out = []
    for q in pack["mcq"]:
        out += [q["question"], *q["options"]]
    out += [q["statement"] for q in pack["true_false"]]
    out += [q["question"] for q in pack["short_answer"]]
    return out


def test_a_page_head_is_not_a_definition_and_a_question_is_not_a_choice():
    pack = lesson_local.generate(LESSON, "intermediate", 20, 4)
    terms = [t["term"] for l in pack["lessons"] for t in l["key_terms"]]
    for label in ("الجهة", "إعداد", "تاريخ الإصدار"):
        assert label not in terms
    text = " | ".join(_all_text(pack))
    assert "مدرسة الأمل" not in text and "معلم تجريبي" not in text and "2027" not in text
    assert "صفحة 1" not in text
    for q in pack["mcq"]:  # a question is never offered as the answer of another one
        assert not any(o.endswith(("؟", "?")) for o in q["options"]), q
    for q in pack["true_false"]:
        assert not q["statement"].rstrip(".").endswith(("؟", "?")), q


def test_a_definition_whose_term_is_also_a_page_label_stays():
    pack = lesson_local.generate(LESSON, "intermediate", 20, 4)
    terms = {t["term"]: t["definition"] for l in pack["lessons"] for t in l["key_terms"]}
    assert terms.get("المادة", "").startswith("كل شيء له كتلة")


def test_the_books_own_review_questions_come_with_the_books_answers():
    pack = lesson_local.generate(LESSON, "intermediate", 20, 4)
    qa = {q["question"]: q["answer"] for q in pack["short_answer"]}
    assert qa.get("ما التبخر؟") == "تحول الماء من الحالة السائلة إلى الحالة الغازية"


def test_a_sub_heading_does_not_run_into_the_next_sentence():
    pack = lesson_local.generate(LESSON, "intermediate", 20, 4)
    assert not any("الطبيعة الحالة الصلبة" in t for t in _all_text(pack))


def test_a_pdf_paragraph_keeps_the_first_word_of_each_line_on_its_line():
    text = ("الماء مادة أساسية للحياة على الأرض، ويغطي نحو سبعين في المئة من سطحها. ينتقل الماء باستمرار بين "
            "المحيطات والهواء واليابسة في رحلة لا تتوقف تسمى دورة الماء.")
    data, _ = pipelines.render_doc({"title": "اختبار", "text": text, "size": "normal", "logo": False},
                                   samples.SAMPLE_PROFILE, None)
    got = pdf_text.extract(data, 0, 0, max_pages=2)["text"]
    assert "الماء مادة أساسية" in got  # the paragraph's first word was pushed down to a line of its own
    body = [ln for ln in got.split("\n") if ln.strip()]
    assert "الماء" not in body


def test_a_paragraph_is_broken_inside_its_frame():
    line = branding.wrap("كلمة " * 60, "Amiri", 11.5, 300).split("\n")[0]
    from reportlab.pdfbase.pdfmetrics import stringWidth
    assert stringWidth(line, "Amiri", 11.5) <= 300
    para = branding.pdf_paragraph("كلمة " * 60, "Amiri", 11.5, 2, branding.INK, 300)
    w, h = para.wrap(300 - 12, 1000)  # the frame pads 6 pt on each side
    assert len(para.blPara.lines) == len(para.text.split("<br/>"))  # no line was broken again by ReportLab


def _pdf(pages: list[str]) -> bytes:
    out = pymupdf.open()
    for t in pages:
        d, _ = pipelines.render_doc({"title": "كتاب العلوم", "text": t, "size": "normal", "logo": False},
                                    samples.SAMPLE_PROFILE, None)
        out.insert_pdf(pymupdf.open(stream=d))
    return out.tobytes()


def test_the_contents_skip_the_page_head_and_foot_and_the_reviews():
    head = "الفصل الدراسي الأول\n\nالعلوم - الصف الأول المتوسط\n\n"
    data = _pdf([head + "فهرس المحتويات\n\nالوحدة الأولى: المادة ..... 8\nحالات المادة ..... 10\n"
                        "الخواص الفيزيائية ..... 16\nمراجعة الوحدة ..... 28\n\nالوحدة الثانية: الطاقة ..... 30\n"
                        "أشكال الطاقة ..... 32\n\nصفحة 5",
                 head + "الوحدة الثالثة: الأرض ..... 44\nطبقات الأرض ..... 46\nدورة الماء ..... 52\n"
                        "اختبار مقنن ..... 64\n\nصفحة 6"])
    text = pdf_text.extract(data, 0, 0, max_pages=10)["text"]
    toc = curriculum_planner.parse_toc(text)
    assert [u["title"] for u in toc["units"]] == ["الوحدة الأولى: المادة", "الوحدة الثانية: الطاقة",
                                                 "الوحدة الثالثة: الأرض"]
    assert [l["title"] for l in toc["lessons"]] == ["حالات المادة", "الخواص الفيزيائية", "أشكال الطاقة",
                                                   "طبقات الأرض", "دورة الماء"]


def test_a_review_is_not_mistaken_for_the_references():
    assert not curriculum_planner._is_junk("مراجعة الوحدة")  # skipped as a review, not as «المراجع»
    assert curriculum_planner._ASSESS_RE.match("مراجعه الوحده")
    assert curriculum_planner._is_junk("المراجع")
    assert curriculum_planner._is_junk("قائمة المراجع")
    assert curriculum_planner._is_junk("الفصل الدراسي الأول")
    assert not curriculum_planner._is_junk("الفصل الأول: طبيعة العلم")


def test_a_question_in_a_book_does_not_take_the_page_number_as_its_answer():
    import class_activities
    qa, _ = class_activities.parse_qa("ماذا قرأت؟ ما الذي يميز المادة الصلبة؟\n28\nس: ما حالات المادة؟\nج: الصلبة والسائلة والغازية.")
    got = {p["question"]: p["answer"] for p in qa}
    assert got["ماذا قرأت؟ ما الذي يميز المادة الصلبة؟"] == ""
    assert got["ما حالات المادة؟"].startswith("الصلبة")
    qa, _ = class_activities.parse_qa("س: ما التبخر؟\nتحول الماء من سائل إلى غاز.")  # typed by the teacher
    assert qa[0]["answer"].startswith("تحول الماء")


def test_two_columns_of_contents_read_as_one_line_become_two_rows():
    text = """[صفحة 1]
الفهرس
الوحدة الأولى: تعلم الأساسيات 12 •البحث عن مجلد أو ملف 29
الدرس الأول: أجهزة الحاسب 14 •خصائص الملفات 32
•جهاز الحاسب 14 •إزالة جهاز التخزين 34
•لنطبق معًا 22 الدرس الثالث: إعدادات نظام
التشغيل الأساسية 41
الدرس الثاني: نظام التشغيل 24
•مشروع الوحدة 54
7"""
    toc = curriculum_planner.parse_toc(text)
    assert [l["title"] for l in toc["lessons"]] == ["الدرس الأول: أجهزة الحاسب", "الدرس الثالث: إعدادات نظام التشغيل الأساسية",
                                                   "الدرس الثاني: نظام التشغيل"]
    assert toc["units"][0]["title"] == "الوحدة الأولى: تعلم الأساسيات"


def test_a_long_unit_title_on_two_lines_and_a_lesson_name_in_two_units():
    text = """[صفحة 1]
الوحدة الثانية: معالجة
النصوص المتقدمة
• هل تذكر؟
الدرس الأول: التنسيق المتقدم
• تنسيق الخط
الدرس الثاني: دمج المراسلات
[صفحة 2]
الوحدة الثالثة: التنسيق
المتقدم والدوال
الدرس الأول: التنسيق المتقدم
• العملة
الدرس الثاني: الدوال المتقدمة
• مشروع الوحدة"""
    toc = curriculum_planner.parse_toc(text)
    assert [(u["title"], u["lessons"]) for u in toc["units"]] == [
        ("الوحدة الثانية: معالجة النصوص المتقدمة", ["الدرس الأول: التنسيق المتقدم", "الدرس الثاني: دمج المراسلات"]),
        ("الوحدة الثالثة: التنسيق المتقدم والدوال", ["الدرس الأول: التنسيق المتقدم", "الدرس الثاني: الدوال المتقدمة"])]


def test_a_text_layer_with_unnamed_letters_is_read_again_from_the_picture():
    assert pdf_text._lossy_words("الدرس الثاي\ufffd: نظام التشغيل • الب\ufffdامج") == 2
    assert pdf_text._lossy_words("الدرس الثاني: نظام التشغيل") == 0


CONTENTS_PAGE = """[صفحة 1]
الفهرس
الوحدة الأولى: تعلم الأساسيات
٠ هل تذكر؟
الدرس الأول: أجهزة الحاسب
٠ جهاز الحاسب
« أنواع أجهزة جهاز الحاسب
٠ مكونات جهاز الحاسب
الدرس الثاني: نظام التشغيل
» بدء تشغيل جهاز الحاسب
» النافذة الرئيسة
13
14
16
24
"""


def test_a_contents_page_is_refused_by_the_lesson_tools_and_left_out_beside_a_lesson():
    import pytest
    import lesson_local
    from analyzer import AnalysisError
    with pytest.raises(AnalysisError, match="فهرس"):
        lesson_local.drop_contents(CONTENTS_PAGE, [])
    lesson = "[صفحة 2]\nالدرس الأول: أجهزة الحاسب\nالحاسب جهاز إلكتروني يستقبل البيانات ويعالجها ويخرج النتائج للمستخدم.\n"
    warnings = []
    kept = lesson_local.drop_contents(CONTENTS_PAGE + lesson, warnings)
    assert "يستقبل البيانات" in kept and "النافذة الرئيسة" not in kept and warnings
    assert lesson_local.BULLET_NOISE.sub("", "٠ جهاز الحاسب") == "جهاز الحاسب"
    assert lesson_local.BULLET_NOISE.sub("", "هذا درس") == "هذا درس"


SCANNED_LESSON = """[صفحة 1]
الدرس الرايع:
المعاملات في بايثون
المعامل (operator) في لغة البرمجة هو رمز يستخدم لإجراء عملية محددة على المتغيرات والقيم.
يقدم بايثون فئات مختلفة من المعاملات. الفئات الأربع للمعاملات الأكثر استخدامًا في بايثون هي:
> المعاملات الرياضية.
> معاملات الإسناد.
> المعاملات الشرطية.
1 تُستخدم لإجراء العمليات الحسابية: الجمع؛ ال
/ الضربء و القسمة وما إلى ذلك.
الآن ستتعرف على المعاملات الرياضية ومعاملات الإسناد.
‘wawien edusa
[صفحة 2]
المعاملات الرياضية
في بايثون» يمكنك القيام بأي نوع من الحسابات: الجمع والطرح والضرب والقسمة إلخ.
الطرح 0 | 2-4 2-4
مثال 1: الحسابات الرياضية.
2**طعط»*ق2+2* و دعر
AthleteName=input()
وبالتالي فإن متوسط النقاط هو مجموع الأرقام مقسومًا على عدد الألعاب الرياضية.
ضرب وإسناد القيمة 22 :+ xexty
"""


def test_a_scanned_lesson_keeps_only_whole_sentences():
    import lesson_local
    [lesson] = lesson_local.split_lessons(SCANNED_LESSON)
    assert lesson["title"] == "المعاملات في بايثون"
    s = lesson["sentences"]
    assert "الفئات الأربع للمعاملات الأكثر استخدامًا في بايثون هي: المعاملات الرياضية، معاملات الإسناد، المعاملات الشرطية" in s
    assert "في بايثون، يمكنك القيام بأي نوع من الحسابات: الجمع والطرح والضرب والقسمة إلخ" in s
    text = " ".join(s)
    for bad in ("الضربء", "wawien", "xexty", "|", "AthleteName", "مثال 1", "ستتعرف", "طعط"):
        assert bad not in text, bad
    terms = {d[0] for d in lesson_local._definitions(s)}
    assert "المعامل (operator) في لغة البرمجة" in terms
    assert not any("وبالتالي" in t or "مثال" in t or "22" in t for t in terms)


def test_code_lines_of_a_scan_keep_their_english():
    import pdf_text
    ara = "المعامل (00673101) في لغة البرمجة\n(»)10م\nسطر عربي"
    mixed = "المعامل (operator) في لغة البرمجة\nprint(x)\nسطر LAS عربي"
    assert pdf_text._merge_code_lines(ara, mixed) == "المعامل (operator) في لغة البرمجة\nprint(x)\nسطر عربي"


def test_questions_follow_what_the_sentences_say():
    import random
    import lesson_local
    text = """[صفحة 1]
المعاملات في بايثون
المعامل في لغة البرمجة هو رمز يستخدم لإجراء عملية محددة على المتغيرات والقيم.
الفئات الأربع للمعاملات الأكثر استخدامًا في بايثون هي:
> المعاملات الرياضية.
> معاملات الإسناد.
> المعاملات الشرطية.
> المعاملات المنطقية.
تُستخدم في مقارنة القيم أثناء كتابة الجمل الشرطية.
تُستخدم لفحص أكثر من شرط في جملة شرطية واحدة.
تستخدم معاملات الإسناد لإسناد قيم للمتغيرات.
ويتم حساب الضرب والقسمة قبل الجمع والطرح، وهذا يعني أن ناتج 4 + 2 * 5 هو 14 وليس 30.
الحالة الصلبة هي حالة المادة التي لها شكل ثابت لأن جزيئاتها متقاربة جدا.
"""
    lessons = lesson_local.analyze_lessons(text)
    mcq, tf, short, _ = lesson_local._questions(lessons, "intermediate", 20, 20, 20, random.Random(3))
    q = {x["question"]: x for x in mcq}
    odd = q["أي مما يلي ليس من الفئات الأربع للمعاملات الأكثر استخدامًا في بايثون؟"]
    assert odd["options"][odd["answer_index"]] not in ("المعاملات الرياضية", "معاملات الإسناد", "المعاملات الشرطية", "المعاملات المنطقية")
    use = q["ما استخدام معاملات الإسناد؟"]
    assert use["options"][use["answer_index"]] == "لإسناد قيم للمتغيرات"
    assert "في مقارنة القيم أثناء كتابة الجمل الشرطية" in use["options"]  # a real use of another kind, not a made-up one
    res = q["ما ناتج 4 + 2 * 5؟"]
    assert res["options"][res["answer_index"]] == "14" and "30" in res["options"]
    answers = {x["question"]: x["answer"] for x in short}
    assert answers["اذكر الفئات الأربع للمعاملات الأكثر استخدامًا في بايثون."].startswith("المعاملات الرياضية، معاملات الإسناد")
    assert answers["أيهما يتم حسابه أولًا: الضرب والقسمة أم الجمع والطرح؟"].startswith("الضرب والقسمة")
    assert answers["علّل: الحالة الصلبة هي حالة المادة التي لها شكل ثابت."] == "لأن جزيئاتها متقاربة جدا."
    assert any(x["statement"] == "ناتج 4 + 2 * 5 هو 30" and x["answer"] is False for x in tf)
    assert sum(x["question"].startswith("أكمل الفراغ") for x in mcq) <= max(2, len(mcq) // 2)
    assert not any("الإسناد" == o for o in odd["options"])
