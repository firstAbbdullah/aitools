"""Reading the text a PDF already contains, Arabic first.

PDF text layers carry glyphs, not words: Arabic is often stored in visual order (right to left drawn as left to
right), as presentation forms (ﺗﻘﺮﻳﺮ), with ligatures that expand to two letters (لا, لإ), with a space after every
letter, or with a broken character map that turns the page into nonsense (ÇáÚÑÈíÉ, �, PUA codes). Extractors then
return reversed, split or garbled words even though the page looks perfect.

This module rebuilds the words from the glyph positions instead of trusting the stored order:
  * the glyphs of a line are taken left to right as they appear on the page, joined into words at spaces and
    gaps (a line whose letters are all spaced apart is joined by gap size instead);
  * each Arabic word is turned into reading order (its Arabic letters right to left, numbers and Latin inside it
    left to right), with zero-width ligature parts kept with their glyph and diacritics with their letter;
  * presentation forms become ordinary letters (NFKC) and the reversed lam-alef left by some writers
    ("اإلصدار") is put back ("الإصدار").
Words keep their boxes, so pdf_ocr lays them out in rows and cells exactly like OCR words, and can redraw a
correct invisible text layer when the original one is broken.

quality() tells a readable text layer from a broken one, so OCR runs only where it is needed.
"""
import logging
import re
import unicodedata

logging.getLogger("pdfminer").setLevel(logging.ERROR)  # font-descriptor chatter on every broken font

