"""The portfolio's designs besides «أمواج» (the first, drawn in portfolio_exporters): each one a title page, the band
that opens a part, and the slim header of the other pages. They take the same palette (the logo's, the teacher's
pick, or their own) and the same geometry, so the contents and every part's pages flow the same in all of them."""
import branding

DESIGNS = {  # id: name shown to the teacher
    "waves": "أمواج",
    "formal": "رسمي بإطار",
    "modern": "عصري بشريط جانبي",
    "kids": "ملوّن للابتدائي",
    "print": "للطباعة بالأبيض والأسود",
}
DEFAULT = "waves"
# a design's own colours when neither a logo nor the teacher chose any
KIDS = branding.Palette("2D6FC4", "F0A202", "1B4F8C", "EAF3FC", "F7FBFE", False)
PRINT = branding.Palette("222222", "6A6A6A", "111111", "EEEEEE", "F7F7F7", True)


def pick(value) -> str:
    return value if value in DESIGNS else DEFAULT


def palette_for(design: str, pal, chosen: bool):
    """Black and white stays black and white; the colourful one has its own colours unless some were chosen."""
    if design == "print":
        return PRINT
    if design == "kids" and not chosen:
        return KIDS
    return pal


def _hex(c):
    from reportlab.lib import colors
    return colors.HexColor("#" + c)


def _details(canv, pe, cover, X, Y, k, top, left, right, pal, label_color=None, line_color=None):
    """The teacher's details: label on the right, value on the left, a thin line between rows."""
    rows = [(label, cover.get(key)) for key, label in pe.COVER_FIELDS if cover.get(key)]
    y = top
    for i, (label, value) in enumerate(rows):
        canv.setFont(pe.FB, 21 * k); canv.setFillColor(_hex(label_color or pal.primary))
        canv.drawRightString(X(right), Y(y + 20), branding.ar(label))
        size = pe._fit(canv, value, pe.F, 21 * k, (right - left - 190) * k)
        canv.setFont(pe.F, size); canv.setFillColor(_hex(pe.D_MUTED))
        canv.drawString(X(left), Y(y + 20), branding.ar(value))
        if i < len(rows) - 1:
            canv.setStrokeColor(_hex(line_color or pe.D_LINE)); canv.setLineWidth(0.75)
            canv.line(X(left), Y(y + 40), X(right), Y(y + 40))
        y += 58
    return y


# ---------------------------------------------------------------- title pages

def cover(design, canv, w, h, pal, cover_data, logo_mark):
    import portfolio_exporters as pe
    k = pe._px(w)
    X, Y = (lambda v: v * k), (lambda v: h - v * k)
    canv.saveState()
    {"formal": _cover_formal, "print": _cover_formal, "modern": _cover_modern, "kids": _cover_kids}[design](
        canv, pe, w, h, k, X, Y, pal, cover_data, logo_mark, design)
    canv.restoreState()


def _motto(cover_data, pe):
    return cover_data.get("motto") or pe.MOTTO


def _cover_formal(canv, pe, w, h, k, X, Y, pal, c, logo, design):
    """A framed page, as an official file: a double frame, the logo at the top, the title in the middle."""
    canv.setStrokeColor(_hex(pal.primary)); canv.setLineWidth(3 * k)
    canv.rect(X(30), Y(1093), 734 * k, 1063 * k, stroke=1, fill=0)
    canv.setStrokeColor(_hex(pal.secondary)); canv.setLineWidth(1.1 * k)
    canv.rect(X(42), Y(1081), 710 * k, 1039 * k, stroke=1, fill=0)
    for cx, cy in ((42, 42), (752, 42), (42, 1081), (752, 1081)):  # small squares in the frame's corners
        canv.setFillColor(_hex(pal.primary)); canv.rect(X(cx - 7), Y(cy + 7), 14 * k, 14 * k, stroke=0, fill=1)
    cx = w / 2
    if logo:
        pe._logo_box(canv, logo, cx - 85 * k, Y(90), 170 * k, 110 * k, 12 * k)
    if c.get("year"):
        canv.setFont(pe.FB, 24 * k); canv.setFillColor(_hex(pal.secondary))
        canv.drawCentredString(cx, Y(300), branding.ar(f"العام الدراسي {c['year']}"))
    canv.setFillColor(_hex(pal.primary)); canv.setFont(pe.FX, 100 * k)
    canv.drawCentredString(cx, Y(420), branding.ar("ملف الإنجاز"))
    canv.setFont(pe.FM, 24 * k); canv.setFillColor(_hex(pe.D_MUTED))
    canv.drawCentredString(cx, Y(470), branding.ar(pe.SUBTITLE))
    canv.setStrokeColor(_hex(pal.secondary)); canv.setLineWidth(2.5 * k)
    canv.line(cx - 90 * k, Y(500), cx + 90 * k, Y(500))
    canv.setFillColor(_hex(pal.secondary)); canv.circle(cx, Y(500), 6 * k, stroke=0, fill=1)
    rows = sum(1 for key, _ in pe.COVER_FIELDS if c.get(key))
    if rows:
        top = 560
        canv.setStrokeColor(_hex(pal.primary)); canv.setLineWidth(1.2 * k)
        canv.rect(X(110), Y(top + rows * 58 + 10), 574 * k, (rows * 58 + 30) * k, stroke=1, fill=0)
        _details(canv, pe, c, X, Y, k, top + 4, 140, 654, pal)
    motto = _motto(c, pe)
    canv.setFont(pe.FM, pe._fit(canv, motto, pe.FM, 20 * k, 640 * k)); canv.setFillColor(_hex(pal.primary))
    canv.drawCentredString(cx, Y(1035), branding.ar(motto))


