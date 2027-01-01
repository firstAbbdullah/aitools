"""One look for every exported file: palette, letterhead (logo, title, organisation, author, date), footer with
"page n of N", and the file properties (title, author, producer) that file managers and PDF readers show.

Arabic text is shaped and reordered for ReportLab with `ar()`; mixed Arabic / English / numbers keep their
natural order because the paragraph direction is right-to-left. Excel needs no reshaping: sheets are set
right-to-left and every text cell uses readingOrder=2 (RTL)."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

PLATFORM = "منجزي"
FONT_DIR = Path(__file__).parent / "static" / "fonts"

# the platform's calm palette (same values as the site's light theme)
ACCENT, ACCENT_DARK, SOFT, STRIPE, GRID, INK, MUTED = "164E3B", "0E3829", "EAF3EE", "F3F7F4", "D9E2DC", "1F1D1A", "6E675D"
WARN, WARN_BG = "A13D2D", "F8E3DE"


# ---------------------------------------------------------------- colours taken from the user's logo

@dataclass(frozen=True)
class Palette:
    """The identity colours of a new PDF. primary: title bar, headings, table headers (white text sits on it);
    secondary: the accent (sub-headings, side rules); dark: banded rows; soft / stripe: light fills under dark text."""
    primary: str = ACCENT
    secondary: str = "A8721F"
    dark: str = ACCENT_DARK
    soft: str = SOFT
    stripe: str = STRIPE
    from_logo: bool = False


DEFAULT_PALETTE = Palette()
_palette_cache: dict[str, tuple[str, str, bool] | None] = {}


def _rgb(hex_: str) -> tuple[int, int, int]:
    return int(hex_[0:2], 16), int(hex_[2:4], 16), int(hex_[4:6], 16)


def _hex(rgb) -> str:
    return "".join(f"{max(0, min(255, round(v))):02X}" for v in rgb)


def _luminance(hex_: str) -> float:
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(hex_)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio of two colours (1 to 21)."""
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _mix(hex_: str, other: str, amount: float) -> str:
    """`amount` of `other` mixed into `hex_` (0 = unchanged, 1 = other)."""
    return _hex(a + (b - a) * amount for a, b in zip(_rgb(hex_), _rgb(other)))


def _readable(hex_: str, ratio: float, *backgrounds: str) -> str:
    """The same hue, darkened step by step until it reads on every background at `ratio` or better."""
    import colorsys
    h, l, s = colorsys.rgb_to_hls(*(v / 255 for v in _rgb(hex_)))
    out = hex_
    while l > 0.05 and any(contrast(out, bg) < ratio for bg in backgrounds or ("FFFFFF",)):
        l -= 0.02
        if 0.11 < h < 0.19:  # a darkened yellow turns olive: lean it towards amber instead
            h -= 0.005
        out = _hex(v * 255 for v in colorsys.hls_to_rgb(h, l, s))
    return out


def _darkening(hex_: str) -> float:
    """How much lightness a colour loses before white text reads on it."""
    import colorsys
    before = colorsys.rgb_to_hls(*(v / 255 for v in _rgb(hex_)))[1]
    return before - colorsys.rgb_to_hls(*(v / 255 for v in _rgb(_readable(hex_, 4.5, "FFFFFF"))))[1]


def logo_colors(logo: bytes | None) -> tuple[str, str, bool] | None:
    """The two colours that stand for a logo, (primary, secondary, secondary_derived) with hex values, or None when it has no clear colour
    (no logo, unreadable, or only black / white / grey). Near-white, near-black and washed-out grey pixels and
    transparent areas are left out; the rest are grouped by hue and weighed by how much of the logo they cover
    and how vivid they are. The secondary is the strongest colour of a clearly different hue or shade; a one-colour logo
    gets a complementary accent derived from its primary. Pure Python and Pillow; cached by the logo's hash."""
    if not logo:
        return None
    import hashlib
    key = hashlib.sha256(logo).hexdigest()
    if key in _palette_cache:
        return _palette_cache[key]
    try:
        found = _extract(logo)
    except Exception:  # an unreadable logo simply means the platform colours
        found = None
    if len(_palette_cache) > 64:
        _palette_cache.clear()
    _palette_cache[key] = found
    return found


