import io
import logging
import os
import re
import shutil
import unicodedata

from analyzer import AnalysisError, _is_reversed, _reverse_rtl

log = logging.getLogger("platform.pdf_text")

MIN_PAGE_CHARS = 40
OCR_LANG = os.getenv("OCR_LANG", "ara+eng")
OCR_DPI = int(os.getenv("OCR_DPI", "250"))
OCR_TIMEOUT = int(os.getenv("OCR_TIMEOUT", "60"))
_LETTERS = re.compile(r"[A-Za-z\u0600-\u06FF]")
_ARABIC = re.compile(r"[\u0600-\u06FF]")
_INVISIBLE = re.compile(r"[\u200b-\u200f\u061c\u202a-\u202e\u2066-\u2069\ufeff]")
ARABIC_DOMINANT = 0.5


def letters(text: str) -> int:
    return len(_LETTERS.findall(text or ""))


def clean(text: str) -> str:
    text = _INVISIBLE.sub("", unicodedata.normalize("NFKC", text or ""))
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def ocr_available() -> bool:
    try:
        import pymupdf  # noqa: F401
        import pytesseract
    except ImportError:
        return False
    cmd = getattr(pytesseract.pytesseract, "tesseract_cmd", "tesseract")
    return bool(shutil.which(cmd) or os.path.exists(cmd))


def page_range(total: int, start, end, max_pages: int) -> tuple[int, int, list[str]]:
    warnings = []
    try:
        s = int(start) if str(start or "").strip() else 1
        e = int(end) if str(end or "").strip() else total
    except ValueError:
        raise AnalysisError("رقم صفحة البداية أو النهاية غير صحيح.")
    if s < 1 or e < 1 or s > total:
        raise AnalysisError(f"أرقام الصفحات يجب أن تكون بين 1 و{total}.")
    e = min(e, total)
    if e < s:
        raise AnalysisError("صفحة النهاية يجب أن تكون بعد صفحة البداية.")
    if e - s + 1 > max_pages:
        if str(end or "").strip():
            raise AnalysisError(f"الحد الأقصى {max_pages} صفحة في الطلب الواحد، يرجى تضييق نطاق الصفحات.")
        e = s + max_pages - 1
        warnings.append(f"تمت معالجة الصفحات من {s} إلى {e} فقط (الحد الأقصى {max_pages} صفحة). حدّد نطاقًا آخر لبقية الكتاب.")
    return s, e, warnings


def _embedded(reader, plumber, i: int) -> tuple[str, str]:
    best, method = "", "none"
    for name, fn in (("pdfplumber", lambda: plumber.pages[i].extract_text() if plumber else ""),
                     ("pypdf", lambda: reader.pages[i].extract_text())):
        try:
            txt = fn() or ""
        except Exception as exc:
            log.warning("page %d: %s extraction failed: %s", i + 1, name, exc)
            continue
        if txt.strip() and _is_reversed(txt):
            txt = _reverse_rtl(txt)
        txt = clean(txt)
        if letters(txt) > letters(best):
            best, method = txt, name
    return best, method


def _ocr(doc, i: int) -> tuple[str, str]:
    import pytesseract
    from PIL import Image
    pix = doc[i].get_pixmap(dpi=OCR_DPI, colorspace="gray", alpha=False)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    run = lambda lang: clean(pytesseract.image_to_string(img, lang=lang, config="--psm 3", timeout=OCR_TIMEOUT))
    text, lang = run(OCR_LANG), OCR_LANG
    n = letters(text)
    if "+" in OCR_LANG and "ara" in OCR_LANG.split("+") and n and len(_ARABIC.findall(text)) / n >= ARABIC_DOMINANT:
        arabic_only = run("ara")
        if len(_ARABIC.findall(arabic_only)) >= len(_ARABIC.findall(text)) * 0.9:
            text, lang = arabic_only, "ara"
    return text, lang


def extract(data: bytes, start=None, end=None, max_pages: int = 30, min_chars: int = MIN_PAGE_CHARS) -> dict:
    import pdfplumber
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            reader.decrypt("")
        total = len(reader.pages)
    except Exception as exc:
        log.warning("cannot open PDF: %s", exc)
        raise AnalysisError("تعذر فتح ملف PDF، تأكد من أنه سليم وغير محمي بكلمة مرور.")
    if total == 0:
        raise AnalysisError("ملف PDF لا يحتوي على صفحات.")
    s, e, warnings = page_range(total, start, end, max_pages)

    try:
        plumber = pdfplumber.open(io.BytesIO(data))
    except Exception as exc:
        log.warning("pdfplumber cannot open file: %s", exc)
        plumber = None
    doc, ocr_ok, ocr_checked = None, False, False
    pages, report = [], []
    try:
        for i in range(s - 1, e):
            text, method = _embedded(reader, plumber, i)
            if letters(text) < min_chars:
                if not ocr_checked:
                    ocr_ok, ocr_checked = ocr_available(), True
                    if not ocr_ok:
                        log.warning("OCR unavailable (tesseract or PyMuPDF missing); image pages will be skipped")
                if ocr_ok:
                    try:
                        if doc is None:
                            import pymupdf
                            doc = pymupdf.open(stream=data, filetype="pdf")
                        ocr_text, lang = _ocr(doc, i)
                        if letters(ocr_text) > letters(text):
                            text, method = ocr_text, f"ocr:{lang}"
                    except Exception as exc:
                        log.warning("page %d: OCR failed: %s: %s", i + 1, type(exc).__name__, exc)
            n = letters(text)
            status = "ok" if n >= min_chars else "empty"
            log.info("page %d: method=%s chars=%d letters=%d status=%s", i + 1, method, len(text), n, status)
            report.append({"page": i + 1, "method": method, "chars": len(text), "status": status})
            if status == "ok":
                pages.append(f"[صفحة {i + 1}]\n{text}")
    finally:
        if plumber:
            plumber.close()
        if doc is not None:
            doc.close()

    empty = [r["page"] for r in report if r["status"] == "empty"]
    if empty and len(empty) < len(report):
        shown = "، ".join(map(str, empty[:10])) + ("…" if len(empty) > 10 else "")
        warnings.append(f"تعذر قراءة نص واضح من الصفحات: {shown}، وتم تجاوزها.")
    methods = {}
    for r in report:
        methods[r["method"]] = methods.get(r["method"], 0) + 1
    log.info("extract summary pages=%d-%d methods=%s skipped=%d", s, e, methods, len(empty))
    return {"text": "\n\n".join(pages), "start": s, "end": e, "warnings": warnings, "pages": report,
            "ocr_available": ocr_ok if ocr_checked else None}
