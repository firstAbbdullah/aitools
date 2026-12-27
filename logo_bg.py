"""Removing a logo's plain background, here on the server (Pillow and NumPy, no outside service).

The background is the colour that runs around the image's edges: everything of that colour that touches
an edge becomes transparent, with a soft rim so the logo's outline is not jagged. A colour of the same
shade inside the logo (the inside of a letter, a white star) stays, because it does not reach an edge.
A photo, or a background that is not one plain colour, is left as it is and the user is told."""
import io

MAX_SIDE = 1200          # the result's longest side (an uploaded logo is cut to 600 when saved)
TOL = 34.0               # colour distance (0..441) still counted as the background
SOFT = 30.0              # beyond TOL: a soft rim whose transparency fades out


class BackgroundError(ValueError):
    pass


def remove_background(data: bytes) -> bytes:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter, UnidentifiedImageError
    import safety
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            probe.verify()
        if fmt not in ("PNG", "JPEG", "WEBP"):
            raise BackgroundError("صيغة الشعار غير مدعومة، استخدم PNG أو JPG.")
        img = Image.open(io.BytesIO(data))
        img.load()
    except BackgroundError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, *safety.IMAGE_ERRORS):
        raise BackgroundError("ملف الشعار غير صالح أو تالف.")
    with img:
        rgba = img.convert("RGBA")
    rgba.thumbnail((MAX_SIDE, MAX_SIDE))
    a = np.asarray(rgba).astype(np.float32)
    h, w = a.shape[:2]
    if h < 8 or w < 8:
        raise BackgroundError("الشعار صغير جدًا.")
    rgb, alpha = a[..., :3], a[..., 3]
    edge = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    solid = edge[edge[:, 3] > 200]
    if len(solid) < len(edge) * 0.5:
        raise BackgroundError("خلفية هذا الشعار شفافة أصلًا.")
    bg = np.median(solid[:, :3], axis=0)
    near_edge = np.sqrt(((solid[:, :3] - bg) ** 2).sum(axis=1)) <= TOL
    if near_edge.mean() < 0.7:  # the edges are not one colour: a photo or a pattern
        raise BackgroundError("خلفية هذا الشعار ليست لونًا واحدًا، فلا يمكن إزالتها تلقائيًا. ارفعه كما هو.")
    dist = np.sqrt(((rgb - bg) ** 2).sum(axis=2))
    # the background: the near-colour area that touches an edge (flood fill on a mask, in Pillow's C code)
    mask = Image.fromarray(np.where((dist <= TOL + SOFT) & (alpha > 0), 255, 0).astype(np.uint8), "L").copy()  # a copy: an array-backed image is not filled in place
    m = np.asarray(mask)
    seeds = [(x, 0) for x in range(w)] + [(x, h - 1) for x in range(w)] + [(0, y) for y in range(h)] + [(w - 1, y) for y in range(h)]
    for x, y in seeds:
        if m[y, x] == 255 and mask.getpixel((x, y)) == 255:
            ImageDraw.floodfill(mask, (x, y), 128, thresh=0)
    reach = np.asarray(mask) == 128
    if reach.mean() > 0.97:
        raise BackgroundError("لم نجد في الصورة شعارًا يختلف عن خلفيته.")
    if reach.mean() < 0.02:
        raise BackgroundError("لم نجد خلفية واضحة حول الشعار. ارفعه كما هو.")
    keep = np.clip((dist - TOL) / SOFT, 0, 1)          # 0 = background, 1 = logo; a fade on the rim
    new_alpha = np.where(reach, keep * alpha, alpha)
    # unmix the background from the soft rim, so a white halo does not stay on a dark page
    k = np.where(reach & (keep > 0), keep, 1)[..., None]
    rgb = np.where(reach[..., None] & (keep[..., None] > 0), np.clip((rgb - bg * (1 - k)) / k, 0, 255), rgb)
    out = Image.fromarray(np.dstack([rgb, new_alpha]).astype(np.uint8), "RGBA")
    # a little smoothing of the alpha only: no stair steps on curved outlines
    out.putalpha(out.getchannel("A").filter(ImageFilter.SMOOTH))
    box = out.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    if box:  # trim the now empty margin, keeping a few pixels around the logo
        pad = max(2, round(max(w, h) * 0.01))
        out = out.crop((max(0, box[0] - pad), max(0, box[1] - pad), min(w, box[2] + pad), min(h, box[3] + pad)))
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()