def _extract(logo: bytes) -> tuple[str, str, bool] | None:
    import colorsys

    from PIL import Image
    with Image.open(io.BytesIO(logo)) as src:
        src.draft("RGB", (160, 160))  # JPEG: decode small straight away
        img = src.convert("RGBA")
    try:
        img.thumbnail((96, 96))
        # quantized to a few dominant colours (anti-aliased edges and gradients fold into them); alpha kept
        with img.convert("RGB") as rgb, rgb.quantize(colors=32, method=Image.Quantize.MEDIANCUT) as pal, \
                pal.convert("RGBA") as flat, img.getchannel("A") as alpha:
            flat.putalpha(alpha)
            pixels = list(flat.get_flattened_data() if hasattr(flat, "get_flattened_data") else flat.getdata())
    finally:
        img.close()
    bins: dict[tuple[int, int], list[float]] = {}  # (hue bucket of 10°, lightness band) -> [weight, count, r, g, b]
    opaque = 0
    for r, g, b, a in pixels:
        if a < 128:
            continue
        opaque += 1
        hi, lo = max(r, g, b), min(r, g, b)
        chroma = (hi - lo) / 255
        light = (hi + lo) / 510
        if light > 0.93 or light < 0.08 or chroma < 0.16:  # near white, near black, or washed-out grey
            continue
        h, _, _ = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        slot = bins.setdefault((int(h * 36) % 36, 0 if light < 0.4 else 1 if light < 0.65 else 2), [0.0, 0, 0.0, 0.0, 0.0])
        w = 0.4 + chroma  # vivid pixels count for more than dull ones
        slot[0] += w
        slot[1] += 1
        slot[2] += r * w
        slot[3] += g * w
        slot[4] += b * w
    colourful = sum(s[1] for s in bins.values())
    if not opaque or colourful < max(24, opaque * 0.03):  # a black-and-white logo with a few tinted edge pixels
        return None

    def group(key: tuple[int, int]) -> tuple[float, str]:
        """A bucket with its two hue neighbours of the same lightness band, so a gradient counts as one colour."""
        hb, band = key
        parts = [bins[(k % 36, band)] for k in (hb - 1, hb, hb + 1) if (k % 36, band) in bins]
        w = sum(p[0] for p in parts)
        return w, _hex((sum(p[i] for p in parts) / w) for i in (2, 3, 4))

    def hls(hex_: str):
        return colorsys.rgb_to_hls(*(v / 255 for v in _rgb(hex_)))

    def distinct(a: str, b: str) -> bool:
        """Another hue, or the same hue clearly lighter or darker (navy and sky blue)."""
        (ha, la, _), (hb, lb, _) = hls(a), hls(b)
        d = abs(ha - hb) * 360 % 360
        return min(d, 360 - d) >= 40 or abs(la - lb) >= 0.25

    ranked = sorted((group(k) for k in bins), key=lambda x: -x[0])
    w1, primary = ranked[0]
    secondary = next((c for w, c in ranked[1:] if w >= w1 * 0.06 and distinct(c, primary)), None)
    if secondary:
        return primary, secondary, False
    h, l, s = hls(primary)  # one-colour logo: a calm complementary accent
    return primary, _hex(v * 255 for v in colorsys.hls_to_rgb((h + 0.5) % 1, min(max(l, 0.38), 0.5), min(s, 0.6))), True


HEX = re.compile(r"#?([0-9A-Fa-f]{6})")


class BrandLogo(bytes):
    """A profile logo together with the colours its owner picked from it by hand (`colors`); every export that
    gets the logo then uses those colours instead of reading them from the picture."""
    colors: tuple[str, str | None] | None = None


