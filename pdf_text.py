import io
import logging
import os
import re
import shutil
import signal
import subprocess
import time
import unicodedata

from analyzer import AnalysisError, _is_reversed, _reverse_rtl

log = logging.getLogger("platform.pdf_text")

MIN_PAGE_CHARS = 40


def _env_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(os.getenv(name, default))))
    except ValueError:
        return default


OCR_LANG = os.getenv("OCR_LANG", "ara+eng")
OCR_DPI = _env_int("OCR_DPI", 120, 72, 200)            # low DPI keeps each page fast
OCR_MAX_WIDTH = _env_int("OCR_MAX_WIDTH", 1800, 800, 3000)
OCR_TIMEOUT = _env_int("OCR_TIMEOUT", 18, 5, 20)       # hard limit per page, seconds
OCR_BUDGET = _env_int("OCR_BUDGET", 90, 20, 600)       # total OCR time per request, seconds
OCR_MAX_TIMEOUTS = 2                                    # consecutive timeouts before OCR is stopped
# one thread per tesseract run avoids CPU contention on small (Render) instances
os.environ.setdefault("OMP_THREAD_LIMIT", "1")
_LETTERS = re.compile(r"[A-Za-z\u0600-\u06FF]")
_ARABIC = re.compile(r"[\u0600-\u06FF]")
_LATIN_NOISE = re.compile(r"(?<!\S)(?:[A-Za-z]{1,2}|[^\w\s\u0600-\u06FF]{1,3}[A-Za-z]{0,3}[^\w\s\u0600-\u06FF]*)(?!\S)")
_INVISIBLE = re.compile(r"[\u200b-\u200f\u061c\u202a-\u202e\u2066-\u2069\ufeff]")
ARABIC_DOMINANT = 0.5


def letters(text: str) -> int:
    return len(_LETTERS.findall(text or ""))


def clean(text: str) -> str:
    text = _INVISIBLE.sub("", unicodedata.normalize("NFKC", text or ""))
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


class OcrTimeout(Exception):
    pass


def _tesseract_cmd() -> str:
    cmd = os.getenv("TESSERACT_CMD")
    if cmd:
        return cmd
    try:
        import pytesseract
        return getattr(pytesseract.pytesseract, "tesseract_cmd", "tesseract") or "tesseract"
    except ImportError:
        return "tesseract"


def ocr_available() -> bool:
    try:
        import pymupdf  # noqa: F401
    except ImportError:
        return False
    cmd = _tesseract_cmd()
    return bool(shutil.which(cmd) or os.path.exists(cmd))


MSG_OCR_SLOW = ("تعذر قراءة الصفحات المصوّرة المحددة في الوقت المسموح. جرّب نطاق صفحات أصغر، "
                "أو نسخة PDF نصية أو أوضح من الملف.")


def no_text_message(ext: dict, default: str) -> str:
    """User-facing message when an extraction produced no usable text."""
    return MSG_OCR_SLOW if ext.get("ocr_timeouts") else default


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


def _garbled(text: str) -> bool:
    """Text whose characters are broken (wrong font maps): better to OCR the page than to pass it on."""
    import pdf_embedded
    q = pdf_embedded.quality(text)
    return not q["ok"] and q["reason"] != "few"


def _embedded(reader, plumber, i: int, doc=None) -> tuple[str, str]:
    """The page's own text. First choice: words rebuilt from the glyph positions (Arabic in reading order,
    presentation forms and reversed lam-alef repaired); pdfplumber and pypdf when that reads clearly less.
    Garbled text counts as none, so the page goes to OCR."""
    cands = []
    if doc is not None:
        try:
            import pdf_ocr
            cands.append(("glyphs", clean(pdf_ocr.page_text(doc[i]))))
        except Exception as exc:
            log.warning("page %d: glyph reading failed: %s: %s", i + 1, type(exc).__name__, exc)
    for name, fn in (("pdfplumber", lambda: plumber.pages[i].extract_text() if plumber else ""),
                     ("pypdf", lambda: reader.pages[i].extract_text())):
        try:
            txt = fn() or ""
        except Exception as exc:
            log.warning("page %d: %s extraction failed: %s", i + 1, name, exc)
            continue
        if txt.strip() and _is_reversed(txt):
            txt = _reverse_rtl(txt)
        cands.append((name, clean(txt)))
    good = [(name, txt) for name, txt in cands if txt and not _garbled(txt)]
    if not good:
        return "", "garbled" if any(txt for _, txt in cands) else "none"
    most = max(letters(txt) for _, txt in good)
    name, txt = next((n, t) for n, t in good if letters(t) >= 0.9 * most)
    return txt, name


