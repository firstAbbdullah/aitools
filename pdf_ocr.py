"""مُحوِّل PDF إلى نصي قابل للبحث.

Every page is checked first: when its own text layer reads as clear Arabic/English it is used as it is (words
rebuilt from the glyph positions by pdf_embedded, no OCR); OCR runs only on pages without text, scans with a
little text on them, and pages whose text layer is garbled. A text layer that copies badly (presentation forms,
reversed lam-alef, spaced letters, broken characters) is replaced in the output by a correct invisible one over
the same page drawn with its text as vector outlines.

Scanned (image-only) or mixed PDFs are read page by page with tesseract: the page is rendered grayscale at a
balanced resolution, the contrast is stretched when the scan is faint, and tesseract returns every word with its
box (TSV). From those boxes we rebuild the text: rows of a table stay rows, neighbouring cells are kept apart
(a tab between them), and the reading order of mixed Arabic/English lines follows the Unicode bidi rules.
Numbers and symbols inside Arabic lines get a second look with the English model, which reads %, $, # and
Latin letters far better. Finally PyMuPDF writes a new PDF: the original page untouched, with an invisible
text layer (Amiri, glyphs in visual order like any other PDF) placed on each word, so it can be searched,
selected and copied. Each page is its own request with its own time limit: a slow page never sinks the rest.
"""
import csv
import gc
import io
import json
import logging
import re
import secrets
import time
from pathlib import Path

import branding
import safety
import storage
import tempfiles
from analyzer import AnalysisError, _is_reversed, _reverse_rtl
import pdf_embedded
import pdf_text

log = logging.getLogger("platform.pdf_ocr")

MAX_PAGES = 40                       # pages per file in one job
MAX_PIXELS = 16_000_000              # bitmap cap per page (A4 at 300 DPI is 8.7 MP)
DPI_CHOICES = (150, 200, 300)
DEFAULT_DPI = 150                    # balanced: overall accuracy matches 200 in tests, with less memory and time per page
TIMEOUT_CHOICES = (15, 30, 60)
DEFAULT_TIMEOUT = 30
LANGS = {"ara+eng": "عربي + إنجليزي", "ara": "عربي فقط", "eng": "إنجليزي فقط"}
CELL_GAP = 1.8                       # a gap wider than 1.8 x the line height separates two table cells
CACHE_TTL = 2 * 3600
CACHE_MAX_BYTES = 800 * 1024 * 1024
CACHE_DIR = storage.DATA_DIR / "cache" / "pdf_ocr"
FONT_DIR = Path(__file__).parent / "static" / "fonts"
FALLBACK_FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",)
EXPIRED_MSG = "انتهت صلاحية الملف المرفوع على الخادم؛ ارفعه مرة أخرى."
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")
_ARABIC = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
_LATIN = re.compile(r"[A-Za-z]")
_DIGIT = re.compile(r"[0-9٠-٩۰-۹]")
_MARKS = re.compile(r"[​-‏؜‪-‮⁦-⁩﻿]")
_SYMBOLS = set("%$#@&€£¥+=*")


# ---------------------------------------------------------------- cache (one uploaded file per token)

def _cache() -> tempfiles.Cache:
    """This tool's cache, registered with the shared sweeper (re-read so the limits can be changed at runtime)."""
    return tempfiles.register("pdf_ocr", CACHE_DIR, CACHE_TTL, CACHE_MAX_BYTES, ('pdf', 'json'))


def _clean_cache() -> None:
    tempfiles.sweep(_cache())


_cache()  # known to the background sweeper from the start


def _path(token, suffix: str) -> Path:
    if not isinstance(token, str) or not _TOKEN_RE.match(token):
        raise ValueError(EXPIRED_MSG)
    path = safety.contained(CACHE_DIR, CACHE_DIR / f"{token}.{suffix}")
    if path is None:
        raise ValueError(EXPIRED_MSG)
    return path


def _meta(token) -> dict:
    path = _path(token, "json")
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(EXPIRED_MSG)
    path.touch()
    return meta


def _source(token) -> bytes:
    try:
        path = _path(token, "pdf")
        data = path.read_bytes()
    except OSError:
        raise ValueError(EXPIRED_MSG)
    path.touch()
    return data


def _page_file(token, n: int) -> Path:
    return _path(token, f"p{int(n)}.json")


# ---------------------------------------------------------------- options

def options(raw: dict) -> dict:
    raw = raw if isinstance(raw, dict) else {}

    def pick(key, choices, default, cast=int):
        try:
            value = cast(raw.get(key, default))
        except (TypeError, ValueError):
            return default
        return value if value in choices else default

    def flag(key, default=True):
        value = raw.get(key, default)
        return value not in (False, 0, "0", "false", "off", "") if value is not None else default

    return {"lang": pick("lang", LANGS, "ara+eng", str), "dpi": pick("dpi", DPI_CHOICES, DEFAULT_DPI),
            "timeout": pick("timeout", TIMEOUT_CHOICES, DEFAULT_TIMEOUT), "contrast": flag("contrast"),
            "tables": flag("tables"), "symbols": flag("symbols"), "force": flag("force", False)}


# ---------------------------------------------------------------- step 1: upload

def _open(data: bytes):
    import pymupdf
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        log.warning("cannot open PDF: %s", exc)
        raise AnalysisError("تعذر فتح ملف PDF؛ تأكد من أنه ملف سليم.")
    if doc.needs_pass and not doc.authenticate(""):
        doc.close()
        raise AnalysisError("ملف PDF محمي بكلمة مرور؛ أزل الحماية ثم ارفعه مرة أخرى.")
    return doc