def with_colors(logo: bytes | None, colors: tuple[str, str | None] | None) -> bytes | None:
    if not logo or not colors:
        return logo
    out = BrandLogo(logo)
    out.colors = colors
    return out


def parse_colors(raw) -> tuple[str, str | None] | None:
    """Picked colours from {"primary": "#RRGGBB", "secondary": "#RRGGBB"}; None when no valid primary."""
    if not isinstance(raw, dict):
        return None
    found = [m.group(1).upper() if (m := HEX.fullmatch(str(raw.get(k) or "").strip())) else None
             for k in ("primary", "secondary")]
    return (found[0], found[1]) if found[0] else None


def chosen_palette(primary: str, secondary: str | None) -> Palette:
    """A palette from picked colours, kept readable the same way as a logo's: white text on the primary and the
    accent on white at 4.5:1 or better (a pale pick is darkened just enough)."""
    first = _readable(primary, 4.5, "FFFFFF")
    soft, stripe = _mix(first, "FFFFFF", 0.88), _mix(first, "FFFFFF", 0.95)
    second = _readable(secondary or _mix(first, "000000", 0.35), 4.5, "FFFFFF", soft, stripe)
    dark = _readable(_mix(first, "000000", 0.3), 8, "FFFFFF")
    return Palette(first, second, dark, soft, stripe, True)


def logo_palette(logo: bytes | None, default: Palette = DEFAULT_PALETTE) -> Palette:
    """The palette of a new PDF: the logo's colours made print-safe, or `default` (the tool's usual colours)
    when there is no logo or it has no clear colour. Text stays readable: the primary carries white text at
    4.5:1 or better, the accent reads on white and on the light fills, the fills are pale tints of the primary."""
    picked = getattr(logo, "colors", None)
    if picked:
        return chosen_palette(*picked)
    found = logo_colors(logo)
    if not found:
        return default
    first, second, derived = found
    # a pale main colour (yellow, sky blue) gets dull once darkened for white text: when the logo's other colour
    # needs much less darkening, it carries the headers and the pale one becomes the accent
    if not derived and _darkening(first) > 0.15 and _darkening(second) < _darkening(first) - 0.1:
        first, second = second, first
    primary = _readable(first, 4.5, "FFFFFF")
    soft, stripe = _mix(primary, "FFFFFF", 0.88), _mix(primary, "FFFFFF", 0.95)
    secondary = _readable(second, 4.5, "FFFFFF", soft, stripe)
    dark = _readable(_mix(primary, "000000", 0.3), 8, "FFFFFF")
    return Palette(primary, secondary, dark, soft, stripe, True)


def clip(value, limit: int = 150) -> str:
    return " ".join(str(value or "").split())[:limit]


@dataclass
class Identity:
    """Who a file is from. Empty fields are simply left out of the letterhead."""
    title: str = ""
    organization: str = ""
    author: str = ""
    logo: bytes | None = None
    extra: list[tuple[str, str]] = field(default_factory=list)  # tool facts shown after the identity: (label, value)
    palette: Palette = DEFAULT_PALETTE  # colours of a new PDF (see logo_palette)

    @classmethod
    def from_payload(cls, payload: dict, title: str = "", logo: bytes | None = None,
                     org_key: str = "organization", author_key: str = "author") -> "Identity":
        """Values typed in the tool win; a key the request left out falls back to the signed-in user's profile,
        which main.py adds as payload["profile"] (never taken from the client)."""
        prof = payload.get("profile") if isinstance(payload.get("profile"), dict) else {}
        org = payload.get(org_key) if org_key in payload else prof.get("organization")
        author = payload.get(author_key) if author_key in payload else prof.get("full_name")
        return cls(clip(title, 150), clip(org, 150), clip(author, 120), logo)

    def pairs(self, with_date: bool = True) -> list[tuple[str, str]]:
        out = [("الجهة", self.organization), ("إعداد", self.author)]
        if with_date:
            out.append(("تاريخ الإصدار", date.today().strftime("%Y-%m-%d")))
        return [(k, v) for k, v in out + list(self.extra) if v not in (None, "")]

    def line(self, sep: str = "  •  ", with_date: bool = True) -> str:
        return sep.join(f"{k}: {v}" for k, v in self.pairs(with_date))


