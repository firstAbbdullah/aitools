"""«ملف الإنجاز» as a Word file (.docx, python-docx): the same parts and order as the combined PDF — a title page,
the numbered contents, then each part after its divider page — right to left, and editable.

The identity colours are the document theme's Accent 1 (primary) and Accent 2 (accent): every coloured text,
fill and line points at them, so Word's Design > Colors changes the whole file at once. The teacher's own
documents are pictures of their pages (Word cannot hold a PDF), one page each; the tools' content is real text
and tables. The contents' page numbers are PAGEREF fields, refreshed by Word when the file opens.
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import date

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Emu, Pt

import branding
import portfolio_exporters as px
import tempfiles

FONT = "Arial"           # in every copy of Word, with Arabic letters
PAGE_W, PAGE_H, MARGIN = Cm(21), Cm(29.7), Cm(1.8)
TEXT_W = PAGE_W - 2 * MARGIN
MEDIA = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PAGE_DPI = 110           # pictures of the teacher's documents: sharp on screen and in print, small file

# where each colour comes from: the theme slot it follows (and the tint of a light fill), or a fixed colour
THEMED = {"primary": ("accent1", None), "secondary": ("accent2", None), "soft": ("accent1", "26"), "stripe": ("accent1", "12")}


class _Doc:
    """The document being written, with the palette it was made in."""

    def __init__(self, pal: branding.Palette):
        self.pal = pal
        self.doc = Document()
        self.bookmark = 0

    def hex(self, name: str) -> str:
        return {"primary": self.pal.primary, "secondary": self.pal.secondary, "soft": self.pal.soft,
                "stripe": self.pal.stripe, "ink": branding.INK, "muted": branding.MUTED, "white": "FFFFFF",
                "grid": branding.GRID}[name]


# ---------------------------------------------------------------- low-level XML (children in schema order)

def _el(tag: str, **attrs) -> OxmlElement:
    e = OxmlElement(tag)
    for k, v in attrs.items():
        e.set(qn(f"w:{k}"), str(v))
    return e


def _color(d: _Doc, name: str) -> OxmlElement:
    e = _el("w:color", val=d.hex(name))
    if name in ("primary", "secondary"):
        e.set(qn("w:themeColor"), THEMED[name][0])
    return e


def _shd(d: _Doc, name: str) -> OxmlElement:
    e = _el("w:shd", val="clear", color="auto", fill=d.hex(name))
    if name in THEMED:
        slot, tint = THEMED[name]
        e.set(qn("w:themeFill"), slot)
        if tint:
            e.set(qn("w:themeFillTint"), tint)
    return e


def _border(d: _Doc, tag: str, name: str, size: int, style: str = "single", space: int = 0) -> OxmlElement:
    e = _el(tag, val=style, sz=size, space=space, color=d.hex(name))
    if name in ("primary", "secondary"):
        e.set(qn("w:themeColor"), THEMED[name][0])
    return e


def run(d: _Doc, par, text: str, size: float = 11, bold: bool = False, color: str = "ink"):
    """A right-to-left run in FONT: Arabic (complex script) and Latin sizes, weight and colour alike."""
    r = par.add_run()
    rpr = r._r.get_or_add_rPr()
    for child in list(rpr):
        rpr.remove(child)
    rpr.append(_el("w:rFonts", ascii=FONT, hAnsi=FONT, cs=FONT, eastAsia=FONT))
    if bold:
        rpr.append(_el("w:b"))
        rpr.append(_el("w:bCs"))
    rpr.append(_color(d, color))
    half = int(round(size * 2))
    rpr.append(_el("w:sz", val=half))
    rpr.append(_el("w:szCs", val=half))
    rpr.append(_el("w:rtl"))
    r.text = text
    return r


def para(d: _Doc, container, align: str | None = None, before: float = 0, after: float = 6, keep_next: bool = False,
         page_break: bool = False, bottom: tuple | None = None, top: tuple | None = None, outline: int | None = None,
         rtl: bool = True):
    """A paragraph: right to left (starts on the right) unless `rtl` is off; align "center" or "left" (the logo)."""
    p = container.add_paragraph()
    ppr = p._p.get_or_add_pPr()
    for child in list(ppr):
        ppr.remove(child)
    if keep_next:
        ppr.append(_el("w:keepNext"))
    if page_break:
        ppr.append(_el("w:pageBreakBefore"))
    if bottom or top:
        bdr = _el("w:pBdr")
        if top:
            bdr.append(_border(d, "w:top", *top))
        if bottom:
            bdr.append(_border(d, "w:bottom", *bottom))
        ppr.append(bdr)
    if rtl:
        ppr.append(_el("w:bidi"))
    ppr.append(_el("w:spacing", before=int(before * 20), after=int(after * 20)))
    if align:
        ppr.append(_el("w:jc", val=align))
    if outline is not None:  # a heading for Word's navigation pane, without a heading style to restyle
        ppr.append(_el("w:outlineLvl", val=outline))
    return p


def first_para(d: _Doc, cell, **kw):
    """The paragraph a new cell already holds, set up like para()."""
    p = cell.paragraphs[0]
    tmp = para(d, cell, **kw)
    p._p.addprevious(tmp._p)
    p._p.getparent().remove(p._p)
    return tmp


def table(d: _Doc, container, widths: list, rows: int = 1, width=None):
    """A borderless table, first column on the right, fixed column widths (EMU)."""
    total = width or sum(widths)
    if hasattr(container, "is_linked_to_previous"):  # a header or footer
        t = container.add_table(rows, len(widths), total)
    else:
        t = container.add_table(rows=rows, cols=len(widths))
    tbl = t._tbl
    tblpr = tbl.tblPr
    for child in list(tblpr):
        tblpr.remove(child)
    tblpr.append(_el("w:bidiVisual"))
    tblpr.append(_el("w:tblW", w=int(total / 635), type="dxa"))
    tblpr.append(_el("w:jc", val="center"))
    borders = _el("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        borders.append(_el(f"w:{side}", val="nil"))
    tblpr.append(borders)
    tblpr.append(_el("w:tblLayout", type="fixed"))
    grid = tbl.tblGrid
    for gc, w in zip(grid.findall(qn("w:gridCol")), widths):
        gc.set(qn("w:w"), str(int(w / 635)))
    for row in t.rows:
        for cell, w in zip(row.cells, widths):
            cell_props(d, cell, w)
    return t


def cell_props(d: _Doc, cell, width, fill: str | None = None, borders: dict | None = None, pad: tuple = (80, 120),
               valign: str = "center"):
    """Width, lines, fill, padding (twips: top/bottom, sides) and vertical alignment of a cell, in schema order."""
    tcpr = cell._tc.get_or_add_tcPr()
    for child in list(tcpr):
        tcpr.remove(child)
    tcpr.append(_el("w:tcW", w=int(width / 635), type="dxa"))
    if borders:
        b = _el("w:tcBorders")
        for side in ("top", "left", "bottom", "right"):
            if side in borders:
                b.append(_border(d, f"w:{side}", *borders[side]))
        tcpr.append(b)
    if fill:
        tcpr.append(_shd(d, fill))
    mar = _el("w:tcMar")
    for side, v in (("top", pad[0]), ("left", pad[1]), ("bottom", pad[0]), ("right", pad[1])):
        mar.append(_el(f"w:{side}", w=v, type="dxa"))
    tcpr.append(mar)
    tcpr.append(_el("w:vAlign", val=valign))


def row_props(row, height_twips: int | None = None, header: bool = False):
    trpr = row._tr.get_or_add_trPr()
    for child in list(trpr):
        trpr.remove(child)
    trpr.append(_el("w:cantSplit"))
    if height_twips:
        trpr.append(_el("w:trHeight", val=height_twips, hRule="atLeast"))
    if header:
        trpr.append(_el("w:tblHeader"))


def field(d: _Doc, par, code: str, cached: str, size: float = 11, bold: bool = False, color: str = "ink"):
    """A Word field (PAGE, NUMPAGES, PAGEREF ...) with the value it shows until Word updates it."""
    for kind in ("begin", None, "separate", "text", "end"):
        r = run(d, par, "", size, bold, color)
        if kind == "text":
            r.text = cached
        elif kind is None:
            it = _el("w:instrText")
            it.set(qn("xml:space"), "preserve")
            it.text = f" {code} "
            r._r.append(it)
        else:
            r._r.append(_el("w:fldChar", fldCharType=kind))


def bookmark(d: _Doc, par, name: str):
    d.bookmark += 1
    start = _el("w:bookmarkStart", id=d.bookmark, name=name)
    end = _el("w:bookmarkEnd", id=d.bookmark)
    ppr = par._p.pPr
    if ppr is not None:
        ppr.addnext(start)
    else:
        par._p.insert(0, start)
    par._p.append(end)


# ---------------------------------------------------------------- the pages

def _logo_picture(d: _Doc, par, logo: bytes, max_h_cm: float, max_w_cm: float):
    lb, w, h = branding.logo_image(logo, 400, 800)
    sc = min(Cm(max_h_cm) / h, Cm(max_w_cm) / w)
    par.add_run().add_picture(lb, width=Emu(int(w * sc)), height=Emu(int(h * sc)))


def cover(d: _Doc, pkg: px.Package):
    doc, cov = d.doc, pkg.cover or {}
    p = para(d, doc, align="left", after=0, rtl=False)  # the logo at the top left
    if pkg.ident.logo:
        try:
            _logo_picture(d, p, pkg.ident.logo, 3, 7)
        except Exception:
            pass
    para(d, doc, before=60, after=0)
    band = table(d, doc, [TEXT_W], rows=2)
    row_props(band.rows[0], 3600)
    row_props(band.rows[1], 140)
    cell_props(d, band.cell(0, 0), TEXT_W, fill="primary", pad=(400, 200))
    cell_props(d, band.cell(1, 0), TEXT_W, fill="secondary", pad=(0, 0))
    c = band.cell(0, 0)
    run(d, first_para(d, c, align="center", after=8), pkg.title, 44, True, "white")
    run(d, para(d, c, align="center", after=0), px.SUBTITLE, 16, False, "white")
    first_para(d, band.cell(1, 0), after=0)
    para(d, doc, before=50, after=0)
    pairs = [(k, v) for k, v in (("اسم المعلم", cov.get("name")), ("الجهة", cov.get("organization"))) if v]
    if pairs:
        label_w = int(TEXT_W * 0.3)
        t = table(d, doc, [label_w, TEXT_W - label_w], rows=len(pairs))
        for i, (k, v) in enumerate(pairs):
            row_props(t.rows[i], 560)
            cell_props(d, t.cell(i, 0), label_w, fill="soft", pad=(100, 160))
            cell_props(d, t.cell(i, 1), TEXT_W - label_w, borders={"bottom": ("secondary", 8)}, pad=(100, 160))
            run(d, first_para(d, t.cell(i, 0), after=0), k, 13, True, "primary")
            run(d, first_para(d, t.cell(i, 1), after=0), v, 13)
    run(d, para(d, doc, align="center", before=40, after=0), f"تاريخ الإصدار: {px.arabic_date(date.today())}", 10,
        False, "muted")


def contents(d: _Doc, parts: list, pages: list):
    doc = d.doc
    run(d, para(d, doc, page_break=True, after=2), "المحتويات", 28, True, "primary")
    run(d, para(d, doc, after=14, bottom=("secondary", 18, "single", 6)), "ترتيب صفحات الملف", 12, False, "muted")
    num_w, page_w = Cm(1.8), Cm(2)
    text_w = TEXT_W - num_w - page_w
    t = table(d, doc, [num_w, text_w, page_w], rows=len(parts))
    for i, part in enumerate(parts):
        row_props(t.rows[i], 760)
        fill = "soft" if i % 2 == 0 else None
        cell_props(d, t.cell(i, 0), num_w, fill="primary", pad=(80, 60))
        cell_props(d, t.cell(i, 1), text_w, fill=fill, pad=(80, 160))
        cell_props(d, t.cell(i, 2), page_w, fill=fill, pad=(80, 60))
        num = px.part_label(i + 1, part, any(p.key in px._SCHOOL_ABOUT() for p in parts))[0]
        run(d, first_para(d, t.cell(i, 0), align="center", after=0), f"{num:02d}" if num else "", 15, True, "white")
        run(d, first_para(d, t.cell(i, 1), after=1), part.title, 13.5, True)
        run(d, para(d, t.cell(i, 1), after=0), part.about, 9.5, False, "muted")
        field(d, first_para(d, t.cell(i, 2), align="center", after=0), f"PAGEREF part{i + 1} \\h",
              str(pages[i] if i < len(pages) and pages[i] else ""), 14, True, "secondary")


def divider(d: _Doc, n: int, part, school: bool = False):
    doc = d.doc
    para(d, doc, page_break=True, after=0)
    para(d, doc, before=120, after=0)
    num = px.part_label(n, part, school)[0]
    run(d, para(d, doc, after=0), f"{num:02d}" if num else "", 72, True, "secondary")
    p = para(d, doc, after=10, bottom=("secondary", 24, "single", 10), outline=0, keep_next=True)
    run(d, p, part.title, 32, True, "primary")
    bookmark(d, p, f"part{n}")
    run(d, para(d, doc, after=18), part.about, 13, False, "muted")
    if part.documents:
        for line in px.divider_lines(part):
            run(d, para(d, doc, after=4), line, 12)


def document_pages(d: _Doc, documents: list):
    """Each page of the teacher's documents as a picture on a page of its own, as large as the page allows."""
    import pymupdf
    doc = d.doc
    max_w, max_h = TEXT_W, PAGE_H - 2 * MARGIN - Cm(2.2)
    try:
        for _g, title, pdf in documents:
            with pymupdf.open(stream=pdf, filetype="pdf") as src:
                for j, page in enumerate(src):
                    pix = page.get_pixmap(dpi=PAGE_DPI, alpha=False)
                    pic = pix.tobytes("jpeg", jpg_quality=82)
                    sc = min(max_w / (pix.width / PAGE_DPI * 914400), max_h / (pix.height / PAGE_DPI * 914400))
                    if j == 0:  # the document's title: a navigation entry, on its first page
                        run(d, para(d, doc, page_break=True, after=4, keep_next=True, outline=1), title, 10, True, "muted")
                    p = para(d, doc, align="center", page_break=j > 0, after=0)
                    p.add_run().add_picture(io.BytesIO(pic), width=Emu(int(pix.width / PAGE_DPI * 914400 * sc)))
    finally:
        tempfiles.release_mupdf()