def start(files: list[tuple[str, bytes]], opts: dict) -> dict:
    if len(files) != 1:
        raise AnalysisError("ارفع ملف PDF واحدًا.")
    name, data = files[0]
    if not name.lower().endswith(".pdf") or not data.lstrip()[:5].startswith(b"%PDF"):
        raise AnalysisError("الملف ليس PDF صالحًا.")
    doc = _open(data)
    try:
        total = doc.page_count
        if total == 0:
            raise AnalysisError("ملف PDF لا يحتوي على صفحات.")
        s, e, warnings = pdf_text.page_range(total, opts.get("start"), opts.get("end"), MAX_PAGES)
        pages = [_classify(doc[i], i + 1) for i in range(s - 1, e)]
    finally:
        doc.close()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _clean_cache()
    token = secrets.token_urlsafe(24)
    tempfiles.write_atomic(_path(token, "pdf"), data)
    meta = {"name": Path(name).name[:200], "total": total, "start": s, "end": e, "pages": pages}
    tempfiles.write_atomic(_path(token, "json"), json.dumps(meta, ensure_ascii=False))
    scans = sum(p["kind"] == "scan" for p in pages)
    log.info("pdf_ocr upload name=%s pages=%d range=%d-%d scans=%d", meta["name"], total, s, e, scans)
    return {"token": token, **meta, "scans": scans, "warnings": warnings, "max_pages": MAX_PAGES}


# ---------------------------------------------------------------- the original page as a picture (side-by-side view)

VIEW_WIDTH = 900  # pixels: sharp enough to read beside the text, small enough to send quickly


def page_view(payload: dict) -> dict:
    """The page as it looks in the uploaded file (colour, rotation applied), as a small JPEG data URL, so the
    page can show the original next to the text read from it. Only pages of the chosen range."""
    import base64
    import pymupdf
    from PIL import Image
    payload = payload if isinstance(payload, dict) else {}
    meta = _meta(payload.get("token"))
    try:
        n = int(payload.get("page"))
    except (TypeError, ValueError):
        raise ValueError("رقم الصفحة غير صحيح.")
    if not any(p["n"] == n for p in meta["pages"]):
        raise ValueError("الصفحة خارج النطاق المحدد.")
    doc = _open(_source(payload.get("token")))
    try:
        page = doc[n - 1]
        dpi = max(30, min(110, int(VIEW_WIDTH * 72 / max(page.rect.width, 1))))
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        del pix
    finally:
        doc.close()
        _release()
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=78, optimize=True)
    return {"page": n, "width": img.width, "height": img.height,
            "src": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()}


# ---------------------------------------------------------------- step 2: one page

def _image_cover(page) -> float:
    """Share of the page covered by pictures (a scan with a small text footer is still a scan)."""
    try:
        area = abs(page.rect)
        boxes = [page.rect & r["bbox"] for r in page.get_image_info()]
        return min(1.0, sum(abs(b) for b in boxes if not b.is_empty) / area) if area else 0.0
    except Exception:
        return 0.0


def _classify(page, n: int) -> dict:
    """text: the page's own text is readable, use it as it is (no OCR). scan: OCR it; layer says what text the
    page already has: none, broken (unreadable characters: replaced in the output) or partial (a picture of text
    with a little real text on it, such as a scanner footer: kept)."""
    try:
        q = pdf_embedded.quality(page.get_text("text"))
    except Exception:
        q = {"ok": False, "letters": 0}
    if q["ok"] and not (q["letters"] < 200 and _image_cover(page) > 0.6):
        return {"n": n, "kind": "text"}
    layer = "none" if q["letters"] < 5 else "partial" if q["ok"] else "broken"
    return {"n": n, "kind": "scan", "layer": layer}


def _render(page, dpi: int):
    """Grayscale bitmap of the page as shown (rotation applied), never above MAX_PIXELS."""
    import pymupdf
    from PIL import Image
    w_in, h_in = max(page.rect.width, 1) / 72, max(page.rect.height, 1) / 72
    dpi = max(36, min(dpi, int((MAX_PIXELS / (w_in * h_in)) ** 0.5)))
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    del pix
    _release()
    return img, dpi


def _release() -> None:
    """MuPDF keeps decoded page images in a global cache (up to 256 MB): empty it after each page so the
    server's memory stays flat however many pages are converted."""
    import pymupdf
    try:
        pymupdf.TOOLS.store_shrink(100)
    except Exception:  # an older PyMuPDF without the call: memory is still capped by MuPDF itself
        pass


def _enhance(img):
    """Stretch the contrast of faint or grey scans; a clean black-on-white page is left as it is."""
    from PIL import ImageOps
    hist = img.histogram()
    total, acc, lo, hi = sum(hist), 0, 0, 255
    for v, n in enumerate(hist):
        acc += n
        if acc >= total * 0.01:
            lo = v
            break
    acc = 0
    for v in range(255, -1, -1):
        acc += hist[v]
        if acc >= total * 0.01:
            hi = v
            break
    if hi - lo < 200 or lo > 40:
        return ImageOps.autocontrast(img, cutoff=1)
    return img


def _tsv(png: bytes, lang: str, dpi: int, timeout: float) -> list[dict]:
    out = pdf_text._run_tesseract(png, lang, timeout, ("--psm", "3", "--dpi", str(dpi), "-c", "preserve_interword_spaces=1", "tsv"))
    words = []
    for r in csv.DictReader(io.StringIO(out), delimiter="\t", quoting=csv.QUOTE_NONE):
        if r.get("level") != "5":
            continue
        text = _MARKS.sub("", r.get("text") or "").strip()
        if not text:
            continue
        try:
            box = [int(r[k]) for k in ("left", "top", "width", "height")]
            conf = float(r.get("conf") or 0)
        except (TypeError, ValueError):
            continue
        words.append({"t": text, "x0": box[0], "y0": box[1], "x1": box[0] + box[2], "y1": box[1] + box[3], "c": round(conf),
                      "line": (int(r["block_num"]), int(r["par_num"]), int(r["line_num"]))})
    return words


