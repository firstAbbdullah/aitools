# منصة أدوات الإنتاجية اليومية

منصة ويب عربية (RTL) مبنية بـ FastAPI، تعتمد على وحدات أدوات مستقلة قابلة للإضافة.

## التشغيل

```bash
pip install -r requirements.txt
export ADMIN_PASSWORD='كلمة-مرور-قوية'      # الافتراضي admin123
export GEMINI_API_KEY='...'                 # اختياري، ويمكن ضبطه من لوحة التحكم
uvicorn main:app --host 0.0.0.0 --port 8000
```

- صفحة المستخدم: `http://localhost:8000/`
- لوحة التحكم: `http://localhost:8000/admin`

متغيرات اختيارية: `SECRET_KEY` (توقيع الجلسات، يُولَّد تلقائيًا ويُحفظ)، `DATA_DIR` (مكان حفظ الإعدادات والإحصائيات والأخطاء، افتراضيًا `data/`)، `COOKIE_SECURE=1` عند التشغيل خلف HTTPS.

## البنية

| الملف | الدور |
|---|---|
| `main.py` | المسارات (المستخدم `/tools/...`، الأدمن `/admin/...`) |
| `auth.py` | جلسة الأدمن (كوكي موقّع HttpOnly + حماية من تكرار المحاولات) |
| `storage.py` | الإعدادات، الإحصائيات، سجل الأخطاء (JSON في `DATA_DIR`) |
| `llm.py` | استدعاء Gemini (`gemini-2.5-flash`، مخرجات JSON) |
| `analyzer.py` | قراءة Excel/PDF، دمج الخلايا، تصحيح اتجاه النص العربي، توحيد الأيام والفترات، كشف التعارضات |
| `exporters.py` | تصدير Excel (RTL) و PDF (ReportLab + arabic-reshaper + python-bidi + خط Amiri المدمج) |
| `tools/` | سجل الأدوات؛ كل أداة صنف يرث `tools.base.Tool` |
| `templates/user.html`, `templates/admin.html` | الواجهتان المنفصلتان |
| `templates/tools/<id>.html`, `static/js/<id>.js` | واجهة كل أداة |

## آلية التحليل (أداة جداول المدربين)

1. Excel (`xlsx`/`xls`) و PDF النصي يُقرأ برمجيًا أولًا (openpyxl/xlrd/pdfplumber) مع فك الخلايا المدمجة.
2. يُكتشف شكل الجدول تلقائيًا: قائمة (عمود لكل حقل) أو شبكة (أيام × فترات، مع عناوين مدمجة).
3. يُستدعى Gemini فقط عند ضعف جودة الاستخراج من جدول شبكي، أو لملفات PDF المصوّرة، أو لصور الجداول (`png`/`jpg`/`jpeg`/`webp`، حتى 10 ميجابايت، مع تصحيح الاتجاه وتصغير الصور الكبيرة)، وتُخزَّن النتائج مؤقتًا لكل ملف لتجنب الطلبات المكررة.
4. الفترات تُرتَّب بدءًا من 04:30 م، والأيام من الأحد إلى الخميس.

## إضافة أداة جديدة

1. أنشئ `tools/my_tool.py` بصنف يرث `Tool` وينفّذ `process()` و `export()`.
2. سجّله في `tools/__init__.py` داخل `REGISTRY`.
3. أضف `templates/tools/my_tool.html` (وملف JS إن لزم). ستظهر تلقائيًا للمستخدم ويمكن تفعيلها/تعطيلها من لوحة التحكم.

الخط المدمج Amiri مرخّص بـ SIL OFL (`static/fonts/AMIRI-LICENSE.txt`).
