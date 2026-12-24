"""Builds the compact Arabic fonts used by the Word to PDF tool (run once; the results are committed).

Word on Windows draws Arabic text set in Times New Roman, Arial or Tahoma with the Arabic letters those fonts
carry, inside their short Latin line height (about 1.1 of the font size). The free fonts on the server draw the
same letters well but with lines 1.7 to 2.1 times the font size, so a question in a fixed box or a table row
spills over the next one. These copies keep the free fonts' letters and give them about the line height of the
Windows font they stand in for (a little more, for the tails of Naskh letters). Both are under the SIL Open Font License; the copies carry their own names.

    python deploy/fonts/make_compact.py
"""
from pathlib import Path

from fontTools.ttLib import TTFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
# (source, family, style, ascent, descent): ascent and descent in em, as the Windows font has them
FONTS = [
    (ROOT / "static/fonts/Amiri-Regular.ttf", "Naskh Compact", "Regular", 0.95, 0.35),  # Times New Roman (1.11) and a little room for Naskh tails
    (ROOT / "static/fonts/Amiri-Bold.ttf", "Naskh Compact", "Bold", 0.95, 0.35),
    (Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"), "Sans Arabic Compact", "Regular", 1.0, 0.3),  # Tahoma (1.21)
    (Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf"), "Sans Arabic Compact", "Bold", 1.0, 0.3),
]


def build(src: Path, family: str, style: str, ascent: float, descent: float) -> Path:
    f = TTFont(str(src))
    upm = f["head"].unitsPerEm
    asc, desc = round(ascent * upm), round(descent * upm)
    f["hhea"].ascent, f["hhea"].descent, f["hhea"].lineGap = asc, -desc, 0
    os2 = f["OS/2"]
    os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap = asc, -desc, 0
    os2.usWinAscent, os2.usWinDescent = asc, desc
    full = f"{family} {style}" if style != "Regular" else family
    ps = f"{family.replace(' ', '')}-{style}"
    names = f["name"]
    for rec in list(names.names):
        if rec.nameID in (1, 2, 3, 4, 6, 16, 17):
            names.removeNames(nameID=rec.nameID)
    for nid, value in ((1, family), (2, style), (3, f"{ps};compact"), (4, full), (6, ps)):
        names.setName(value, nid, 3, 1, 0x409)
        names.setName(value, nid, 1, 0, 0)
    out = HERE / f"{ps}.ttf"
    f.save(str(out))
    return out


if __name__ == "__main__":
    for spec in FONTS:
        print(build(*spec))