def _digits(text: str) -> str:
    return "".join(_DIGIT.findall(text))


def _is_subsequence(small: str, big: str) -> bool:
    it = iter(big)
    return all(ch in it for ch in small)


def _symbol_fix(words: list[dict], eng: list[dict]) -> int:
    """Inside Arabic lines the Arabic model often reads %, $ or a Latin letter next to digits as more digits
    (85% -> 9685, 23H2 -> 23112). Take the English reading of such a word only when it is clearly the same
    word: same place, the same digits in the same order, and it adds the symbol or letter that was lost."""
    arabic_lines = {w["line"] for w in words if _ARABIC.search(w["t"])}
    fixed = 0
    for w in words:
        if w["line"] not in arabic_lines or _ARABIC.search(w["t"]) or not _DIGIT.search(w["t"]):
            continue
        area = max(1, (w["x1"] - w["x0"]) * (w["y1"] - w["y0"]))
        best, best_ov = None, 0.0
        for e in eng:
            ix = min(w["x1"], e["x1"]) - max(w["x0"], e["x0"])
            iy = min(w["y1"], e["y1"]) - max(w["y0"], e["y0"])
            if ix <= 0 or iy <= 0:
                continue
            ov = ix * iy / max(area, (e["x1"] - e["x0"]) * (e["y1"] - e["y0"]))
            if ov > best_ov:
                best, best_ov = e, ov
        if not best or best_ov < 0.5 or _ARABIC.search(best["t"]) or best["t"] == w["t"]:
            continue
        de, dw = _digits(best["t"]), _digits(w["t"])
        # the Arabic model reads a percent sign as "96" or "90" (29% -> 9629): when the English reading sees a
        # % in the same place, the remaining digits are the number
        if "%" in best["t"] and w["t"] == dw and 3 <= len(dw) <= 5 and dw[:2] in ("96", "90"):
            w["t"], w["c"] = "%" + dw[2:], max(w["c"], best["c"])  # as seen, like the other readings
            fixed += 1
            continue
        if best["c"] < 50:
            continue
        gained = (set(best["t"]) & _SYMBOLS) - set(w["t"]) or (bool(_LATIN.search(best["t"])) and not _LATIN.search(w["t"]))
        if de and _is_subsequence(de, dw) and len(de) >= len(dw) - 2 and gained:
            w["t"], w["c"] = best["t"], best["c"]
            fixed += 1
    return fixed


def _kind(text: str) -> str:
    if _ARABIC.search(text):
        return "R"
    if _LATIN.search(text):
        return "L"
    return "N"  # numbers, symbols, punctuation


_MIRROR = str.maketrans("()[]{}<>", ")(][}{><")
_EDGE_SYMBOL = re.compile(r"([#%$€£٪]*)(\d[\d.,/:\-]*)([#%$€£٪]*)")
_LEAD_PUNCT = re.compile(r"([.,;:!?)\]،؛]+)([#%$€£٪]*)(\d[\d.,/:\-]*)([#%$€£٪]*)")


def _glyphs(word: str) -> str:
    """Order of the glyphs of a word in the invisible layer. PDF readers expect Arabic drawn left to right
    (reversed, digits kept left to right) and turn it back into logical text; other words stay logical.
    Brackets are not mirrored: of the readers tested (pdf.js, PDFium, Poppler, MuPDF) this copies best."""
    if not _ARABIC.search(word):
        return word
    from bidi.algorithm import get_display
    return get_display(word, base_dir="R").translate(_MIRROR)


def _token_logical(word: str, rtl: bool) -> str:
    """Tesseract returns a number with a symbol on one side as seen (12#, %85). Inside an Arabic line the
    bidi rules put that symbol on the other side, so the stored (logical) text is #12, 85%, $1,250."""
    if not rtl:
        return word
    m = _EDGE_SYMBOL.fullmatch(word)
    if m and bool(m.group(1)) != bool(m.group(3)):
        return m.group(3) + m.group(2) + m.group(1)
    # closing punctuation seen on the left of a number: ".)346#" is "#346)." in reading order
    m = _LEAD_PUNCT.fullmatch(word)
    if m and (m.group(2) or m.group(4)):
        return _token_logical(m.group(2) + m.group(3) + m.group(4), rtl) + m.group(1)[::-1]
    return word


def _logical_order(tokens: list[dict], rtl: bool) -> list[dict]:
    """Reading order of the words of one cell/line from their left-to-right positions (simplified bidi at
    word level): in an Arabic line, words go right to left except runs of Latin words (with the numbers and
    symbols between them), which keep their left-to-right order; the reverse for an English line."""
    vis = sorted(tokens, key=lambda w: w["x0"])
    if not vis:
        return []
    kinds = [_kind(w["t"]) for w in vis]
    strong = "L" if rtl else "R"
    # a neutral word takes the direction of its strong neighbours when both sides agree
    resolved = []
    for i, k in enumerate(kinds):
        if k != "N":
            resolved.append(k)
            continue
        left = next((kinds[j] for j in range(i - 1, -1, -1) if kinds[j] != "N"), None)
        right = next((kinds[j] for j in range(i + 1, len(kinds)) if kinds[j] != "N"), None)
        # a number right after a Latin word belongs to it ("Windows 11", "Dec 2026")
        joins = left == strong and (right == strong or (rtl and _DIGIT.search(vis[i]["t"])))
        resolved.append(strong if joins else ("R" if rtl else "L"))
    runs, cur = [], [vis[0]]
    for i in range(1, len(vis)):
        same = (resolved[i] == strong) == (resolved[i - 1] == strong)
        if same:
            cur.append(vis[i])
        else:
            runs.append((resolved[i - 1] == strong, cur))
            cur = [vis[i]]
    runs.append((resolved[-1] == strong, cur))
    if rtl:  # base right to left: runs from right to left; Latin runs keep their inner order
        return [w for is_l, run in reversed(runs) for w in (run if is_l else reversed(run))]
    return [w for is_r, run in runs for w in (reversed(run) if is_r else run)]


