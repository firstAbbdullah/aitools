"""«ملف الإنجاز» for schools: arranged on the eleven elements of the teacher's performance evaluation (عناصر تقييم
الأداء الوظيفي). The teacher's own documents come first, then one part per element with a note and its evidence:
files the teacher uploads (what they download from منصة مدرستي or نور, photos, certificates) and files the platform
makes from their classes (attendance, grades, the monthly report), which the page uploads as evidence. The parts are
drawn by portfolio_exporters (the same cover, contents, dividers, PDF and Word)."""
from __future__ import annotations

import portfolio
import portfolio_evidence as ev

EDITION = "school"
MAX_PER_STANDARD = 40
NOTE_LEN = 1500
STANDARDS = [  # key, title, the line under it, evidence the page suggests
    ("s1", "أداء الواجبات الوظيفية", "الالتزام بالدوام والأنظمة، وتنفيذ المهام والتكليفات.",
     ["الجدول الدراسي", "الالتزام بالدوام وحضور الطابور", "المناوبة وحصص الانتظار", "التكليفات وشهادات الشكر من الإدارة"]),
    ("s2", "التفاعل مع المجتمع المهني", "التطوير المهني وتبادل الخبرات مع الزملاء.",
     ["شهادات الدورات والورش", "مجتمعات التعلم المهنية", "تبادل الزيارات", "الدروس التطبيقية"]),
    ("s3", "التفاعل مع أولياء الأمور", "التواصل مع أولياء الأمور وإشراكهم في تعلّم أبنائهم.",
     ["رسائل التواصل", "اجتماعات أولياء الأمور", "إشعارات مستوى الطلاب", "الخطة الأسبوعية"]),
    ("s4", "التنويع في استراتيجيات التدريس", "استراتيجيات تدريس متنوعة تناسب الدروس والطلاب.",
     ["تحضير الدروس", "صور تطبيق الاستراتيجيات", "أوراق العمل", "التعلم النشط والتعاوني"]),
    ("s5", "تحسين نتائج المتعلمين", "معالجة الضعف، وإثراء المتفوقين، ومتابعة التحسن.",
     ["الخطط العلاجية", "البرامج الإثرائية", "تكريم المتفوقين", "مقارنة النتائج قبل وبعد"]),
    ("s6", "إعداد وتنفيذ خطة التعلم", "التخطيط للتعلم وتوزيع المنهج وتنفيذه.",
     ["توزيع المنهج", "تحضير الدروس", "الواجبات والمهام", "تنفيذ الخطة الفصلية"]),
    ("s7", "توظيف تقنيات ووسائل التعلم المناسبة", "التقنيات والوسائل التعليمية في الدروس.",
     ["العروض التقديمية", "الوسائل التعليمية", "منصة مدرستي والفصول الافتراضية", "المصادر الرقمية"]),
    ("s8", "تهيئة البيئة التعليمية", "بيئة صفية آمنة ومحفّزة تراعي الفروق الفردية.",
     ["صور الفصل", "لوحات التحفيز", "مراعاة الفروق الفردية", "الأنشطة الصفية"]),
    ("s9", "الإدارة الصفية", "ضبط الصف ومتابعة الحضور والسلوك وتعزيزه.",
     ["سجل الحضور والغياب", "قواعد الصف", "متابعة السلوك وتعزيزه", "لوحة الشرف"]),
    ("s10", "تحليل نتائج المتعلمين وتشخيص مستوياتهم", "قياس مستوى الطلاب وتحليل نتائجهم.",
     ["الاختبار التشخيصي", "تحليل النتائج", "الرسوم البيانية للنتائج", "التقرير الشهري"]),
    ("s11", "تنوع أساليب التقويم", "أساليب تقويم متنوعة: اختبارات ومهام ومشاريع وملفات.",
     ["الاختبارات القصيرة", "سجل الدرجات", "المشاريع والبحوث", "التقويم الذاتي وتقويم الأقران"]),
]
TITLES = {k: title for k, title, _a, _h in STANDARDS}
ABOUT = {k: about for k, _t, about, _h in STANDARDS}
FILE_NAMES = {k: f"{int(k[1:]):02d}-{title.replace(' ', '-')}" for k, title, _a, _h in STANDARDS}
GROUPS = list(TITLES.values())


def is_school(state) -> bool:
    return isinstance(state, dict) and state.get("edition") == EDITION


def standards(raw, owner: ev.Owner | None = None) -> dict:
    """Each element's note and evidence: (with an owner) only files that are really theirs; anything else is dropped."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for key in TITLES:
        got = raw.get(key) if isinstance(raw.get(key), dict) else {}
        files = portfolio._owned(got.get("files"), owner, ("evidence", "personal"), MAX_PER_STANDARD)
        out[key] = {"note": portfolio.para(got.get("note"), NOTE_LEN), "files": files}
    return out


def missing(state: dict, owner: ev.Owner) -> list[tuple[str, list[str]]]:
    """For each element, the titles of files the page lists that the server no longer has for this owner."""
    kept = standards(state.get("standards"), owner)
    raw = state.get("standards") if isinstance(state.get("standards"), dict) else {}
    out = []
    for key, title in TITLES.items():
        got = raw.get(key) if isinstance(raw.get(key), dict) else {}
        ids = {f["id"] for f in kept[key]["files"]}
        gone = [portfolio.t(d.get("title"), 160) or "ملف" for d in (got.get("files") or []) if isinstance(d, dict) and d.get("id") not in ids]
        if gone:
            out.append((f"عنصر «{title}»", gone[:MAX_PER_STANDARD]))
    return out


def sections(state: dict, owner: ev.Owner | None = None) -> dict:
    """The parts that have content, by key: the teacher's documents, then each element."""
    import portfolio_exporters as px
    out = {}
    personal = px.section_personal(state, owner)
    if personal.blocks:
        out["personal"] = personal
    for key, std in standards(state.get("standards"), owner).items():
        sec = px.Section(key, TITLES[key])
        sec.p(std["note"])
        rows = []
        if owner is not None:
            for f in std["files"]:
                got = ev.read(owner, f["id"])
                if not got:
                    continue
                meta, data = got
                try:
                    pdf = data if meta["ext"] == "pdf" else px._image_page(f["title"], data)
                    pages = px._pages(pdf)
                except Exception:  # a file that cannot be drawn is named, never fatal
                    sec.p(f"تعذّر إرفاق «{f['title']}».", True)
                    continue
                sec.attachments.append((TITLES[key], f["title"], pdf))
                rows.append([str(len(rows) + 1), f["title"], str(pages)])
        if rows:
            sec.table(["م", "الشاهد", "الصفحات"], rows, [0.08, 0.77, 0.15])
        if sec.blocks:
            out[key] = sec
    return out