OCR_MAX_PIXELS = 12_000_000                             # a page bitmap never grows past ~12 MB


def _render_dpi(width_pt: float, height_pt: float) -> float:
    """DPI for one page: OCR_DPI for normal pages, lower for giant ones (a PDF can declare a page
    of 200 x 200 inches, which at 120 DPI would be a 576-megapixel bitmap)."""
    w, h = max(float(width_pt), 1.0) / 72, max(float(height_pt), 1.0) / 72   # inches
    dpi = min(float(OCR_DPI), OCR_MAX_WIDTH * 2 / w, (OCR_MAX_PIXELS / (w * h)) ** 0.5)
    return max(int(dpi), 1)


def _page_image(doc, i: int) -> bytes:
    """Render a page small and grayscale; returns PNG bytes for tesseract."""
    from PIL import Image
    page = doc[i]
    pix = page.get_pixmap(dpi=_render_dpi(page.rect.width, page.rect.height), colorspace="gray", alpha=False)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    if img.width > OCR_MAX_WIDTH:
        img = img.resize((OCR_MAX_WIDTH, max(1, round(img.height * OCR_MAX_WIDTH / img.width))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False, compress_level=1)
    return buf.getvalue()


def _run_tesseract(png: bytes, lang: str, timeout: float, args: tuple = ("--psm", "3")) -> str:
    """One tesseract run fed through stdin, in its own process group so a timeout kills everything it started."""
    env = dict(os.environ, OMP_THREAD_LIMIT=os.environ.get("OMP_THREAD_LIMIT", "1"))
    proc = subprocess.Popen([_tesseract_cmd(), "stdin", "stdout", "-l", lang, *args], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, start_new_session=True)
    try:
        out, err = proc.communicate(png, timeout=max(1.0, timeout))
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        raise OcrTimeout(f"tesseract exceeded {timeout:.0f}s")
    except BaseException:
        _kill_group(proc)
        raise
    if proc.returncode != 0:
        raise RuntimeError(err.decode("utf-8", "replace").strip()[-300:] or f"exit {proc.returncode}")
    return out.decode("utf-8", "replace")


def _kill_group(proc) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        proc.kill()
    try:
        proc.communicate(timeout=3)  # reap: no zombie left behind
    except Exception:
        pass


def _strip_latin_noise(text: str) -> str:
    """On Arabic pages the eng model emits stray 1-2 letter Latin fragments; drop them (single pass, no rerun)."""
    n = letters(text)
    if not n or len(_ARABIC.findall(text)) / n < ARABIC_DOMINANT:
        return text
    return "\n".join(re.sub(r"[ \t]{2,}", " ", _LATIN_NOISE.sub("", line)).strip() for line in text.split("\n"))


# a line that holds real English or code: a word of five letters or more, or a call such as print(
_REAL_LATIN = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\(|[A-Za-z][A-Za-z_0-9]{4,}")


def _merge_code_lines(arabic_only: str, mixed: str) -> str:
    """The Arabic reading is the better one for Arabic, but it turns English words and program code into
    nonsense («المعامل (00673101)» for «(operator)», a line of Python into Arabic letters). Where the two
    readings have the same lines, a line with real English or code in the mixed reading is taken from it."""
    a, m = arabic_only.split("\n"), mixed.split("\n")
    if len(a) != len(m):
        return arabic_only if len(_REAL_LATIN.findall(mixed)) < 3 else mixed
    return "\n".join(y if _REAL_LATIN.search(y) else x for x, y in zip(a, m))


def _ocr(doc, i: int, timeout: float = OCR_TIMEOUT) -> tuple[str, str]:
    """One page, one time limit. A quick Arabic-only refinement runs only when the first pass finished
    in under half the limit; it is never a retry after a failure or timeout."""
    t0 = time.monotonic()
    png = _page_image(doc, i)
    raw_mixed = _run_tesseract(png, OCR_LANG, timeout)
    text, lang = clean(raw_mixed), OCR_LANG
    n = letters(text)
    left = timeout - (time.monotonic() - t0)
    arabic = len(_ARABIC.findall(text))
    if "ara" in OCR_LANG.split("+") and "+" in OCR_LANG and n and arabic / n >= ARABIC_DOMINANT:
        if left > timeout / 2:
            try:
                raw_ara = _run_tesseract(png, "ara", left)
                refined = clean(_merge_code_lines(raw_ara, raw_mixed))
                if len(_ARABIC.findall(refined)) >= arabic * 0.9:
                    return refined, "ara"
            except OcrTimeout:
                log.info("page %d: Arabic refinement skipped (time limit)", i + 1)
        text = clean(_strip_latin_noise(text))
    return text, lang


def _lossy_words(text: str) -> int:
    """Words with a letter the text layer could not name (U+FFFD inside or at the edge of an Arabic word)."""
    return len(re.findall(r"[؀-ۿ]\ufffd|\ufffd[؀-ۿ]", text or ""))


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
    try:
        import pymupdf
        doc = pymupdf.open(stream=data, filetype="pdf")
        if doc.needs_pass:
            doc.authenticate("")
    except Exception as exc:
        log.warning("PyMuPDF cannot open file: %s", exc)
        doc = None
    ocr_ok, ocr_checked = False, False
    pages, report = [], []
    ocr_spent, timeouts_in_row, ocr_stopped_at = 0.0, 0, None
    try:
        for i in range(s - 1, e):
            text, method = _embedded(reader, plumber, i, doc)
            # letters the file draws with no character behind them (a ligature such as «ني» or «بر» with no
            # map) leave «�» inside words: «الثاي�» for «الثاني». Few on the page, but each makes a word wrong,
            # so such a page is read from its picture as well, and that reading is kept when it is as full
            lossy = _lossy_words(text) >= 2
            if letters(text) < min_chars or lossy:
                if not ocr_checked:
                    ocr_ok, ocr_checked = ocr_available(), True
                    if not ocr_ok:
                        log.warning("OCR unavailable (tesseract or PyMuPDF missing); image pages will be skipped")
                remaining = OCR_BUDGET - ocr_spent
                if ocr_ok and ocr_stopped_at is None and remaining < 3:
                    ocr_stopped_at = i + 1
                    log.warning("page %d: OCR budget of %ds used up; remaining image pages skipped", i + 1, OCR_BUDGET)
                if ocr_ok and ocr_stopped_at is None:
                    t0 = time.monotonic()
                    try:
                        if doc is None:
                            import pymupdf
                            doc = pymupdf.open(stream=data, filetype="pdf")
                        ocr_text, lang = _ocr(doc, i, min(OCR_TIMEOUT, remaining))
                        timeouts_in_row = 0
                        if letters(ocr_text) > letters(text) or (lossy and letters(ocr_text) >= 0.85 * letters(text)
                                                                 and _lossy_words(ocr_text) < _lossy_words(text)):
                            text, method = ocr_text, f"ocr:{lang}"
                    except OcrTimeout as exc:
                        timeouts_in_row += 1
                        method = "ocr:timeout"
                        log.warning("page %d: OCR timeout after %.1fs (%s); moving to next page", i + 1, time.monotonic() - t0, exc)
                        if timeouts_in_row >= OCR_MAX_TIMEOUTS:
                            ocr_stopped_at = i + 2
                            log.warning("OCR stopped after %d consecutive timeouts", timeouts_in_row)
                    except Exception as exc:
                        method = "ocr:failed"
                        log.warning("page %d: OCR failed: %s: %s", i + 1, type(exc).__name__, exc)
                    finally:
                        ocr_spent += time.monotonic() - t0
                        log.info("page %d: OCR took %.1fs (total %.1fs)", i + 1, time.monotonic() - t0, ocr_spent)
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

    if ocr_stopped_at is not None and ocr_stopped_at <= e:
        warnings.append(f"توقفت قراءة الصفحات المصوّرة عند الصفحة {ocr_stopped_at} لأنها استغرقت وقتًا طويلًا. "
                        "حدّد نطاق صفحات أصغر أو استخدم نسخة PDF نصية.")
    empty = [r["page"] for r in report if r["status"] == "empty"]
    if empty and len(empty) < len(report):
        shown = "، ".join(map(str, empty[:10])) + ("…" if len(empty) > 10 else "")
        warnings.append(f"تعذر قراءة نص واضح من الصفحات: {shown}، وتم تجاوزها.")
    methods = {}
    for r in report:
        methods[r["method"]] = methods.get(r["method"], 0) + 1
    log.info("extract summary pages=%d-%d methods=%s skipped=%d ocr_seconds=%.1f", s, e, methods, len(empty), ocr_spent)
    return {"text": "\n\n".join(pages), "start": s, "end": e, "warnings": warnings, "pages": report,
            "ocr_available": ocr_ok if ocr_checked else None, "ocr_seconds": round(ocr_spent, 1),
            "ocr_timeouts": sum(1 for r in report if r["method"] == "ocr:timeout")}