ARABIC = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")
_ARABIC_LETTER = re.compile(r"[ء-يٱ-ۓۺ-ۼ]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")
_DIGIT = re.compile(r"[0-9٠-٩۰-۹]")
_MARKS = re.compile(r"[​-‏؜‪-‮⁦-⁩﻿]")
_LAMALEF = re.compile(r"ا([إأآا])ل")          # "اإلصدار" -> "الإصدار": a lam-alef ligature read backwards
_LEAD_PUNCT = re.compile(r"[.,:;!?،؛)\]]+")
_CID = re.compile(r"\(cid:\d+\)")
_BAD = re.compile(r"[�-\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_LATIN1_LETTER = re.compile(r"[À-ÿ]")
# characters an Arabic/English document can legitimately contain
_KNOWN = re.compile(r"[\s\x20-\x7E -ſ؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿"
                    r" -⁯₠-⃏℀-↏←-⏿①-➿Ͱ-Ͽ⸀-⹿"
                    r"　-〿＀-￯\U0001F300-\U0001FAFF]")

MIN_LETTERS = 25
ZERO_WIDTH = 0.05   # points: the extra letters of a ligature glyph (لإ) are written with no width at all


def _arabic_mark(ch: str) -> bool:
    return unicodedata.combining(ch) > 0 or "ً" <= ch <= "ٟ" or ch == "ٰ"


# ---------------------------------------------------------------- is this text layer readable?

def quality(text: str) -> dict:
    """Measures of a page's text: letters, share of broken characters, and whether the Arabic in it looks like
    Arabic (alef and lam are about a fifth of all Arabic letters in any real text). ok=False means: do not trust
    this text layer, read the page with OCR instead."""
    text = text or ""
    cids = len(_CID.findall(text))
    body = _CID.sub("", text)
    chars = [c for c in body if not c.isspace()]
    n = len(chars) + cids
    letters = sum(1 for c in chars if c.isalpha())
    digits = sum(1 for c in chars if c.isdigit())
    bad = len(_BAD.findall(body)) + cids + sum(1 for c in chars if not _KNOWN.match(c))
    arabic = [unicodedata.normalize("NFKC", c) for c in chars if ARABIC.match(c)]
    arabic_letters = [c for c in "".join(arabic) if _ARABIC_LETTER.match(c)]
    latin1 = len(_LATIN1_LETTER.findall(body))
    info = {"letters": letters, "arabic": len(arabic_letters), "bad_ratio": round(bad / n, 3) if n else 0.0,
            "ok": True, "reason": ""}
    if n and bad / n > 0.08:
        info.update(ok=False, reason="broken")
    elif (letters + digits) / max(n, 1) < 0.45:
        info.update(ok=False, reason="symbols")
    elif latin1 / max(letters, 1) > 0.25:
        info.update(ok=False, reason="mojibake")
    elif len(arabic_letters) >= 150 and sum(c in "اأإآل" for c in arabic_letters) / len(arabic_letters) < 0.08:
        info.update(ok=False, reason="wrong-letters")
    elif letters < MIN_LETTERS:
        info.update(ok=False, reason="few")
    return info


def layer_defects(text: str) -> dict:
    """Faults in a page's own text layer that readers copy as they are, so search for ordinary Arabic fails:
    presentation forms (ﺗﻘﺮﻳﺮ instead of تقرير) and lam-alef ligatures stored backwards (اإلصدار)."""
    arabic = [c for c in text or "" if ARABIC.match(c)]
    forms = sum(1 for c in arabic if "\uFB50" <= c <= "\uFEFF")
    return {"forms": round(forms / len(arabic), 3) if arabic else 0.0,
            "lamalef": len(_LAMALEF.findall(unicodedata.normalize("NFKC", text or "")))}


# ---------------------------------------------------------------- glyphs -> words

def _kind(ch: str) -> str:
    if ARABIC.match(ch):
        return "R"
    if _LATIN_LETTER.match(ch) or _DIGIT.match(ch) or ch.isalpha():
        return "L"
    return "N"


def _units(chars: list[dict], h: float) -> list[list[dict]]:
    """Glyph units left to right. Diacritics and zero-width letters (the second letter of a ligature such as
    لإ) join a glyph: a diacritic the glyph whose left edge it marks (browsers) or that it overlaps; a zero-width
    letter the glyph whose right edge it touches (LibreOffice). Inside a unit: the glyph's own letter, then the
    extra letters, then the diacritics."""
    def extra(c):
        return _arabic_mark(c["c"]) or c["x1"] - c["x0"] <= ZERO_WIDTH
    units = [[c] for c in sorted((c for c in chars if not extra(c)), key=lambda c: ((c["x0"] + c["x1"]) / 2, c["i"]))]
    for ch in (c for c in chars if extra(c)):
        x = ch["x0"]
        if _arabic_mark(ch["c"]):
            tests = (lambda b: abs(b["x0"] - x) <= 0.3, lambda b: b["x0"] - 0.3 <= x <= b["x1"] + 0.3)
        else:
            tests = (lambda b: abs(b["x1"] - x) <= 0.3, lambda b: b["x0"] - 0.3 <= x <= b["x1"] + 0.3)
        best = next((u for test in tests for u in units if test(u[0])), None)
        if best is None:  # nothing to sit on: a unit of its own at its place
            units.append([ch])
            units.sort(key=lambda u: ((u[0]["x0"] + u[0]["x1"]) / 2, u[0]["i"]))
        else:
            best.append(ch)
    for u in units:
        u.sort(key=lambda c: (_arabic_mark(c["c"]), c["x1"] - c["x0"] <= ZERO_WIDTH, c["i"]))
    return units


def _widen(chars: list[dict], h: float) -> None:
    """Some writers (browsers, for clusters with diacritics) give every letter of a cluster zero width at the
    glyph's left edge. Give such a letter the room up to the next glyph on its right, so gaps and order work
    again. A zero-width letter touching the right edge of a real glyph is the second letter of a ligature
    (لإ written by LibreOffice) and stays with that glyph."""
    solid = [c for c in chars if not c["c"].isspace() and not _arabic_mark(c["c"])]
    real = [c for c in solid if c["x1"] - c["x0"] > ZERO_WIDTH]
    for c in solid:
        if c["x1"] - c["x0"] > ZERO_WIDTH:
            continue
        if any(abs(r["x1"] - c["x0"]) <= 0.3 for r in real):
            continue
        right = min((o["x0"] for o in solid if o["x0"] >= c["x0"] + ZERO_WIDTH), default=c["x0"] + 0.5 * h)
        c["x1"] = min(right, c["x0"] + 1.2 * h)


def _logical(units: list[list[dict]], rtl: bool = False) -> str:
    """Reading order of one word from its glyphs left to right. A word with Arabic letters (or any word in a
    right-to-left line, rtl=True) reads right to left, except runs of digits/Latin (with the separators between
    them) that keep left to right."""
    texts = ["".join(c["c"] for c in u) for u in units]
    if not rtl and not any(ARABIC.search(t) for t in texts):
        return "".join(texts)
    kinds = []
    for t in texts:
        k = {_kind(c) for c in t}
        kinds.append("R" if "R" in k else "L" if "L" in k else "N")
    # a separator between two left-to-right pieces belongs to them (2026/12/13, 1,250.50, 23H2)
    for i, k in enumerate(kinds):
        if k == "N" and 0 < i < len(kinds) - 1 and kinds[i - 1] == "L" and kinds[i + 1] == "L":
            kinds[i] = "L"
    runs: list[tuple[str, list[str]]] = []
    for t, k in zip(texts, kinds):
        k = "L" if k == "L" else "R"
        if runs and runs[-1][0] == k:
            runs[-1][1].append(t)
        else:
            runs.append((k, [t]))
    out = []
    for k, parts in reversed(runs):
        out.append("".join(parts) if k == "L" else "".join(reversed(parts)))
    return "".join(out)


def rtl_token(word: str) -> str:
    """A word without Arabic letters, as drawn, inside a right-to-left line: numbers keep their order and the
    symbols around them swap sides (".)204" -> "204).", "%85" -> "85%"). Words with Latin letters stay as drawn."""
    if ARABIC.search(word) or len(word) < 2:
        return word
    if _LATIN_LETTER.search(word):  # "QA" at the end of an Arabic sentence is drawn ".QA"
        m = _LEAD_PUNCT.match(word)
        return word[m.end():] + m.group()[::-1] if m and m.end() < len(word) else word
    return _logical([[{"c": ch}] for ch in word], rtl=True)


def repair(word: str) -> tuple[str, int]:
    """Ordinary letters for presentation forms, no invisible marks, lam-alef the right way round."""
    w = _MARKS.sub("", unicodedata.normalize("NFKC", word))
    fixed = 0
    if ARABIC.search(w):
        w2 = _LAMALEF.sub(r"ال\1", w)
        fixed = w2 != w
        w = w2
    return w, int(fixed)


def _split(chars: list[dict], h: float, spaced: bool) -> list[list[dict]]:
    """Words of a line (chars left to right). Normally a space or a clear gap ends a word; in a spaced-out line
    the spaces are ignored and only the wider gaps between letters count."""
    glyphs = [c for c in chars if not c["c"].isspace() and not _arabic_mark(c["c"]) and c["x1"] - c["x0"] > ZERO_WIDTH]
    extras = [c for c in chars if not c["c"].isspace() and c not in glyphs]
    if not glyphs:
        return [extras] if extras else []
    if spaced:
        gaps = sorted(max(0.0, b["x0"] - a["x1"]) for a, b in zip(glyphs, glyphs[1:]) if b["x1"] - b["x0"] > ZERO_WIDTH)
        small = gaps[len(gaps) // 3] if gaps else 0.0
        limit = max(0.3 * h, 1.7 * small + 0.08 * h)
    else:
        limit = 0.15 * h  # gaps inside a word are ~0; a space drawn as a gap (LibreOffice, Word) is ~0.27 h
    words: list[list[dict]] = [[]]
    prev = None
    spaces = sorted(((c["x0"] + c["x1"]) / 2) for c in chars if c["c"].isspace())
    si = 0
    for g in glyphs:
        if prev is not None:
            gap = g["x0"] - prev["x1"]
            mid_space = False
            while si < len(spaces) and spaces[si] < (g["x0"] + g["x1"]) / 2:
                if spaces[si] > (prev["x0"] + prev["x1"]) / 2:
                    mid_space = True
                si += 1
            script_change = {_kind(prev["c"]), _kind(g["c"])} == {"R", "L"}
            if gap > limit or (mid_space and not spaced) or script_change:
                words.append([])
        words[-1].append(g)
        prev = g
    words = [w for w in words if w]
    for e in extras:  # diacritics and ligature parts go to the word they sit in (or the nearest one)
        x = e["x0"]
        best = min(words, key=lambda w: 0 if min(c["x0"] for c in w) - 0.3 <= x <= max(c["x1"] for c in w) + 0.3
                   else min(abs(x - min(c["x0"] for c in w)), abs(x - max(c["x1"] for c in w))))
        best.append(e)
    return words


def _spaced_line(chars: list[dict]) -> bool:
    """A line drawn with a space after every Arabic letter: most of its 'words' are one Arabic glyph."""
    tokens, cur = [], ""
    for c in chars:
        if c["c"].isspace():
            if cur:
                tokens.append(cur)
            cur = ""
        else:
            cur += c["c"]
    if cur:
        tokens.append(cur)
    arabic = [t for t in tokens if ARABIC.search(t)]
    single = [t for t in arabic if len(unicodedata.normalize("NFKC", t)) == 1]
    return len(arabic) >= 4 and len(single) / len(arabic) > 0.6


def words_from_lines(lines: list[dict]) -> tuple[list[dict], dict]:
    """lines: [{"key": (block, line), "chars": [{"c", "x0", "y0", "x1", "y1"}], "h": font size}] in page
    coordinates (points, y down). Returns OCR-style words ({"t", "x0".., "c": 100, "line"}) where Arabic words are
    in reading order and other words as drawn, plus repair counts."""
    words: list[dict] = []
    info = {"spaced": 0, "lamalef": 0, "lines": 0}
    for ln in lines:
        chars = [dict(c, i=i) for i, c in enumerate(ln["chars"]) if c["c"]]
        if not chars:
            continue
        info["lines"] += 1
        h = ln["h"] or max(1.0, max(c["y1"] - c["y0"] for c in chars))
        _widen(chars, h)
        chars.sort(key=lambda c: ((c["x0"] + c["x1"]) / 2, c["i"]))
        spaced = _spaced_line(chars)
        info["spaced"] += spaced
        for group in _split(chars, h, spaced):
            text = _logical(_units(group, h))
            text, fixed = repair(text)
            text = text.strip()
            if not text:
                continue
            info["lamalef"] += fixed
            words.append({"t": text, "x0": min(c["x0"] for c in group), "y0": min(c["y0"] for c in group),
                          "x1": max(c["x1"] for c in group), "y1": max(c["y1"] for c in group), "c": 100,
                          "line": (ln["key"][0], 0, ln["key"][1]), "pdf": True, "st": word_style(group)})
    return words, info


# ---------------------------------------------------------------- sources

_SUBSET = re.compile(r"^[A-Z]{6}\+")
_WEIGHT = re.compile(r"[-,_ ]?(Bold|Black|Heavy|Semibold|SemiBold|Demi|ExtraBold|Medium|Light|Regular|Book|"
                     r"Italic|Oblique|BoldItalic|BoldOblique|Condensed|MT|PS|PSMT)+$", re.I)


# family names as Word knows them (keys: lower case, no spaces); LibreOffice's look-alike fonts go back to the
# Microsoft fonts they stand in for, which Word has
_FAMILIES = {k.replace(" ", "").lower(): v for k, v in {
    "Times New Roman": "Times New Roman", "Times": "Times New Roman", "Times Roman": "Times New Roman",
    "Liberation Serif": "Times New Roman", "Tinos": "Times New Roman",
    "Arial": "Arial", "Liberation Sans": "Arial", "Arimo": "Arial", "Helvetica": "Arial",
    "Courier New": "Courier New", "Liberation Mono": "Courier New", "Cousine": "Courier New",
    "Calibri": "Calibri", "Carlito": "Calibri", "Cambria": "Cambria", "Caladea": "Cambria",
    "Traditional Arabic": "Traditional Arabic", "Simplified Arabic": "Simplified Arabic",
    "Sakkal Majalla": "Sakkal Majalla", "Arabic Typesetting": "Arabic Typesetting", "Tahoma": "Tahoma",
    "Segoe UI": "Segoe UI", "Verdana": "Verdana", "Georgia": "Georgia", "Aldhabi": "Aldhabi",
    "Andalus": "Andalus", "Amiri": "Amiri", "Cairo": "Cairo", "Tajawal": "Tajawal", "Almarai": "Almarai",
    "Noto Naskh Arabic": "Noto Naskh Arabic", "Noto Sans Arabic": "Noto Sans Arabic", "Noto Sans": "Noto Sans",
    "DejaVu Sans": "DejaVu Sans", "DejaVu Serif": "DejaVu Serif", "IBM Plex Sans Arabic": "IBM Plex Sans Arabic",
    "Dubai": "Dubai", "Lotus Linotype": "Lotus Linotype", "Symbol": "Symbol", "Wingdings": "Wingdings",
}.items()}


def font_family(name: str) -> str:
    """The family a PDF font belongs to, as Word names it: "ABCDEF+TimesNewRomanPS-BoldMT" -> "Times New Roman"."""
    name = _SUBSET.sub("", name or "")
    for _ in range(3):
        name = _WEIGHT.sub("", name)
    name = re.sub(r"\s+", " ", name.replace("-", " ").replace(",", " ")).strip()
    return _FAMILIES.get(name.replace(" ", "").lower(), name)[:60]


def span_style(span: dict) -> tuple:
    """(family, bold, italic, colour as RRGGBB, size in points) of a MuPDF text span."""
    font = span.get("font", "") or ""
    flags = span.get("flags", 0) or 0
    bold = bool(flags & 16) or bool(re.search(r"Bold|Black|Heavy|Semibold|Demi", font, re.I))
    italic = bool(flags & 2) or bool(re.search(r"Italic|Oblique", font, re.I))
    return (font_family(font), bold, italic, f"{(span.get('color', 0) or 0) & 0xFFFFFF:06X}",
            round(float(span.get("size", 0) or 0) * 2) / 2)


def word_style(chars: list[dict]) -> tuple | None:
    """The style most of a word's letters carry (None when the letters bring none)."""
    seen: dict[tuple, int] = {}
    for c in chars:
        if c.get("st") and not c["c"].isspace():
            seen[c["st"]] = seen.get(c["st"], 0) + 1
    return max(seen, key=seen.get) if seen else None


def lines_mupdf(page, displayed: bool = True) -> list[dict]:
    """Glyphs of every horizontal line, in the page's displayed (rotated) coordinates, or in its own unrotated
    coordinates (displayed=False: a text page turned with /Rotate is still read along its lines)."""
    import pymupdf
    m = page.rotation_matrix if displayed else pymupdf.Matrix(1, 0, 0, 1, 0, 0)
    # no synthetic spaces: MuPDF invents them inside clusters with diacritics; words are split by gaps here
    d = page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_INHIBIT_SPACES
                      | pymupdf.TEXT_MEDIABOX_CLIP)
    lines = []
    for b, block in enumerate(d.get("blocks", [])):
        for li, line in enumerate(block.get("lines", [])):
            dx, dy = line.get("dir", (1, 0))
            vx = dx * m.a + dy * m.c
            vy = dx * m.b + dy * m.d
            if vx < 0.95 or abs(vy) > 0.2:  # vertical or upside-down text: leave it to OCR
                continue
            chars, sizes = [], []
            for span in line.get("spans", []):
                sizes.append(span.get("size", 0))
                st = span_style(span)
                for ch in span.get("chars", []):
                    r = pymupdf.Rect(ch["bbox"]) * m
                    chars.append({"c": ch["c"], "x0": r.x0, "y0": r.y0, "x1": r.x1, "y1": r.y1, "st": st})
            if chars:
                lines.append({"key": (b, li), "chars": chars, "h": max(sizes) if sizes else 0})
    return _join_pieces(lines)


def _join_pieces(lines: list[dict]) -> list[dict]:
    """Writers such as LibreOffice put one visual line in several pieces (one per direction run), so "85" and
    "%" or a word and its final period land in different lines. Pieces on the same baseline that touch or
    nearly touch become one line again; a wider gap (a table gutter, a second column) keeps them apart."""
    def box(ln):
        xs = [c["x0"] for c in ln["chars"]] + [c["x1"] for c in ln["chars"]]
        ys = sorted((c["y0"] + c["y1"]) / 2 for c in ln["chars"])
        return min(xs), max(xs), ys[len(ys) // 2]
    out: list[dict] = []
    for ln in sorted(lines, key=lambda l: (box(l)[2], box(l)[0])):
        x0, x1, cy = box(ln)
        h = ln["h"] or 10
        cur = dict(ln, chars=list(ln["chars"]), _box=(x0, x1, cy))
        # a piece can bridge several earlier ones (a long run between brackets drawn as separate pieces): every
        # piece it reaches becomes part of the same line
        for prev in reversed(out[-8:]):
            px0, px1, pcy = prev["_box"]
            ph = prev["h"] or 10
            x0, x1, _ = cur["_box"]
            gap = max(x0 - px1, px0 - x1)
            if abs(cy - pcy) < 0.3 * max(h, ph) and gap < 1.0 * max(h, ph):
                out.remove(prev)
                first = min(prev, cur, key=lambda l: l["key"])
                cur = dict(first, chars=prev["chars"] + cur["chars"], h=max(ph, cur["h"] or 10),
                           _box=(min(px0, x0), max(px1, x1), pcy))
        out.append(cur)
    for ln in out:
        ln.pop("_box", None)
    return sorted(out, key=lambda l: l["key"])


def lines_plumber(pdf_bytes: bytes, index: int, rotation: int = 0) -> list[dict]:
    """The same glyphs as read by pdfminer (another font/encoding parser), grouped into lines by position.
    Used when MuPDF's reading of a page is broken; pages turned with /Rotate are left to OCR."""
    if rotation % 360:
        return []
    import io
    import pdfplumber
    with pdfplumber.open(io.BytesIO(pdf_bytes), pages=[index + 1]) as pdf:
        chars = [c for c in pdf.pages[0].chars if c.get("upright", True)]
    chars.sort(key=lambda c: ((c["top"] + c["bottom"]) / 2, c["x0"]))
    lines: list[dict] = []
    for c in chars:
        cy, size = (c["top"] + c["bottom"]) / 2, c.get("size") or (c["bottom"] - c["top"])
        item = {"c": c["text"], "x0": c["x0"], "y0": c["top"], "x1": c["x1"], "y1": c["bottom"]}
        if lines and abs(lines[-1]["cy"] - cy) < 0.45 * max(size, lines[-1]["h"]):
            lines[-1]["chars"].append(item)
            lines[-1]["h"] = max(lines[-1]["h"], size)
        else:
            lines.append({"key": (0, len(lines)), "chars": [item], "h": size, "cy": cy})
    return lines


def rules(page) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]]]:
    """Lines drawn on the page (table borders) in displayed coordinates: vertical ones as (x, y0, y1) - two words
    with a border between them are never in the same cell - and horizontal ones as (y, x0, x1), which end a
    table row (without one, a line under a cell is that cell's text wrapping)."""
    import pymupdf
    m = page.rotation_matrix
    vert, horiz = [], []
    try:
        drawings = page.get_drawings()
    except Exception:
        return vert, horiz
    for d in drawings[:6000]:
        for item in d.get("items", []):
            if item[0] == "l":
                a, b = pymupdf.Point(item[1]) * m, pymupdf.Point(item[2]) * m
                if abs(a.x - b.x) < 1.0 and abs(a.y - b.y) > 4:
                    vert.append(((a.x + b.x) / 2, min(a.y, b.y), max(a.y, b.y)))
                elif abs(a.y - b.y) < 1.0 and abs(a.x - b.x) > 4:
                    horiz.append(((a.y + b.y) / 2, min(a.x, b.x), max(a.x, b.x)))
            elif item[0] == "re":
                r = pymupdf.Rect(item[1]) * m
                if r.height > 4 and r.width <= 2:      # a border drawn as a thin filled box (browsers do this)
                    vert.append(((r.x0 + r.x1) / 2, r.y0, r.y1))
                elif r.width > 4 and r.height <= 2:
                    horiz.append(((r.y0 + r.y1) / 2, r.x0, r.x1))
                elif r.height > 4 and r.width > 2:
                    vert += [(r.x0, r.y0, r.y1), (r.x1, r.y0, r.y1)]
                    horiz += [(r.y0, r.x0, r.x1), (r.y1, r.x0, r.x1)]
    return vert, horiz


def text_of(lines: list[dict]) -> str:
    return "\n".join("".join(c["c"] for c in ln["chars"]) for ln in lines)