def _fix_parens(text: str) -> str:
    """Tesseract sometimes returns the mirrored bracket in Arabic text: ")30 سم)" -> "(30 سم)"."""
    opens, closes = text.count("("), text.count(")")
    first = re.search(r"[()]", text)
    last = re.search(r"[()][^()]*$", text)
    if first and last and first.group() == ")" and last.group()[0] == "(":
        return text.translate(str.maketrans("()", ")("))
    if opens == 0 and closes == 2:
        return text.replace(")", "(", 1)
    if closes == 0 and opens == 2:
        i = text.rfind("(")
        return text[:i] + ")" + text[i + 1:]
    return text


def _median(values: list[float], default: float = 1.0) -> float:
    values = sorted(values)
    return values[len(values) // 2] if values else default


def _ruled(rules, x0: float, x1: float, y0: float, y1: float) -> bool:
    """Is there a drawn vertical border between x0 and x1 at this height?"""
    mid = (y0 + y1) / 2
    return any(x0 < x < x1 and ry0 <= mid <= ry1 for x, ry0, ry1 in rules or ())


def _column(rules, x0: float, x1: float, y: float):
    """The two vertical borders around x0..x1 at height y, or None."""
    left = [x for x, ry0, ry1 in rules if x <= x0 + 0.5 and ry0 <= y <= ry1]
    right = [x for x, ry0, ry1 in rules if x >= x1 - 0.5 and ry0 <= y <= ry1]
    return (max(left), min(right)) if left and right else None


def _continues(prev: dict, row: dict, cells: list, h: float, rules, hrules) -> bool:
    """A table cell whose text wraps onto a second line: the line sits right under the previous row, every piece
    of it inside a bordered column that the previous row also uses, with no horizontal border between. Its
    words join those cells (as their next line) instead of making a row of their own."""
    last = prev.get("last", prev["row"])
    if not rules or not (-0.2 * h <= row["y0"] - last["y1"] < 0.9 * h):
        return False
    y, py = (row["y0"] + row["y1"]) / 2, (last["y0"] + last["y1"]) / 2
    targets = []
    for c in cells:
        col = _column(rules, min(w["x0"] for w in c), max(w["x1"] for w in c), y)
        if not col:
            return False
        match = next((pc for pc in prev["cells"] if (pcol := _column(rules, min(w["x0"] for w in pc[0]), max(w["x1"] for w in pc[0]), py))
                      and abs(pcol[0] - col[0]) < 1 and abs(pcol[1] - col[1]) < 1), None)
        if match is None or any(last["y1"] - 1 <= hy <= row["y0"] + 1 and hx0 < col[1] and col[0] < hx1 for hy, hx0, hx1 in hrules):
            return False
        targets.append((match, c))
    for match, c in targets:
        match.append(c)
    prev["last"] = row
    return True


def _layout(words: list[dict], page_width: float, tables: bool, arabic: bool,
            rules: list | None = None, hrules: list | None = None) -> tuple[list[dict], str]:
    """Rows -> cells -> words in reading order, plus the page text (cells separated by a tab). rules are the
    vertical borders drawn on the page (text pages only): a border always separates two cells."""
    lines: dict[tuple, list[dict]] = {}
    for w in words:
        lines.setdefault(w["line"], []).append(w)
    segs = []
    for order, (key, ws) in enumerate(lines.items()):
        h = _median([w["y1"] - w["y0"] for w in ws], 10)
        ws = sorted(ws, key=lambda w: w["x0"])
        cells = [[ws[0]]]
        for prev, w in zip(ws, ws[1:]):
            if tables and (w["x0"] - prev["x1"] > CELL_GAP * h or _ruled(rules, prev["x1"] - 0.5, w["x0"] + 0.5, w["y0"], w["y1"])):
                cells.append([w])
            else:
                cells[-1].append(w)
        segs.append({"key": key, "order": order, "cells": cells, "h": h, "x0": ws[0]["x0"], "x1": max(w["x1"] for w in ws),
                     "y0": min(w["y0"] for w in ws), "y1": max(w["y1"] for w in ws)})
    rows: list[dict] = []
    merged = False
    for seg in segs:
        target = None
        if tables:
            narrow = seg["x1"] - seg["x0"] < 0.4 * page_width
            tiny = seg["x1"] - seg["x0"] < 0.15 * page_width  # a label or number beside a line ("Item 12:")
            for row in rows:
                overlap = min(row["y1"], seg["y1"]) - max(row["y0"], seg["y0"])
                # pieces of a table row in different blocks join; two text columns side by side (both wide,
                # no border between) stay apart so each column reads on its own
                between = (min(seg["x1"], row["x1"]), max(seg["x0"], row["x0"]))
                ruled = _ruled(rules, *between, max(seg["y0"], row["y0"]), min(seg["y1"], row["y1"]))
                # on a text page (rules known) a wide gutter with no border between is a gap between columns
                gutter = rules is not None and between[1] - between[0] > 3 * max(seg["h"], 1)
                cells = narrow and row["narrow"] and (ruled or (min(seg["x1"] - seg["x0"], row["width"]) < 0.25 * page_width
                                                                and not gutter))
                if overlap > 0.5 * min(row["y1"] - row["y0"], seg["y1"] - seg["y0"]) and \
                        (row["block"] == seg["key"][0] or cells or tiny or row["tiny"]) and \
                        not any(c["x0"] < seg["x1"] and seg["x0"] < c["x1"] for c in row["segs"]):
                    target = row
                    break
        if target:
            target["segs"].append(seg)
            target["y0"], target["y1"] = min(target["y0"], seg["y0"]), max(target["y1"], seg["y1"])
            target["x0"], target["x1"] = min(target["x0"], seg["x0"]), max(target["x1"], seg["x1"])
            target["width"] = min(target["width"], seg["x1"] - seg["x0"])
            target["narrow"] = target["narrow"] and seg["x1"] - seg["x0"] < 0.4 * page_width
            target["tiny"] = target["tiny"] and seg["x1"] - seg["x0"] < 0.15 * page_width
            merged = merged or target["block"] != seg["key"][0]
        else:
            rows.append({"segs": [seg], "y0": seg["y0"], "y1": seg["y1"], "x0": seg["x0"], "x1": seg["x1"],
                         "width": seg["x1"] - seg["x0"], "block": seg["key"][0], "order": seg["order"],
                         "narrow": seg["x1"] - seg["x0"] < 0.4 * page_width,
                         "tiny": seg["x1"] - seg["x0"] < 0.15 * page_width})
    if merged:  # a table spread over tesseract blocks: read rows top to bottom
        rows.sort(key=lambda r: (r["y0"] + r["y1"]) / 2)
    built = []
    for row in rows:
        h = _median([s["h"] for s in row["segs"]], 10)
        cells = []
        for c in sorted((c for s in row["segs"] for c in s["cells"]), key=lambda c: c[0]["x0"]):
            # pieces of one line that tesseract put in separate blocks join again unless a cell gap divides them
            last = max(w["x1"] for w in cells[-1]) if cells else 0
            if cells and c[0]["x0"] - last <= CELL_GAP * h and not (tables and _ruled(rules, last - 0.5, c[0]["x0"] + 0.5, c[0]["y0"], c[0]["y1"])):
                cells[-1] = cells[-1] + c
            else:
                cells.append(list(c))
        prev = built[-1] if built else None
        if tables and hrules is not None and prev and _continues(prev, row, cells, h, rules, hrules):
            continue
        built.append({"row": row, "h": h, "cells": [[c] for c in cells]})  # a cell = its lines (wrapped cells)
    out_rows, text_lines, prev = [], [], None
    for b in built:
        row, h, cells = b["row"], b["h"], b["cells"]
        joined = " ".join(w["t"] for c in cells for line in c for w in line)
        rtl = arabic and bool(_ARABIC.search(joined))
        cells.sort(key=lambda c: c[0][0]["x0"], reverse=rtl)
        cell_out, cell_text = [], []
        for c in cells:
            c_rtl = rtl and (bool(_ARABIC.search(" ".join(w["t"] for line in c for w in line))) or len(cells) == 1)
            ordered = [w for line in c for w in _logical_order(line, c_rtl)]
            for w in ordered:
                w["l"] = (pdf_embedded.rtl_token(w["t"]) if c_rtl else w["t"]) if w.get("pdf") else _token_logical(w["t"], c_rtl)
            cell_out.append(ordered)
            cell_text.append(_fix_parens(" ".join(w["l"] for w in ordered)))
        if prev is not None and (row["y0"] - prev["y1"] > 1.2 * h or (not merged and row["block"] != prev["block"])):
            text_lines.append("")
        text_lines.append("\t".join(cell_text))
        out_rows.append({"cells": cell_out, "rtl": rtl})
        prev = b.get("last", row)
    return out_rows, "\n".join(text_lines).strip()


SMALL_TEXT_PX = 20       # a quarter of the words shorter than this (in pixels) -> read again at a higher resolution
TARGET_TEXT_PX = 26


def _page_png(page, dpi: int, contrast: bool):
    img, dpi = _render(page, dpi)
    sx, sy = page.rect.width / img.width, page.rect.height / img.height
    width_px = img.width
    if contrast:
        img = _enhance(img)
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=1)
    img.close()
    return buf.getvalue(), dpi, width_px, sx, sy