def _cover_modern(canv, pe, w, h, k, X, Y, pal, c, logo, design):
    """A coloured column on the right with the year and the title; the details on the white side."""
    col = 300
    canv.setFillColor(_hex(pal.primary)); canv.rect(X(794 - col), 0, col * k, h, stroke=0, fill=1)
    canv.setFillColor(_hex(pal.secondary)); canv.rect(X(794 - col - 12), 0, 12 * k, h, stroke=0, fill=1)
    right = 794 - 40
    if c.get("year"):
        canv.setFont(pe.FB, 22 * k); canv.setFillColor(_hex(branding._mix(pal.secondary, "FFFFFF", 0.55)))
        canv.drawRightString(X(right), Y(150), branding.ar(f"العام الدراسي {c['year']}"))
    canv.setFillColor(_hex("FFFFFF")); canv.setFont(pe.FX, 78 * k)
    canv.drawRightString(X(right), Y(420), branding.ar("ملف"))
    canv.drawRightString(X(right), Y(510), branding.ar("الإنجاز"))
    canv.setFont(pe.FM, pe._fit(canv, pe.SUBTITLE, pe.FM, 19 * k, (col - 70) * k))
    canv.setFillColor(_hex(branding._mix(pal.primary, "FFFFFF", 0.7)))
    canv.drawRightString(X(right), Y(560), branding.ar(pe.SUBTITLE))
    if logo:
        pe._logo_box(canv, logo, X(60), Y(70), 160 * k, 104 * k, 14 * k, fill="FFFFFF")
    side = 794 - col - 50
    if c.get("name"):
        size = pe._fit(canv, c["name"], pe.FX, 40 * k, (side - 60) * k)
        canv.setFont(pe.FX, size); canv.setFillColor(_hex(pal.primary))
        canv.drawRightString(X(side), Y(400), branding.ar(c["name"]))
        canv.setFillColor(_hex(pal.secondary)); canv.rect(X(side - 80), Y(428), 80 * k, 5 * k, stroke=0, fill=1)
    y = 480
    for key, label in pe.COVER_FIELDS:
        if key == "name" or not c.get(key):
            continue
        canv.setFont(pe.FB, 16 * k); canv.setFillColor(_hex(pal.secondary))
        canv.drawRightString(X(side), Y(y), branding.ar(label))
        canv.setFont(pe.F, pe._fit(canv, c[key], pe.F, 22 * k, (side - 60) * k)); canv.setFillColor(_hex(pe.D_MUTED))
        canv.drawRightString(X(side), Y(y + 32), branding.ar(c[key]))
        y += 78
    motto = _motto(c, pe)
    canv.setFont(pe.FM, pe._fit(canv, motto, pe.FM, 18 * k, (side - 60) * k)); canv.setFillColor(_hex(pal.primary))
    canv.drawRightString(X(side), Y(1060), branding.ar(motto))