def blocks(d: _Doc, sec: px.Section):
    """A tool's content: the same neutral blocks the PDF draws, as Word text and tables."""
    doc = d.doc
    for b in sec.blocks:
        kind = b[0]
        if kind == "h":
            _, level, text = b
            size, color = {1: (16, "primary"), 2: (13.5, "primary"), 3: (12, "secondary")}[level]
            p = para(d, doc, before=10 if level == 1 else 6, after=4, keep_next=True, outline=level,
                     bottom=("secondary", 8, "single", 4) if level == 1 else None)
            run(d, p, text, size, True, color)
        elif kind == "p":
            _, text, muted = b
            for chunk in [c for c in re.split(r"\n{2,}", text) if c.strip()]:
                run(d, para(d, doc, after=6), chunk, 10.5 if muted else 11.5, False, "muted" if muted else "ink")
        elif kind == "kv":
            label_w = int(TEXT_W * 0.28)
            t = table(d, doc, [label_w, TEXT_W - label_w], rows=len(b[1]))
            for i, (k, v) in enumerate(b[1]):
                row_props(t.rows[i])
                lines = {s: ("grid", 4) for s in ("top", "bottom", "left", "right")}
                cell_props(d, t.cell(i, 0), label_w, fill="soft", borders=lines)
                cell_props(d, t.cell(i, 1), TEXT_W - label_w, borders=lines)
                run(d, first_para(d, t.cell(i, 0), after=0), k, 10.5, True, "primary")
                run(d, first_para(d, t.cell(i, 1), after=0), v, 10.5)
            para(d, doc, after=4)
        elif kind == "table":
            _, header, rows, widths = b
            n = max(len(header), *(len(r) for r in rows)) if rows else len(header)
            fr = widths if widths and len(widths) == n else [1 / n] * n
            ws = [int(TEXT_W * f) for f in fr]
            t = table(d, doc, ws, rows=len(rows) + 1)
            lines = {s: ("grid", 4) for s in ("top", "bottom", "left", "right")}
            for ri, r in enumerate([header, *rows]):
                row_props(t.rows[ri], header=ri == 0)
                fill = "primary" if ri == 0 else ("stripe" if ri % 2 == 0 else None)
                for ci in range(n):
                    cell_props(d, t.cell(ri, ci), ws[ci], fill=fill, borders=lines, pad=(50, 80), valign="top")
                    text = r[ci] if ci < len(r) else ""
                    run(d, first_para(d, t.cell(ri, ci), after=0), text, 10 if ri else 10.5, ri == 0,
                        "white" if ri == 0 else "ink")
            para(d, doc, after=4)
        elif kind == "list":
            _, items, numbered = b
            for k, it in enumerate(items, 1):
                run(d, para(d, doc, after=2), f"{k}. {it}" if numbered else f"• {it}", 11)
            para(d, doc, after=2)
        elif kind == "card":
            _, title, lines = b
            t = table(d, doc, [TEXT_W], rows=1)
            row_props(t.rows[0])
            t.rows[0]._tr.trPr.remove(t.rows[0]._tr.trPr.find(qn("w:cantSplit")))
            cell_props(d, t.cell(0, 0), TEXT_W, fill="stripe", pad=(80, 180),
                       borders={"right": ("secondary", 24), "top": ("grid", 4), "bottom": ("grid", 4), "left": ("grid", 4)},
                       valign="top")
            run(d, first_para(d, t.cell(0, 0), after=3), title, 11.5, True, "primary")
            for x in lines:
                run(d, para(d, t.cell(0, 0), after=1), x, 10.5)
            para(d, doc, after=4)