def _upscale_dpi(words: list, dpi: int) -> int:
    """The resolution that brings small text to a readable size, or 0 when the page reads well as it is."""
    if len(words) < 4 or dpi >= max(DPI_CHOICES):
        return 0
    heights = sorted(w["y1"] - w["y0"] for w in words)
    small = heights[len(heights) // 4]
    if small >= SMALL_TEXT_PX or small <= 0:
        return 0
    target = round(dpi * TARGET_TEXT_PX / small / 50) * 50
    return min(max(DPI_CHOICES), max(dpi + 50, target))


def ocr_page(page, opts: dict) -> dict:
    """OCR one PyMuPDF page. Never raises for a slow or unreadable page: the status says what happened."""
    t0 = time.monotonic()
    deadline = t0 + opts["timeout"]
    png, dpi, width_px, sx, sy = _page_png(page, opts["dpi"], opts["contrast"])
    result = {"status": "ok", "dpi": dpi, "words": 0, "rows": [], "text": "", "fixed": 0, "conf": None, "message": ""}
    try:
        words = _tsv(png, opts["lang"], dpi, deadline - time.monotonic())
        better = _upscale_dpi(words, dpi)
        # small print (table cells, footnotes) loses symbols such as # and $ at a low resolution: read the page
        # once more, sharper, when the time limit still leaves room for it
        if better and deadline - time.monotonic() > (time.monotonic() - t0) * (better / dpi) ** 2 * 1.5 + 1:
            png = None
            png, dpi2, width2, sx2, sy2 = _page_png(page, better, opts["contrast"])
            if dpi2 > dpi:
                try:
                    words2 = _tsv(png, opts["lang"], dpi2, deadline - time.monotonic())
                    if len(words2) >= len(words) * 0.8:
                        words, dpi, width_px, sx, sy = words2, dpi2, width2, sx2, sy2
                        result["dpi"] = dpi
                except pdf_text.OcrTimeout:
                    log.info("sharper pass skipped (time limit)")
            if dpi != dpi2:  # keep the image that matches the words for the symbol pass
                png = None
                png, dpi, width_px, sx, sy = _page_png(page, dpi, opts["contrast"])
        arabic = "ara" in opts["lang"]
        if opts["symbols"] and arabic and any(_ARABIC.search(w["t"]) for w in words) and \
                any(not _ARABIC.search(w["t"]) and _DIGIT.search(w["t"]) for w in words):
            left = deadline - time.monotonic()
            if left > 3:
                try:
                    result["fixed"] = _symbol_fix(words, _tsv(png, "eng", dpi, left))
                except pdf_text.OcrTimeout:
                    log.info("symbol pass skipped (time limit)")
        rows, text = _layout(words, width_px, opts["tables"], arabic)
        conf = [w["c"] for w in words if w["c"] >= 0]
        result.update(text=text, conf=round(sum(conf) / len(conf)) if conf else 0,
                      rows=[{"rtl": r["rtl"], "cells": [[{"t": w["l"], "v": _glyphs(w["l"]),
                                                          "b": [round(w["x0"] * sx, 2), round(w["y0"] * sy, 2),
                                                                round(w["x1"] * sx, 2), round(w["y1"] * sy, 2)]}
                                                         for w in cell] for cell in r["cells"]]} for r in rows])
        result["words"] = len(words)
        if not words:
            result.update(status="empty", message="لم يُعثر على نص مقروء في هذه الصفحة.")
    except pdf_text.OcrTimeout:
        result.update(status="timeout", message=f"تجاوزت الصفحة المهلة المحددة ({opts['timeout']} ثانية) فتُركت دون نص؛ "
                                                 "جرّب مهلة أطول أو دقة أقل.")
    except Exception as exc:
        log.warning("page OCR failed: %s: %s", type(exc).__name__, exc)
        result.update(status="failed", message="تعذرت قراءة هذه الصفحة؛ بقيت كما هي في الملف الناتج.")
    finally:
        png = None
        gc.collect()
    result["ms"] = round((time.monotonic() - t0) * 1000)
    return result


def _text_page(page, opts: dict, lines: list | None = None, rebuild: bool = False) -> dict | None:
    """A page whose own text is readable: its words come from the glyphs (no OCR), in reading order. When the
    text needed repairs (letters spaced apart, lam-alef reversed, characters only pdfplumber could read) the
    output page gets a corrected invisible text layer in place of the original one."""
    t0 = time.monotonic()
    raw = page.get_text("text")
    raw_letters = pdf_text.letters(raw)
    defects = pdf_embedded.layer_defects(raw)
    turned = page.rotation % 360 != 0  # read along the text; its layer is kept (positions are not redrawn)
    if lines is None:
        lines = pdf_embedded.lines_mupdf(page, displayed=not turned)
    words, info = pdf_embedded.words_from_lines(lines)
    rules, hrules = pdf_embedded.rules(page) if opts["tables"] and not turned else ([], [])
    rows, text = _layout(words, page.cropbox.width if turned else page.rect.width, opts["tables"], True, rules, hrules)
    if not pdf_embedded.quality(text)["ok"]:
        if rebuild:
            return None
        rows, text, info = [], _embedded_text(page), {"spaced": 0, "lamalef": 0}
    elif not rebuild and pdf_text.letters(text) < 0.6 * raw_letters:  # mostly vertical/rotated text: MuPDF's reading
        rows, text, info = [], _embedded_text(page), {"spaced": 0, "lamalef": 0}
    # a text layer that copies as presentation forms, reversed lam-alef or spaced letters is replaced in the
    # output by a correct one (the page itself still looks exactly the same)
    complete = pdf_text.letters(text) >= 0.85 * raw_letters  # nothing (vertical text...) would be lost by redrawing
    repaired = bool(rows) and not turned and (rebuild or (complete and (info["spaced"] > 0 or info["lamalef"] > 0
                                                         or defects["lamalef"] > 0 or defects["forms"] > 0.2)))
    if repaired:
        message = "استُخدم النص الأصلي للصفحة بعد إصلاح حروفه (تباعد أو ترتيب أو ترميز)، وأُعيد بناء طبقة النص في الملف الناتج."
    else:
        message = "استُخدم النص الأصلي للصفحة مباشرة دون تعرف ضوئي، وبقيت الصفحة كما هي."
    fixed = info["spaced"] + info["lamalef"] + defects["lamalef"]
    return {"status": "text", "text": text, "words": len(words), "conf": None, "fixed": fixed,
            "rebuild": repaired, "message": message, "ms": round((time.monotonic() - t0) * 1000),
            "rows": [{"rtl": r["rtl"], "cells": [[{"t": w["l"], "v": _glyphs(w["l"]),
                                                   "b": [round(w["x0"], 2), round(w["y0"], 2), round(w["x1"], 2), round(w["y1"], 2)]}
                                                  for w in cell] for cell in r["cells"]]} for r in rows] if repaired else []}


def page_text(page) -> str:
    """The page's own text in reading order (Arabic repaired, table cells tab-separated), for other tools."""
    result = _text_page(page, options({}))
    return result["text"] if result else ""


def _embedded_text(page) -> str:
    text = page.get_text("text", sort=True) or ""
    if text.strip() and _is_reversed(text):
        text = _reverse_rtl(text)
    return pdf_text.clean(text)


def run_page(payload: dict) -> dict:
    payload = payload if isinstance(payload, dict) else {}
    token = payload.get("token")
    meta = _meta(token)
    try:
        n = int(payload.get("page"))
    except (TypeError, ValueError):
        raise ValueError("رقم الصفحة غير صحيح.")
    info = next((p for p in meta["pages"] if p["n"] == n), None)
    if not info:
        raise ValueError("الصفحة خارج النطاق المحدد.")
    opts = options(payload)
    doc = _open(_source(token))
    try:
        page = doc[n - 1]
        result = None
        if not opts["force"]:
            if info["kind"] == "text":
                result = _text_page(page, opts)
            elif info.get("layer") == "broken":  # another parser may read the characters MuPDF could not
                try:
                    lines = pdf_embedded.lines_plumber(_source(token), n - 1, page.rotation)
                except Exception as exc:
                    log.info("pdfplumber could not read page %d: %s", n, type(exc).__name__)
                    lines = []
                if pdf_embedded.quality(pdf_embedded.text_of(lines))["ok"]:
                    result = _text_page(page, opts, lines, rebuild=True)
        if result is None:
            result = ocr_page(page, opts)
            # the page's own text layer is unreadable (or replaced on request): the output drops it
            result["rebuild"] = bool(opts["force"] and info["kind"] == "text") or info.get("layer") == "broken"
            if info.get("layer") == "broken" and result["status"] == "ok":
                result["message"] = "نص الصفحة الأصلي تالف الترميز فلا يُقرأ، فقُرئت الصفحة ضوئيًا واستُبدلت طبقة نصها في الملف الناتج."
    finally:
        doc.close()
    result.update(n=n, kind=info["kind"])
    tempfiles.write_atomic(_page_file(token, n), json.dumps(result, ensure_ascii=False))
    log.info("pdf_ocr page %d status=%s words=%s fixed=%s ms=%s", n, result["status"], result["words"], result["fixed"], result["ms"])
    return {k: result[k] for k in ("n", "kind", "status", "text", "words", "conf", "fixed", "message", "ms")}


# ---------------------------------------------------------------- step 3: the searchable PDF

def _register_fonts() -> tuple[str, str | None]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    registered = pdfmetrics.getRegisteredFontNames()
    if "OcrAmiri" not in registered:
        pdfmetrics.registerFont(TTFont("OcrAmiri", str(FONT_DIR / "Amiri-Regular.ttf")))
    fallback = None
    for path in FALLBACK_FONTS:
        if Path(path).is_file():
            if "OcrFallback" not in registered:
                pdfmetrics.registerFont(TTFont("OcrFallback", path))
            fallback = "OcrFallback"
            break
    return "OcrAmiri", fallback


def _runs(text: str, main: str, fallback: str | None) -> list[tuple[str, str]]:
    """Split a word into runs that a font can draw, so no character is lost on copy."""
    from reportlab.pdfbase import pdfmetrics
    face = pdfmetrics.getFont(main).face
    out: list[list] = []
    for ch in text:
        font = main if ord(ch) in face.charToGlyph or not fallback else fallback
        if out and out[-1][0] == font:
            out[-1][1] += ch
        else:
            out.append([font, ch])
    return [(f, t) for f, t in out]


def _overlay_page(c, width: float, height: float, rows: list[dict], fonts: tuple[str, str | None]) -> int:
    """One page of invisible text (render mode 3) laid exactly over the words of the scan. ReportLab writes a
    ToUnicode entry for each character actually used, so copy and search give real Arabic letters (never the
    presentation forms the glyphs are drawn with). Words go in reading order, which is the order readers copy;
    every word of a row sits on one baseline so readers keep the row on one line."""
    from reportlab.pdfbase import pdfmetrics
    c.setPageSize((width, height))
    main, fallback = fonts
    face = pdfmetrics.getFont(main).face
    asc, desc = face.ascent / 1000, face.descent / 1000
    count = 0
    text = c.beginText()
    text.setTextRenderMode(3)
    for row in rows:
        words = [w for cell in row["cells"] for w in cell]
        if not words:
            continue
        heights = sorted(w["b"][3] - w["b"][1] for w in words)
        centers = sorted((w["b"][1] + w["b"][3]) / 2 for w in words)
        size = max(1.0, heights[len(heights) // 2] / max(asc - desc, 0.5))
        baseline = height - (centers[len(centers) // 2] + size * (asc + desc) / 2)
        space = pdfmetrics.stringWidth(" ", main, size) or size / 4
        row_center = centers[len(centers) // 2]

        def base(w):  # the row's common baseline, or the word's own when it is on another line (a wrapped cell)
            c = (w["b"][1] + w["b"][3]) / 2
            return baseline if abs(c - row_center) < 0.6 * size else height - (c + size * (asc + desc) / 2)
        for i, w in enumerate(words):
            x0, _, x1, _ = w["b"]
            y = base(w)
            runs = _runs(w["v"], main, fallback)
            natural = sum(pdfmetrics.stringWidth(t, f, size) for f, t in runs)
            if natural <= 0 or x1 <= x0:
                continue
            text.setHorizScale(max(5.0, min(1000.0, 100.0 * (x1 - x0) / natural)))
            text.setTextOrigin(x0, y)
            for f, t in runs:
                text.setFont(f, size)
                text.textOut(t)
            count += 1
            if i + 1 < len(words) and abs(base(words[i + 1]) - y) < 0.5:  # a real space in the gap to the next word
                nx0, _, nx1, _ = words[i + 1]["b"]
                left, right = (nx1, x0) if nx1 <= x0 else (x1, nx0)
                if right - left > 0.5:
                    text.setFont(main, size)
                    text.setHorizScale(max(5.0, min(1000.0, 100.0 * (right - left) / space)))
                    text.setTextOrigin(left, y)
                    text.textOut(" ")
    c.drawText(text)
    c.showPage()
    return count


MAX_SVG_BYTES = 60 * 1024 * 1024


def _textless(page, page_src, dpi: int) -> None:
    """Draw page_src on page with its text turned into outlines: it looks exactly the same and stays vector, but
    has no text of its own (the corrected invisible layer goes on top). A page too complex for that becomes a
    picture instead."""
    import pymupdf
    try:
        svg = page_src.get_svg_image(text_as_path=True)
        if len(svg) > MAX_SVG_BYTES:
            raise ValueError("page too large for outlines")
        with pymupdf.open(stream=svg.encode("utf-8"), filetype="svg") as pic:
            pdf_bytes = pic.convert_to_pdf()
        with pymupdf.open("pdf", pdf_bytes) as vec:
            page.show_pdf_page(page.rect, vec, 0)
        return
    except Exception as exc:
        log.info("page drawn as a picture (%s)", type(exc).__name__)
    pix = page_src.get_pixmap(dpi=max(150, min(dpi, 300)), alpha=False)
    page.insert_image(page.rect, stream=pix.tobytes("jpeg", jpg_quality=85))
    del pix


def build_pdf(payload: dict) -> tuple[bytes, dict]:
    import pymupdf
    payload = payload if isinstance(payload, dict) else {}
    token = payload.get("token")
    meta = _meta(token)
    from reportlab.pdfgen import canvas
    fonts = _register_fonts()
    layer_buf = io.BytesIO()
    layer = canvas.Canvas(layer_buf, pageCompression=1)
    layers = []  # (output page index, words) in the order the overlay pages are drawn
    stats = {"pages": 0, "ocr": 0, "text": 0, "rebuilt": 0, "missing": 0, "problems": 0, "words": 0}
    src = _open(_source(token))
    out = overlay = None
    try:
        out = pymupdf.open()
        for info in meta["pages"]:
            n = info["n"]
            try:
                res = json.loads(_page_file(token, n).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                res = None
            stats["pages"] += 1
            if res is None or (res["status"] == "text" and not res.get("rebuild")):
                out.insert_pdf(src, from_page=n - 1, to_page=n - 1)
                stats["text" if res else "missing"] += 1
                continue
            page_src = src[n - 1]
            rect = page_src.rect
            page = out.new_page(width=rect.width, height=rect.height)
            if res.get("rebuild"):  # the old text layer is wrong or would double every word: draw the page without it
                _textless(page, page_src, res.get("dpi") or 200)
            else:
                page.show_pdf_page(page.rect, src, n - 1)  # the original page, untouched and still vector
            if res["status"] in ("ok", "text") and res.get("rows"):
                count = _overlay_page(layer, rect.width, rect.height, res["rows"], fonts)
                layers.append(out.page_count - 1)
                stats["words"] += count
                stats["ocr" if res["status"] == "ok" else "text"] += 1
                stats["rebuilt"] += res["status"] == "text"
            elif res["status"] == "text":
                stats["text"] += 1
            else:
                stats["problems"] += 1
        if not out.page_count:
            raise ValueError("لا توجد صفحات لإنشاء الملف.")
        if layers:
            layer.save()
            overlay = pymupdf.open(stream=layer_buf.getvalue(), filetype="pdf")
            for k, index in enumerate(layers):
                out[index].show_pdf_page(out[index].rect, overlay, k, overlay=True)
        title = str(payload.get("title") or Path(meta["name"]).stem)[:150]
        prof = payload.get("profile") if isinstance(payload.get("profile"), dict) else {}
        branding.mupdf_metadata(out, title, prof.get("full_name", ""), prof.get("organization", ""),
                                "مُحوِّل PDF إلى نصي قابل للبحث")
        data = out.tobytes(garbage=3, deflate=True, clean=False)
    finally:
        for d in (overlay, out, src):
            if d is not None:
                d.close()
        layer_buf.close()
        _release()
        gc.collect()
    return data, stats


def summary(stats: dict) -> dict:
    """The export summary: how each page went into the searchable file."""
    facts = [("الصفحات", branding.pages_text(stats["pages"]))]
    if stats["ocr"]:
        facts.append(("مقروءة ضوئيًا", str(stats["ocr"])))
    if stats["text"]:
        facts.append(("بنص أصلي", str(stats["text"])))
    if stats["words"]:
        facts.append(("الكلمات", f"{stats['words']:,}".replace(",", "٬")))
    warnings = []
    if stats["missing"]:
        warnings.append(f"{stats['missing']} من الصفحات لم تُعالج بعد، فأُضيفت كما هي دون طبقة نص.")
    if stats["problems"]:
        warnings.append(f"تعذّرت قراءة {stats['problems']} من الصفحات، فأُضيفت كما هي دون طبقة نص.")
    return {"facts": facts, "warnings": warnings}


def full_text(payload: dict) -> dict:
    """The text of every processed page, for the .txt download and copy."""
    payload = payload if isinstance(payload, dict) else {}
    token = payload.get("token")
    meta = _meta(token)
    parts = []
    for info in meta["pages"]:
        try:
            res = json.loads(_page_file(token, info["n"]).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        parts.append({"n": info["n"], "text": res.get("text") or ""})
    return {"name": meta["name"], "pages": parts}