def _cover_kids(canv, pe, w, h, k, X, Y, pal, c, logo, design):
    """Soft background, big round shapes in the corners, the title on a white card."""
    canv.setFillColor(_hex(pal.soft)); canv.rect(0, 0, w, h, stroke=0, fill=1)
    light = branding._mix(pal.secondary, "FFFFFF", 0.35)
    for (x, y, r, col) in ((794, 0, 210, pal.primary), (0, 150, 120, pal.secondary), (70, 1123, 170, light),
                           (794, 1080, 90, pal.primary), (640, 260, 26, pal.secondary), (150, 330, 16, pal.primary),
                           (700, 900, 20, light), (90, 760, 22, pal.primary)):
        canv.setFillColor(_hex(col)); canv.circle(X(x), Y(y), r * k, stroke=0, fill=1)
    canv.setFillColor(_hex("FFFFFF"))
    canv.roundRect(X(90), Y(990), 614 * k, 690 * k, 40 * k, stroke=0, fill=1)
    canv.setStrokeColor(_hex(pal.secondary)); canv.setLineWidth(4 * k); canv.setDash(14 * k, 10 * k)
    canv.roundRect(X(106), Y(974), 582 * k, 658 * k, 32 * k, stroke=1, fill=0)
    canv.setDash()
    cx = w / 2
    if logo:
        pe._logo_box(canv, logo, cx - 75 * k, Y(250), 150 * k, 96 * k, 18 * k)
    if c.get("year"):
        canv.setFont(pe.FB, 22 * k); canv.setFillColor(_hex(pal.secondary))
        canv.drawCentredString(cx, Y(370), branding.ar(f"العام الدراسي {c['year']}"))
    canv.setFillColor(_hex(pal.primary)); canv.setFont(pe.FX, 92 * k)
    canv.drawCentredString(cx, Y(475), branding.ar("ملف الإنجاز"))
    canv.setFont(pe.FM, 22 * k); canv.setFillColor(_hex(pe.D_MUTED))
    canv.drawCentredString(cx, Y(520), branding.ar(pe.SUBTITLE))
    _details(canv, pe, c, X, Y, k, 570, 150, 644, pal, label_color=pal.primary)
    motto = _motto(c, pe)
    size = pe._fit(canv, motto, pe.FM, 19 * k, 560 * k)
    canv.setFillColor(_hex(pal.primary)); canv.roundRect(X(130), Y(1075), 534 * k, 54 * k, 27 * k, stroke=0, fill=1)
    canv.setFont(pe.FM, size); canv.setFillColor(_hex("FFFFFF"))
    canv.drawCentredString(cx, Y(1055), branding.ar(motto))


# ---------------------------------------------------------------- the band that opens a part

def band(design, c, pe, k, x0, y_top, w, full, pal, number, label, title):
    c.saveState()
    {"formal": _band_formal, "print": _band_formal, "modern": _band_modern, "kids": _band_kids}[design](
        c, pe, k, x0, y_top, w, full, pal, number, label, title)
    c.restoreState()


def _texts(c, pe, k, right, left, mid, label, title, label_color, title_color):
    c.setFillColor(_hex(label_color)); c.setFont(pe.FM, 18 * k)
    c.drawRightString(right, mid + 14 * k, branding.ar(label))
    c.setFillColor(_hex(title_color)); c.setFont(pe.FX, pe._fit(c, title, pe.FX, 40 * k, right - left))
    c.drawRightString(right, mid - 26 * k, branding.ar(title))


def _logo_plain(c, pe, logo, left, mid, k):
    if not logo:
        return left
    img, iw, ih = logo[:3]
    sc = min(60 * k / ih, 100 * k / iw)
    c.drawImage(img, left, mid - ih * sc / 2, width=iw * sc, height=ih * sc, mask="auto")
    return left + iw * sc + 16 * k


def _band_formal(c, pe, k, x0, y_top, w, full, pal, number, label, title):
    """No fill: the number in a framed square, the title, and a double rule under them."""
    right, mid = x0 + w - 56 * k, y_top - (34 + 44) * k
    text_right = right
    if number is not None:
        s = 70 * k
        c.setStrokeColor(_hex(pal.primary)); c.setLineWidth(2.2 * k)
        c.rect(right - s, mid - s / 2, s, s, stroke=1, fill=0)
        c.setFillColor(_hex(pal.primary)); c.setFont(pe.FX, 36 * k)
        c.drawCentredString(right - s / 2, mid - 12 * k, pe.eastern(number))
        text_right = right - s - 22 * k
    left = _logo_plain(c, pe, getattr(c, "logo_mark", None), x0 + 56 * k, mid, k)
    _texts(c, pe, k, text_right, left, mid, label, title, pal.secondary, pal.primary)
    base = y_top - full + 14 * k
    c.setStrokeColor(_hex(pal.primary)); c.setLineWidth(2.6 * k)
    c.line(x0 + 56 * k, base + 6 * k, x0 + w - 56 * k, base + 6 * k)
    c.setStrokeColor(_hex(pal.secondary)); c.setLineWidth(1 * k)
    c.line(x0 + 56 * k, base, x0 + w - 56 * k, base)