def header_footer(d: _Doc, pkg: px.Package):
    sec = d.doc.sections[0]
    sec.different_first_page_header_footer = True
    hdr = sec.header
    hdr.is_linked_to_previous = False
    hdr._element.remove(hdr.paragraphs[0]._p)
    t = table(d, hdr, [TEXT_W // 2, TEXT_W - TEXT_W // 2], rows=1)
    cell_props(d, t.cell(0, 0), TEXT_W // 2, pad=(0, 0), borders={"bottom": ("primary", 10)})
    cell_props(d, t.cell(0, 1), TEXT_W - TEXT_W // 2, pad=(0, 0), borders={"bottom": ("primary", 10)})
    run(d, first_para(d, t.cell(0, 0), after=2), branding.clip(pkg.ident.title or pkg.title, 70), 9.5, True, "primary")
    p = first_para(d, t.cell(0, 1), align="left", after=2, rtl=False)
    if pkg.ident.logo:
        try:
            _logo_picture(d, p, pkg.ident.logo, 0.75, 3.2)
            run(d, p, "  ", 9)
        except Exception:
            pass
    run(d, p, branding.clip(pkg.ident.organization or pkg.ident.author, 60) or branding.PLATFORM, 9, False, "muted")
    para(d, hdr, after=0)
    ftr = sec.footer
    ftr.is_linked_to_previous = False
    fp = ftr.paragraphs[0]
    new = para(d, ftr, align="center", after=0, top=("secondary", 6, "single", 4))
    fp._p.getparent().remove(fp._p)
    run(d, new, "صفحة ", 9, False, "muted")
    field(d, new, "PAGE", "1", 9, True, "secondary")
    run(d, new, " من ", 9, False, "muted")
    field(d, new, "NUMPAGES", "1", 9, False, "muted")
    sec.first_page_header.is_linked_to_previous = False
    sec.first_page_footer.is_linked_to_previous = False


def _setup(d: _Doc, pkg: px.Package):
    doc = d.doc
    sec = doc.sections[0]
    sec.page_width, sec.page_height = PAGE_W, PAGE_H
    sec.left_margin = sec.right_margin = MARGIN
    sec.top_margin, sec.bottom_margin = Cm(2), Cm(1.8)
    sec.header_distance = sec.footer_distance = Cm(0.9)
    body = doc.element.body
    for p in list(body.findall(qn("w:p"))):  # the template's empty first paragraph
        body.remove(p)
    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(11)
    rpr = normal.element.get_or_add_rPr()
    rpr.rFonts.set(qn("w:cs"), FONT)
    lang = _el("w:lang", val="ar-SA", bidi="ar-SA")
    rpr.append(lang)
    props = doc.core_properties
    props.title = pkg.ident.title or pkg.title
    props.author = pkg.ident.author or pkg.ident.organization or branding.PLATFORM
    props.subject = pkg.title
    props.comments = branding.PLATFORM


def _theme(data: bytes, pal: branding.Palette) -> bytes:
    """The file's theme carries the palette (Accent 1, Accent 2); Word refreshes the contents' fields on opening."""
    src = zipfile.ZipFile(io.BytesIO(data))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for item in src.infolist():
            content = src.read(item.filename)
            if item.filename == "word/theme/theme1.xml":
                x = content.decode()
                x = re.sub(r'(<a:accent1>\s*<a:srgbClr val=")[0-9A-Fa-f]{6}', r"\g<1>" + pal.primary, x)
                x = re.sub(r'(<a:accent2>\s*<a:srgbClr val=")[0-9A-Fa-f]{6}', r"\g<1>" + pal.secondary, x)
                x = re.sub(r'<a:clrScheme name="[^"]*"', '<a:clrScheme name="ملف الإنجاز"', x, count=1)
                content = x.encode()
            elif item.filename == "word/settings.xml":
                x = content.decode()
                x = re.sub(r"<w:zoom(?![^>]*w:percent)", '<w:zoom w:percent="100"', x, count=1)
                if "w:updateFields" not in x and "<w:compat" in x:  # its place in the schema: before compat
                    x = x.replace("<w:compat", '<w:updateFields w:val="true"/><w:compat', 1)
                content = x.encode()
            out.writestr(item, content)
    return buf.getvalue()


def render_docx(pkg: px.Package, pages: list | None = None) -> bytes:
    """The combined file in Word. `pages`: the parts' first pages in the PDF, shown in the contents until Word
    counts its own."""
    d = _Doc(pkg.ident.palette)
    _setup(d, pkg)
    header_footer(d, pkg)
    sect = d.doc.sections[0]._sectPr  # the section runs right to left; bidi sits before docGrid in the schema
    grid = sect.find(qn("w:docGrid"))
    (grid.addprevious if grid is not None else sect.append)(_el("w:bidi"))
    found = px.parts(pkg)
    cover(d, pkg)
    contents(d, found, pages or [])
    for n, part in enumerate(found, 1):
        divider(d, n, part, any(p.key in px._SCHOOL_ABOUT() for p in found))
        if part.section is not None:
            para(d, d.doc, page_break=True, after=0)
            blocks(d, part.section)
        if part.documents:
            document_pages(d, part.documents)
    buf = io.BytesIO()
    d.doc.save(buf)
    return _theme(buf.getvalue(), pkg.ident.palette)
