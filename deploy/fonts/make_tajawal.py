"""Build the copies of Tajawal used by the portfolio PDF (the font of its design), from Google Fonts' Tajawal
(OFL, no reserved name).

ReportLab draws Arabic as presentation forms (arabic_reshaper picks each letter's joined form, U+FB50-U+FEFC),
and Tajawal joins its letters with OpenType features instead: many of those code points have no glyph, so a
PDF would show boxes. This adds them, pointing at the font's own glyphs: an isolated form at the letter itself,
an initial, medial or final form at what the font's init, medi and fina features give for the letter, and
lam-alef at the font's ligature. Nothing is drawn anew.

    python deploy/fonts/make_tajawal.py SOURCE_DIR   (holding Tajawal-Regular/Medium/Bold/ExtraBold.ttf)
"""
import sys
import unicodedata
from pathlib import Path

from fontTools.ttLib import TTFont

OUT = Path(__file__).resolve().parent.parent.parent / "static" / "fonts"
WEIGHTS = ("Regular", "Medium", "Bold", "ExtraBold")
FAMILY = "Tajawal Print"


def _singles(font: TTFont, tag: str) -> dict:
    """glyph -> glyph of the single substitutions under one GSUB feature (Arabic script)."""
    gsub = font["GSUB"].table
    out = {}
    for rec in gsub.FeatureList.FeatureRecord:
        if rec.FeatureTag != tag:
            continue
        for i in rec.Feature.LookupListIndex:
            lookup = gsub.LookupList.Lookup[i]
            for sub in lookup.SubTable:
                sub = getattr(sub, "ExtSubTable", sub)
                if hasattr(sub, "mapping"):
                    for a, b in sub.mapping.items():
                        out.setdefault(a, b)
    return out


def _ligatures(font: TTFont) -> dict:
    """(first, *rest) glyph tuple -> ligature glyph, from every ligature lookup."""
    out = {}
    for lookup in font["GSUB"].table.LookupList.Lookup:
        for sub in lookup.SubTable:
            sub = getattr(sub, "ExtSubTable", sub)
            for first, ligs in getattr(sub, "ligatures", {}).items():
                for lig in ligs:
                    out.setdefault((first, *lig.Component), lig.LigGlyph)
    return out


def build(src: Path, weight: str) -> list[str]:
    font = TTFont(src / f"Tajawal-{weight}.ttf")
    cmap = font.getBestCmap()
    forms = {t: _singles(font, t) for t in ("init", "medi", "fina")}
    ligs = _ligatures(font)
    added, missing = {}, []
    for cp in list(range(0xFB50, 0xFDFF)) + list(range(0xFE70, 0xFEFD)):
        if cp in cmap:
            continue
        dec = unicodedata.decomposition(chr(cp)).split()
        if not dec or not dec[0].startswith("<"):
            continue
        kind, chars = dec[0], [int(x, 16) for x in dec[1:]]
        if any(c not in cmap for c in chars):
            continue
        glyphs = [cmap[c] for c in chars]
        glyph = None
        if len(glyphs) == 1:
            g = glyphs[0]
            glyph = {"<isolated>": g, "<initial>": forms["init"].get(g), "<medial>": forms["medi"].get(g),
                     "<final>": forms["fina"].get(g)}.get(kind)
            if glyph is None and kind in ("<initial>", "<medial>", "<final>"):
                glyph = None  # a letter that does not join on that side: leave it out
        else:  # lam-alef and the like: the ligature of the letters, or of their joined forms
            tries = [tuple(glyphs)]
            if kind == "<isolated>":
                tries.append((forms["init"].get(glyphs[0], glyphs[0]), *[forms["fina"].get(g, g) for g in glyphs[1:]]))
            elif kind == "<final>":
                tries.append((forms["medi"].get(glyphs[0], glyphs[0]), *[forms["fina"].get(g, g) for g in glyphs[1:]]))
            glyph = next((ligs[t] for t in tries if t in ligs), None)
        if glyph:
            added[cp] = glyph
        elif 0xFE70 <= cp <= 0xFEFC:
            missing.append(hex(cp))
    for table in font["cmap"].tables:
        if table.isUnicode():
            table.cmap.update(added)
    name = font["name"]
    for rec in list(name.names):
        if rec.nameID in (1, 3, 4, 6, 16):
            text = rec.toUnicode()
            rec.string = (text.replace("Tajawal", FAMILY) if rec.nameID != 6 else text.replace("Tajawal", "TajawalPrint"))
    OUT.mkdir(parents=True, exist_ok=True)
    font.save(OUT / f"TajawalPrint-{weight}.ttf")
    return missing


if __name__ == "__main__":
    src = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    for w in WEIGHTS:
        print(w, "still without a glyph:", build(src, w) or "none")