# ---------------------------------------------------------------- shared primitives

def logo_image(logo: bytes, max_h: int, max_w: int):
    """The logo as a bounded PNG buffer: (buffer, width, height). Every PIL image is closed before returning."""
    from PIL import Image
    with Image.open(io.BytesIO(logo)) as src:
        src.load()
        img = src if src.mode in ("RGB", "RGBA") else src.convert("RGBA")
        try:
            ratio = min(max_h / img.height, max_w / img.width, 1.0)
            w, h = max(1, int(img.width * ratio)), max(1, int(img.height * ratio))
            small = img.resize((w, h))
        finally:
            if img is not src:
                img.close()
    buf = io.BytesIO()
    try:
        small.save(buf, "PNG")
    finally:
        small.close()
    buf.seek(0)
    return buf, w, h


_fonts_ready = False


def register_fonts() -> None:
    global _fonts_ready
    if _fonts_ready:
        return
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    pdfmetrics.registerFont(TTFont("Amiri", str(FONT_DIR / "Amiri-Regular.ttf")))
    pdfmetrics.registerFont(TTFont("Amiri-Bold", str(FONT_DIR / "Amiri-Bold.ttf")))
    # Tajawal, the portfolio's design font (deploy/fonts/make_tajawal.py adds the joined letter forms ReportLab draws)
    for name, weight in (("Tajawal", "Regular"), ("Tajawal-Medium", "Medium"), ("Tajawal-Bold", "Bold"),
                         ("Tajawal-XBold", "ExtraBold")):
        path = FONT_DIR / f"TajawalPrint-{weight}.ttf"
        pdfmetrics.registerFont(TTFont(name, str(path if path.is_file() else FONT_DIR / (
            "Amiri-Bold.ttf" if weight in ("Bold", "ExtraBold") else "Amiri-Regular.ttf"))))
    _fonts_ready = True


def ar(text: str) -> str:
    """Arabic shaped and in visual order for ReportLab, paragraph direction right-to-left."""
    import arabic_reshaper
    from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(text or ""), base_dir="R")