def _band_modern(c, pe, k, x0, y_top, w, full, pal, number, label, title):
    """A light band with a coloured block on the right holding the number."""
    c.setFillColor(_hex(pal.soft)); c.rect(x0, y_top - full, w, full, stroke=0, fill=1)
    block = 150 * k
    c.setFillColor(_hex(pal.primary)); c.rect(x0 + w - block, y_top - full, block, full, stroke=0, fill=1)
    c.setFillColor(_hex(pal.secondary)); c.rect(x0 + w - block - 8 * k, y_top - full, 8 * k, full, stroke=0, fill=1)
    mid = y_top - (34 + 38) * k
    if number is not None:
        c.setFillColor(_hex("FFFFFF")); c.setFont(pe.FX, 56 * k)
        c.drawCentredString(x0 + w - block / 2, mid - 20 * k, pe.eastern(number))
    logo = getattr(c, "logo_mark", None)
    left = x0 + 56 * k
    if logo:
        pe._logo_box(c, logo, left, mid + 34 * k, 104 * k, 68 * k, 12 * k)
        left += 120 * k
    _texts(c, pe, k, x0 + w - block - 34 * k, left, mid, label, title, pal.secondary, pal.primary)


def _band_kids(c, pe, k, x0, y_top, w, full, pal, number, label, title):
    """A rounded coloured band with dots and the number in a round badge."""
    inset = 26 * k
    c.setFillColor(_hex(pal.primary))
    c.roundRect(x0 + inset, y_top - full + 4 * k, w - 2 * inset, full - 24 * k, 34 * k, stroke=0, fill=1)
    light = branding._mix(pal.secondary, "FFFFFF", 0.4)
    for dx, dy, r in ((140, 30, 9), (220, 112, 6), (420, 26, 7), (300, 120, 5)):
        c.setFillColor(_hex(light)); c.circle(x0 + dx * k, y_top - dy * k, r * k, stroke=0, fill=1)
    right, mid = x0 + w - 62 * k, y_top - (34 + 38) * k
    text_right = right
    if number is not None:
        r = 38 * k
        c.setFillColor(_hex(pal.secondary)); c.circle(right - r, mid, r, stroke=0, fill=1)
        c.setStrokeColor(_hex("FFFFFF")); c.setLineWidth(3 * k); c.circle(right - r, mid, r - 5 * k, stroke=1, fill=0)
        c.setFillColor(_hex("FFFFFF")); c.setFont(pe.FX, 36 * k)
        c.drawCentredString(right - r, mid - 13 * k, pe.eastern(number))
        text_right = right - 2 * r - 22 * k
    logo = getattr(c, "logo_mark", None)
    left = x0 + 62 * k
    if logo:
        pe._logo_box(c, logo, left, mid + 34 * k, 104 * k, 68 * k, 16 * k)
        left += 120 * k
    _texts(c, pe, k, text_right, left, mid, label, title, branding._mix(pal.secondary, "FFFFFF", 0.5), "FFFFFF")


# ---------------------------------------------------------------- the slim header of the other pages

def header(design, canv, pe, w, h, margin, pal, title, mark):
    from reportlab.lib.units import mm
    if design in ("formal", "print"):
        canv.setStrokeColor(_hex(pal.primary)); canv.setLineWidth(1.4)
        canv.line(margin, h - 13.5 * mm, w - margin, h - 13.5 * mm)
        canv.setStrokeColor(_hex(pal.secondary)); canv.setLineWidth(0.5)
        canv.line(margin, h - 14.4 * mm, w - margin, h - 14.4 * mm)
    elif design == "modern":
        canv.setFillColor(_hex(pal.primary)); canv.rect(w - 9 * mm, h - 16 * mm, 9 * mm, 16 * mm, stroke=0, fill=1)
        canv.setFillColor(_hex(pal.secondary)); canv.rect(w - 10.2 * mm, h - 16 * mm, 1.2 * mm, 16 * mm, stroke=0, fill=1)
    else:  # kids
        canv.setFillColor(_hex(pal.primary)); canv.roundRect(margin, h - 5 * mm, w - 2 * margin, 3 * mm, 1.5 * mm, stroke=0, fill=1)
        canv.setFillColor(_hex(pal.secondary)); canv.circle(w - margin - 2 * mm, h - 3.5 * mm, 2.4 * mm, stroke=0, fill=1)
    canv.setFont(pe.FB, 9.5); canv.setFillColor(_hex(pal.primary))
    right = w - margin - (6 * mm if design == "modern" else 0)
    canv.drawRightString(right, h - 10.5 * mm, branding.ar(branding.clip(title, 70)))
    if mark:
        img, iw, ih = mark[:3]
        sc = min(7 * mm / ih, 30 * mm / iw)
        canv.drawImage(img, margin, h - 12 * mm, width=iw * sc, height=ih * sc, mask="auto")