def wrap(text: str, font: str, size: float, width: float) -> str:
    """Break logical text into lines that fit `width`, then shape each line (bidi runs per line, not per page)."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    out = []
    for para in (text or "").split("\n"):
        line = ""
        for word in para.split(" "):
            cand = f"{line} {word}".strip()
            if line and stringWidth(ar(cand), font, size) > width:
                out.append(line)
                line = word
            else:
                line = cand
        out.append(line)
    return "\n".join(ar(l) for l in out)


# ---------------------------------------------------------------- PDF (ReportLab)

def pdf_paragraph(text: str, font: str = "Amiri", size: float = 10.5, align: int = 2, color: str = INK,
                  width: float | None = None):
    """align: 0 left, 1 centre, 2 right (the start of an Arabic line)."""
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph
    st = ParagraphStyle(f"b{font}{size}{align}{color}", fontName=font, fontSize=size, leading=size * 1.5,
                        alignment=align, textColor=colors.HexColor("#" + color))
    import terms
    text = terms.apply(str(text))  # an institute's words (المدرب، المتدرب، الدورة) in its files
    # the line is broken here, then shaped into visual order; a line ReportLab finds too wide would be broken
    # again at its visual end, which is the logical start of an Arabic line, and its first word would drop to
    # the next line. The frame or table cell around a paragraph pads it by 6 pt on each side: measure inside that
    lines = wrap(text, font, size, max(20, width - 14)).split("\n") if width else [ar(text)]
    return Paragraph("<br/>".join(escape(x) for x in lines), st)


def pdf_letterhead(ident: Identity, width: float, heading: str | None = None, with_date: bool = True) -> list:
    """Logo on the left, heading and identity line on the right, an accent rule under both."""
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, Spacer, Table, TableStyle
    register_fonts()
    cell = [pdf_paragraph(heading or ident.title or PLATFORM, "Amiri-Bold", 18, 2, ident.palette.primary, width * 0.7)]
    info = ident.line(with_date=with_date)
    if info:
        cell.append(pdf_paragraph(info, "Amiri", 10.5, 2, MUTED, width * 0.7))
    if ident.logo:
        lb, w, h = logo_image(ident.logo, 220, 600)
        sc = min(18 * mm / h, 46 * mm / w)
        top = Table([[Image(lb, width=w * sc, height=h * sc), cell]], colWidths=[width * 0.28, width * 0.72])
    else:
        top = Table([[cell]], colWidths=[width])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (0, 0), (0, 0), "LEFT"),
                             ("LINEBELOW", (0, 0), (-1, 0), 1.6, colors.HexColor("#" + ident.palette.primary)),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 7), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    return [top, Spacer(1, 4 * mm)]


def _numbered_canvas(ident: Identity, margin: float):
    """A canvas that knows the page count when it saves, so every footer reads "صفحة n من N"."""
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas

    class NumberedCanvas(Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved = []

        def showPage(self):
            self._saved.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved)
            for state in self._saved:
                self.__dict__.update(state)
                self._footer(total)
                super().showPage()
            self._saved = []
            super().save()

        def _footer(self, total: int):
            w, _ = self._pagesize
            self.saveState()
            self.setStrokeColor(colors.HexColor("#" + (ident.palette.secondary if ident.palette.from_logo else GRID)))
            self.setLineWidth(0.6)
            self.line(margin, 11 * mm, w - margin, 11 * mm)
            self.setFont("Amiri", 9)
            self.setFillColor(colors.HexColor("#" + MUTED))
            self.drawCentredString(w / 2, 6.5 * mm, ar(f"صفحة {self._pageNumber} من {total}"))
            if ident.title:
                self.drawRightString(w - margin, 6.5 * mm, ar(clip(ident.title, 70)))
            self.drawString(margin, 6.5 * mm, ar(clip(ident.organization, 60) or PLATFORM))
            self.restoreState()

    return NumberedCanvas


def pdf_document(buf, pagesize, ident: Identity, margin: float, top: float | None = None):
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate
    register_fonts()
    return SimpleDocTemplate(buf, pagesize=pagesize, leftMargin=margin, rightMargin=margin,
                             topMargin=top if top is not None else 10 * mm, bottomMargin=16 * mm,
                             title=ident.title or PLATFORM, author=ident.author or ident.organization or PLATFORM,
                             subject=ident.organization or "", creator=PLATFORM, producer=PLATFORM, lang="ar")


def pdf_build(doc, story: list, ident: Identity) -> None:
    doc.build(story, canvasmaker=_numbered_canvas(ident, doc.leftMargin))


def mupdf_metadata(doc, title: str, author: str = "", subject: str = "", creator: str = PLATFORM) -> None:
    """File properties for PDFs written with PyMuPDF (split pages, searchable copies)."""
    doc.set_metadata({"title": clip(title, 200), "author": clip(author, 120), "subject": clip(subject, 150),
                      "creator": creator, "producer": PLATFORM})


# ---------------------------------------------------------------- Excel (openpyxl)

def xl_properties(wb, ident: Identity, subject: str = "") -> None:
    p = wb.properties
    p.title = ident.title or PLATFORM
    p.creator = ident.author or ident.organization or PLATFORM
    p.lastModifiedBy = PLATFORM
    p.subject = subject or ident.organization or ""
    p.description = f"أُنشئ عبر {PLATFORM}"
    p.language = "ar-SA"


def xl_page(ws, ident: Identity, landscape: bool = True) -> None:
    """Right-to-left view, A4 fitted to the page width, and a footer with the title and page numbers."""
    ws.sheet_view.rightToLeft = True
    ps = ws.page_setup
    ps.orientation = "landscape" if landscape else "portrait"
    ps.paperSize = "9"  # A4
    ps.fitToWidth, ps.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.oddFooter.center.text = "صفحة &P من &N"
    if ident.title:
        ws.oddFooter.right.text = clip(ident.title, 60).replace("&", "&&")
    if ident.organization:
        ws.oddFooter.left.text = clip(ident.organization, 60).replace("&", "&&")


def xl_letterhead(ws, ncols: int, ident: Identity, heading: str | None = None, with_date: bool = True) -> int:
    """Logo, heading and identity line at the top of a normal worksheet; returns the first free row."""
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter
    center = Alignment(horizontal="center", vertical="center", wrap_text=True, readingOrder=2)
    last = get_column_letter(max(ncols, 1))
    row = 1
    if ident.logo:
        buf, _, h = logo_image(ident.logo, 70, 260)
        ws.add_image(XLImage(buf), "A1")  # column A is the right-most column of a right-to-left sheet
        ws.row_dimensions[1].height = h * 0.78 + 6
        row = 2
    ws.merge_cells(f"A{row}:{last}{row}")
    import terms
    c = ws.cell(row, 1, terms.apply(heading or ident.title or PLATFORM))
    c.font, c.alignment = Font(name="Arial", size=16, bold=True, color=ACCENT), center
    ws.row_dimensions[row].height = 30
    row += 1
    info = ident.line("   |   ", with_date)
    if info:
        ws.merge_cells(f"A{row}:{last}{row}")
        c = ws.cell(row, 1, terms.apply(info))
        c.font, c.alignment = Font(name="Arial", size=10, color=MUTED), center
        ws.row_dimensions[row].height = max(18, 16 * (len(info) // max(ncols * 14, 40) + 1))
        row += 1
    return row + 1


# ---------------------------------------------------------------- what an export contains

def _count(n: int, one: str, two: str, few: str, many: str) -> str:
    return one if n == 1 else two if n == 2 else f"{n} {few}" if 3 <= n % 100 <= 10 else f"{n} {many}"


def pages_text(n: int) -> str:
    return _count(n, "صفحة واحدة", "صفحتان", "صفحات", "صفحة")


def rows_text(n: int) -> str:
    return _count(n, "صف واحد", "صفّان", "صفوف", "صفًا")


def describe(content: bytes, ext: str, summary: dict | None = None) -> dict:
    """Facts about the finished file for the summary shown after the download. A tool's own facts come first;
    the page count of a PDF and the size of a table are read from the file itself when the tool gave none."""
    facts = [(str(k), str(v)) for k, v in (summary or {}).get("facts", [])]
    warnings = [str(w) for w in (summary or {}).get("warnings", []) if w]
    labels = {k for k, _ in facts}
    try:
        if ext == "pdf" and "الصفحات" not in labels:
            import pymupdf
            with pymupdf.open(stream=content, filetype="pdf") as doc:
                facts.insert(0, ("الصفحات", pages_text(doc.page_count)))
        elif ext == "xlsx" and "الصفوف" not in labels:
            from openpyxl import load_workbook
            wb = load_workbook(io.BytesIO(content), read_only=True)
            try:
                sheets = wb.worksheets
                facts.insert(0, ("أوراق العمل", str(len(sheets))))
            finally:
                wb.close()
        elif ext == "csv" and "الصفوف" not in labels:
            import csv
            text = content.decode("utf-8-sig", errors="replace")
            n = max(0, sum(1 for _ in csv.reader(io.StringIO(text, newline=""))) - 1)
            facts.insert(0, ("الصفوف", rows_text(n)))
        elif ext == "zip" and "الملفات" not in labels:
            import zipfile
            with zipfile.ZipFile(io.BytesIO(content)) as z:
                facts.insert(0, ("الملفات", str(len(z.namelist()))))
    except Exception:  # a summary must never block the download
        pass
    return {"facts": [[k, v] for k, v in facts[:6]], "warnings": [clip(w, 180) for w in warnings[:3]]}
