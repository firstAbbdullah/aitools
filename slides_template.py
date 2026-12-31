"""عرض بقالب المدرسة: the teacher uploads the school's PowerPoint template, writes (or dictates) the slides, and gets
a presentation in that template: its backgrounds, logos, colours and fonts, with the content put in its places.

A template comes in one of two shapes:
- with slides (a cover, a content slide, often a closing slide): those slides are the models. Each new slide is a
  copy of its model (pictures, shapes and all), with the model's title and body text replaced by the teacher's,
  in the model's own font, size and colour;
- with layouts only (an empty .potx or .pptx): each new slide is made on the right layout and its placeholders
  are filled.
The teacher sees the template's slides as pictures and can change which is the cover, the content and the
closing slide. The model slides themselves are not in the result (the closing slide is copied at the end).

Nothing sent is trusted: the template is copied without links to outside files (doc_convert._safe_docx), texts are
cut to their limits and written as plain text, pictures are decoded and re-encoded by Pillow.
"""
import base64
import binascii
import copy
import io
import json
import logging
import os
import re
import secrets
import shutil
import tempfile
import zipfile
from pathlib import Path

import safety
import storage
import tempfiles
from analyzer import AnalysisError

log = logging.getLogger("platform.slides_template")

MAX_MB = 100
MAX_TEMPLATE_SLIDES = 80       # slides in the uploaded template
MAX_PREVIEWS = 24              # of them shown as pictures to choose from
MAX_SLIDES = 60                # slides the teacher writes
MAX_POINTS = 12                # points on one slide
MAX_TITLE = 160
MAX_POINT = 400
MAX_NOTES = 3000
MAX_IMAGES = 30
IMAGE_MAX_BYTES = 6 * 1024 * 1024
IMAGE_MAX_SIDE = 2000
THUMB_WIDTH = 360
CACHE_TTL = 3 * 3600
CACHE_MAX_BYTES = 800 * 1024 * 1024
CACHE_DIR = storage.DATA_DIR / "cache" / "slides_template"
EXPIRED_MSG = "انتهت صلاحية القالب على الخادم؛ ارفعه مرة أخرى."
PPTX_MEDIA = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
KINDS = {"content": "شريحة محتوى", "section": "عنوان قسم"}
ROLES = {"cover": "الغلاف", "content": "المحتوى", "closing": "الختام"}
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")
_DATA_URL = re.compile(r"^data:image/(png|jpeg|jpg|webp|gif);base64,([A-Za-z0-9+/=\s]+)$")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]")
_ARABIC = re.compile(r"[\u0600-\u06FF]")
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _cache() -> tempfiles.Cache:
    return tempfiles.register("slides_template", CACHE_DIR, CACHE_TTL, CACHE_MAX_BYTES, ("json",))


_cache()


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
    if not _path(token, "tpl.pptx").is_file():
        raise ValueError(EXPIRED_MSG)
    for p in CACHE_DIR.glob(f"{token}.*"):
        p.touch()
    return meta


def _save_meta(token: str, meta: dict) -> None:
    tempfiles.write_atomic(_path(token, "json"), json.dumps(meta, ensure_ascii=False))


def stem(name: str) -> str:
    s = Path(str(name)).stem.strip() or "عرض"
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s)[:80]


def _clean(value, limit: int, lines: bool = False) -> str:
    if not isinstance(value, str):
        value = "" if value is None or isinstance(value, (dict, list, bool)) else str(value)
    value = _CONTROL.sub("", value).replace("\r\n", "\n").replace("\r", "\n")
    parts = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in value.split("\n")]
    parts = [ln for ln in parts if ln]
    return ("\n".join(parts) if lines else " ".join(parts))[:limit].strip()


# ---------------------------------------------------------------- the template

def _copy_template(src: Path, dest: Path) -> None:
    """A safe .pptx copy of the upload: no outside links; a template (.potx) gets the content type of a
    presentation, so it opens like one."""
    import doc_convert
    work = dest.with_name(f".{dest.name}.{secrets.token_hex(4)}.part")
    try:
        doc_convert._safe_docx(src, work.with_suffix(".pptx"))
        fixed = work.with_suffix(".fix.part")
        with zipfile.ZipFile(work.with_suffix(".pptx")) as z, zipfile.ZipFile(fixed, "w", zipfile.ZIP_DEFLATED) as out:
            for info in z.infolist():
                data = z.read(info)
                if info.filename == "[Content_Types].xml":
                    data = data.replace(b"presentationml.template.main+xml", b"presentationml.presentation.main+xml")
                    data = data.replace(b"presentationml.slideshow.main+xml", b"presentationml.presentation.main+xml")
                out.writestr(info, data)
        os.replace(fixed, dest)
    finally:
        work.with_suffix(".pptx").unlink(missing_ok=True)
        work.with_suffix(".fix.part").unlink(missing_ok=True)


def _open(path: Path):
    from pptx import Presentation
    try:
        return Presentation(str(path))
    except Exception:
        raise AnalysisError("تعذّر فتح قالب PowerPoint؛ قد يكون تالفًا أو محميًا بكلمة مرور. احفظه من جديد ثم ارفعه.")


def _ph_type(shape) -> str | None:
    """The placeholder kind of a shape: title, body, subtitle, picture, other; None when not a placeholder."""
    from pptx.enum.shapes import PP_PLACEHOLDER as T
    if not shape.is_placeholder:
        return None
    try:
        t = shape.placeholder_format.type
    except Exception:
        return "other"
    if t in (T.TITLE, T.CENTER_TITLE, T.VERTICAL_TITLE):
        return "title"
    if t == T.SUBTITLE:
        return "subtitle"
    if t in (T.BODY, T.OBJECT, T.VERTICAL_BODY, T.VERTICAL_OBJECT):
        return "body"
    if t == T.PICTURE:
        return "picture"
    if t in (T.DATE, T.FOOTER, T.SLIDE_NUMBER, T.HEADER):
        return "footer"
    return "other"


def _font_size(shape) -> float:
    best = 0.0
    for p in shape.text_frame.paragraphs:
        for r in p.runs:
            if r.font.size:
                best = max(best, r.font.size.pt)
    return best


def _roles(slide, w: int, h: int) -> dict:
    """Which shape of a slide takes the title, which the text, where a picture goes."""
    title = body = pic = None
    texts = []
    for sh in slide.shapes:
        kind = _ph_type(sh)
        if kind == "title" and title is None:
            title = sh
        elif kind in ("body", "subtitle") and (body is None or (sh.width or 0) * (sh.height or 0) > (body.width or 0) * (body.height or 0)):
            body = sh
        elif kind == "picture" and pic is None:
            pic = sh
        elif kind is None and sh.has_text_frame and sh.text_frame.text.strip() and sh.width and sh.height:
            texts.append(sh)
    rest = [s for s in texts if s is not title]
    if title is None and rest:
        # the biggest text near the top
        top = [s for s in rest if (s.top or 0) < h * 0.5] or rest
        title = max(top, key=lambda s: (_font_size(s), -(s.top or 0), s.width * s.height))
        rest = [s for s in rest if s is not title]
    if body is None and rest:
        big = [s for s in rest if s.width * s.height > w * h * 0.04]
        if big:
            body = max(big, key=lambda s: s.width * s.height)
    return {"title": title, "body": body, "picture": pic}


def _layout_ok(layout) -> tuple[bool, bool]:
    kinds = [_ph_type(sh) for sh in layout.placeholders]
    return "title" in kinds, "body" in kinds or "subtitle" in kinds


def analyse(prs) -> dict:
    """The template's models: its slides when it has any, else its layouts; and the default choice."""
    w, h = prs.slide_width, prs.slide_height
    slides = list(prs.slides)
    if slides:
        items = []
        for i, s in enumerate(slides):
            r = _roles(s, w, h)
            items.append({"title": r["title"] is not None, "body": r["body"] is not None, "picture": r["picture"] is not None})
        n = len(slides)
        content = next((i for i in range(1, n) if items[i]["title"] and items[i]["body"]), 1 if n > 1 else 0)
        closing = n - 1 if n >= 3 and n - 1 != content else None
        return {"source": "slides", "count": n, "items": items,
                "choice": {"cover": 0, "content": content, "closing": closing}}
    layouts = list(prs.slide_layouts)
    items, usable = [], []
    for i, lay in enumerate(layouts):
        has_t, has_b = _layout_ok(lay)
        items.append({"title": has_t, "body": has_b, "picture": any(_ph_type(s) == "picture" for s in lay.placeholders),
                      "name": (lay.name or "")[:60]})
        if has_t:
            usable.append(i)
    if not usable:
        raise AnalysisError("القالب لا يحتوي على شرائح ولا على تخطيطات فيها مكان للعنوان؛ أضف إليه شريحة غلاف "
                            "وشريحة محتوى في PowerPoint ثم ارفعه.")
    from pptx.enum.shapes import PP_PLACEHOLDER as T
    cover = next((i for i in usable if any(s.placeholder_format.type == T.CENTER_TITLE for s in layouts[i].placeholders)), usable[0])
    content = next((i for i in usable if i != cover and items[i]["body"] and not items[i]["picture"]),
                   next((i for i in usable if items[i]["body"]), cover))
    return {"source": "layouts", "count": len(layouts), "items": items, "usable": usable,
            "choice": {"cover": cover, "content": content, "closing": None}}


def _catalog(prs, info: dict, dest: Path) -> None:
    """The deck shown as pictures to choose from: the template's slides (the first MAX_PREVIEWS), or one sample
    slide per usable layout."""
    if info["source"] == "slides":
        ids = prs.slides._sldIdLst
        for sid in list(ids)[MAX_PREVIEWS:]:
            prs.part.drop_rel(sid.rId)
            ids.remove(sid)
    else:
        for i in info["usable"][:MAX_PREVIEWS]:
            s = prs.slides.add_slide(prs.slide_layouts[i])
            for sh in list(s.placeholders):
                kind = _ph_type(sh)
                if kind == "title":
                    _write(sh, ["عنوان الشريحة"], keep_bullets=False)
                elif kind in ("body", "subtitle"):
                    _write(sh, ["النص هنا", "نقطة ثانية"] if kind == "body" else ["العنوان الفرعي"], keep_bullets=True)
                elif kind == "picture":
                    pass
    prs.save(str(dest))


def _render(pptx: Path, pdf: Path, timeout: float = 120) -> None:
    import doc_convert
    if not doc_convert.word_available():
        raise ValueError("عرض الشرائح صورًا غير متاح الآن على الخادم.")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".lo-", dir=CACHE_DIR))
    try:
        shutil.copyfile(pptx, work / "deck.pptx")
        doc_convert.soffice_convert([work / "deck.pptx"], work, timeout=timeout)
        made = work / "deck.pdf"
        if not made.is_file() or made.stat().st_size == 0:
            raise ValueError("تعذّر عرض الشرائح؛ نزّل الملف وافتحه في PowerPoint.")
        os.replace(made, pdf)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _thumbs(pdf: Path) -> list[str]:
    import pymupdf
    out = []
    with pymupdf.open(str(pdf)) as doc:
        for page in list(doc)[:MAX_PREVIEWS]:
            scale = THUMB_WIDTH / max(page.rect.width, 1)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            out.append("data:image/jpeg;base64," + base64.b64encode(pix.tobytes("jpeg", jpg_quality=78)).decode())
            pix = None
    tempfiles.release_mupdf()
    return out


def start(files: list, options: dict) -> dict:
    """Keep the uploaded template under a new token; return its slides (or layouts) as pictures and the
    default choice of cover, content and closing slide."""
    if len(files) != 1:
        raise AnalysisError("ارفع قالب العرض: ملف PowerPoint واحد.")
    name, src = files[0]
    suffix = Path(str(name)).suffix.lower()
    if suffix in (".ppt", ".pot"):
        raise AnalysisError("القالب بصيغة PowerPoint القديمة؛ افتحه في PowerPoint واحفظه بصيغة pptx ثم ارفعه.")
    if suffix not in (".pptx", ".potx", ".ppsx"):
        raise AnalysisError("قالب العرض يكون ملف PowerPoint بصيغة pptx أو potx.")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tempfiles.sweep(_cache())
    token = secrets.token_urlsafe(24)
    work = CACHE_DIR / f".in-{secrets.token_hex(8)}.part"
    tpl = _path(token, "tpl.pptx")
    try:
        if isinstance(src, Path):
            os.replace(src, work)
        else:
            tempfiles.write_atomic(work, bytes(src))
        _copy_template(work, tpl)
    finally:
        work.unlink(missing_ok=True)
    try:
        prs = _open(tpl)
        if len(prs.slides) > MAX_TEMPLATE_SLIDES:
            raise AnalysisError(f"القالب فيه {len(prs.slides)} شريحة، والحد {MAX_TEMPLATE_SLIDES}؛ احذف الشرائح الزائدة.")
        info = analyse(prs)
        _catalog(prs, info, _path(token, "cat.pptx"))
        _render(_path(token, "cat.pptx"), _path(token, "cat.pdf"))
        thumbs = _thumbs(_path(token, "cat.pdf"))
    except BaseException:
        for p in CACHE_DIR.glob(f"{token}.*"):
            p.unlink(missing_ok=True)
        raise
    finally:
        _path(token, "cat.pptx").unlink(missing_ok=True)
        _path(token, "cat.pdf").unlink(missing_ok=True)
    w, h = prs.slide_width, prs.slide_height
    meta = {"name": Path(str(name)).name[:200], "stem": stem(name), "info": info, "ratio": round(w / h, 4), "out": None}
    _save_meta(token, meta)
    log.info("template uploaded source=%s count=%d", info["source"], info["count"])
    choices = info["usable"][:MAX_PREVIEWS] if info["source"] == "layouts" else list(range(min(info["count"], MAX_PREVIEWS)))
    return {"token": token, "name": meta["name"], "source": info["source"], "count": info["count"],
            "choices": [{"index": i, "thumb": thumbs[k] if k < len(thumbs) else "", **info["items"][i]} for k, i in enumerate(choices)],
            "choice": info["choice"], "ratio": meta["ratio"], "warnings": _template_warnings(info)}


def _template_warnings(info: dict) -> list[str]:
    out = []
    c = info["choice"]
    item = info["items"][c["content"]]
    if not item["title"] or not item["body"]:
        out.append("شريحة المحتوى في القالب ليس فيها مكان واضح للعنوان والنص، فسيوضع النص في مكان تقريبي. "
                   "للنتيجة الأفضل اجعل في القالب شريحة فيها مربع للعنوان ومربع للنقاط.")
    return out


# ---------------------------------------------------------------- writing text in a shape, keeping its look

def _el(tag: str, **attrs):
    from lxml import etree
    e = etree.Element(tag)
    for k, v in attrs.items():
        e.set(k, str(v))
    return e


def _write(shape, lines: list[str], keep_bullets: bool, size: float | None = None, bullets: bool = False,
           center: bool | None = None) -> None:
    """The shape's text replaced by `lines` (one paragraph each), in the look of its first paragraph: the same
    paragraph and run properties, right to left. `size` (points) when the text must be smaller to fit."""
    tf = shape.text_frame
    txBody = tf._txBody
    paras = txBody.findall(A + "p")
    ref = next((p for p in paras if p.find(A + "r") is not None), paras[0] if paras else None)
    ppr = copy.deepcopy(ref.find(A + "pPr")) if ref is not None and ref.find(A + "pPr") is not None else None
    run = ref.find(A + "r") if ref is not None else None
    rpr = copy.deepcopy(run.find(A + "rPr")) if run is not None and run.find(A + "rPr") is not None else None
    if rpr is None and ref is not None and ref.find(A + "endParaRPr") is not None:
        rpr = copy.deepcopy(ref.find(A + "endParaRPr"))
        rpr.tag = A + "rPr"
    for p in paras:
        txBody.remove(p)
    for line in lines or [""]:
        p = _el(A + "p")
        pp = copy.deepcopy(ppr) if ppr is not None else _el(A + "pPr")
        rtl = bool(_ARABIC.search(line)) or not line
        if rtl:
            pp.set("rtl", "1")
            if pp.get("algn") in (None, "l", "just") and not center:
                pp.set("algn", "r")
        if center:
            pp.set("algn", "ctr")
        if not keep_bullets:
            for b in pp.findall(A + "buChar") + pp.findall(A + "buAutoNum"):
                pp.remove(b)
        if bullets and pp.find(A + "buChar") is None and pp.find(A + "buAutoNum") is None and pp.find(A + "buNone") is None:
            pp.set("marL", "342900")
            pp.set("indent", "-342900")
            pp.append(_el(A + "buChar", char="•"))
        p.append(pp)
        r = _el(A + "r")
        rp = copy.deepcopy(rpr) if rpr is not None else _el(A + "rPr")
        if rtl:
            rp.set("lang", "ar-SA")
            # the complex-script font follows the Latin one when the template set only that
            latin = rp.find(A + "latin")
            if latin is not None and rp.find(A + "cs") is None:
                cs = _el(A + "cs", typeface=latin.get("typeface"))
                ea = rp.find(A + "ea")
                (ea.addnext if ea is not None else latin.addnext)(cs)
        if size:
            rp.set("sz", str(int(round(size * 100))))
        for bad in ("err", "dirty"):
            rp.attrib.pop(bad, None)
        r.append(rp)
        t = _el(A + "t")
        t.text = line
        r.append(t)
        p.append(r)
        txBody.append(p)


def _base_size(shape, default: float) -> float:
    s = _font_size(shape)
    if s:
        return s
    # a placeholder: the size its layout or master gives the first level
    try:
        layout_ph = shape.part.slide_layout.placeholders.get(idx=shape.placeholder_format.idx) if shape.is_placeholder else None
        if layout_ph is not None:
            s = _font_size(layout_ph)
            if s:
                return s
            lst = layout_ph.text_frame._txBody.find(A + "lstStyle")
            d = lst.find(A + "lvl1pPr/" + A + "defRPr") if lst is not None else None
            if d is not None and d.get("sz"):
                return int(d.get("sz")) / 100
    except Exception:
        pass
    return default


def _fit(lines: list[str], width_emu: int, height_emu: int, size: float, floor: float, gap: float = 1.25) -> float | None:
    """A smaller size when the lines would overflow the box at `size` (rough: Arabic letters about half the size
    wide); None when they fit as they are."""
    w = max(width_emu / 12700 - 20, 40)
    h = max(height_emu / 12700 - 12, 20)
    s = size
    while s > floor:
        per_line = max(int(w / (s * 0.5)), 8)
        rows = sum(max(1, -(-len(ln) // per_line)) for ln in lines) or 1
        if rows * s * gap + (len(lines) - 1) * s * 0.35 <= h:
            break
        s -= 1
    return None if s >= size else max(s, floor)


# ---------------------------------------------------------------- copying a template slide

def _duplicate(prs, src):
    """A new slide at the end that copies `src`: its layout, background, shapes and the pictures they use. Charts,
    tables of embedded objects and media are left out."""
    new = prs.slides.add_slide(src.slide_layout)
    tree = new.shapes._spTree
    for sh in list(tree)[2:]:
        tree.remove(sh)
    mapping = {}
    for rid, rel in src.part.rels.items():
        if rel.reltype.endswith(("/slideLayout", "/notesSlide", "/chart", "/oleObject", "/package", "/video", "/audio",
                                 "/media", "/comments", "/tags")):
            continue
        if rel.is_external:
            mapping[rid] = new.part.relate_to(rel.target_ref, rel.reltype, is_external=True)
        else:
            mapping[rid] = new.part.relate_to(rel.target_part, rel.reltype)
    src_tree = src.shapes._spTree
    for el in list(src_tree)[2:]:
        if el.tag == P + "graphicFrame" and el.find(".//" + A + "graphicData") is not None and \
                el.find(".//" + A + "graphicData").get("uri", "").endswith(("/chart", "/ole", "/diagram")):
            continue
        tree.append(copy.deepcopy(el))
    bg = src._element.cSld.find(P + "bg")
    if bg is not None:
        new._element.cSld.insert(0, copy.deepcopy(bg))
    # the copied shapes refer to the pictures by the new relationship ids
    for e in new._element.iter():
        for attr in (R + "embed", R + "link", R + "id"):
            v = e.get(attr)
            if v is not None:
                if v in mapping:
                    e.set(attr, mapping[v])
                else:
                    e.attrib.pop(attr, None)
    return new


def _remove_slide(prs, slide) -> None:
    ids = prs.slides._sldIdLst
    for sid in list(ids):
        if prs.part.related_part(sid.rId) is slide.part:
            prs.part.drop_rel(sid.rId)
            ids.remove(sid)
            return


def _new_from(prs, info: dict, role: str, models: dict):
    if info["source"] == "slides":
        return _duplicate(prs, models[role])
    return prs.slides.add_slide(prs.slide_layouts[info["choice_used"][role]])


# ---------------------------------------------------------------- what the page sends

def _picture(data_url) -> bytes:
    from PIL import Image
    m = _DATA_URL.match(data_url) if isinstance(data_url, str) else None
    if not m:
        raise ValueError("صورة غير صالحة؛ استخدم صورة PNG أو JPG.")
    try:
        raw = base64.b64decode(re.sub(r"\s", "", m.group(2)), validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("صورة غير صالحة.")
    if len(raw) > IMAGE_MAX_BYTES:
        raise ValueError(f"صورة أكبر من {IMAGE_MAX_BYTES // 1048576} ميجابايت.")
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.width * im.height > 40_000_000:
                raise ValueError("أبعاد الصورة كبيرة جدًا.")
            im.load()
            alpha = im.mode in ("RGBA", "LA", "P") and "transparency" in im.info or im.mode in ("RGBA", "LA")
            im = im.convert("RGBA" if alpha else "RGB")
    except ValueError:
        raise
    except Exception:
        raise ValueError("تعذّرت قراءة الصورة.")
    if max(im.size) > IMAGE_MAX_SIDE:
        im.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE))
    buf = io.BytesIO()
    if im.mode == "RGBA":
        im.save(buf, "PNG", optimize=True)
    else:
        im.save(buf, "JPEG", quality=88, optimize=True)
    return buf.getvalue()


def parse(payload: dict) -> dict:
    payload = payload if isinstance(payload, dict) else {}
    slides_in = payload.get("slides")
    cover = payload.get("cover", True) is not False
    if not isinstance(slides_in, list):
        slides_in = []
    if not slides_in and not cover:
        raise AnalysisError("أضف شريحة واحدة على الأقل.")
    if len(slides_in) > MAX_SLIDES:
        raise AnalysisError(f"الحد {MAX_SLIDES} شريحة في العرض.")
    slides, images = [], 0
    for s in slides_in:
        if not isinstance(s, dict):
            continue
        kind = s.get("kind") if s.get("kind") in KINDS else "content"
        title = _clean(s.get("title"), MAX_TITLE)
        raw = s.get("points")
        if isinstance(raw, str):
            raw = raw.split("\n")
        points = [p for p in (_clean(x, MAX_POINT) for x in (raw if isinstance(raw, list) else [])) if p]
        if len(points) > MAX_POINTS:
            raise AnalysisError(f"الشريحة «{title[:40]}» فيها {len(points)} نقطة، والحد {MAX_POINTS}؛ وزّعها على شريحتين.")
        image = None
        if s.get("image"):
            images += 1
            if images > MAX_IMAGES:
                raise AnalysisError(f"الحد {MAX_IMAGES} صورة في العرض.")
            image = _picture(s.get("image"))
        if not (title or points or image):
            continue
        slides.append({"kind": kind, "title": title, "points": points if kind == "content" else points[:2],
                       "notes": _clean(s.get("notes"), MAX_NOTES, lines=True), "image": image})
    title = _clean(payload.get("title"), MAX_TITLE)
    if not slides and not (cover and title):
        raise AnalysisError("اكتب عنوان شريحة أو نقطة واحدة على الأقل.")
    sub = _clean(payload.get("subtitle"), 400, lines=True)
    return {"title": title, "subtitle": sub.split("\n") if sub else [], "cover": cover, "slides": slides}


def _choice(payload: dict, info: dict) -> dict:
    """The teacher's choice of model slides (or layouts), checked against the template."""
    raw = payload.get("choice") if isinstance(payload.get("choice"), dict) else {}
    allowed = range(info["count"]) if info["source"] == "slides" else info["usable"]
    out = dict(info["choice"])
    for role in ROLES:
        v = raw.get(role, out.get(role))
        if v is None and role == "closing":
            out[role] = None
        elif isinstance(v, int) and not isinstance(v, bool) and v in allowed:
            out[role] = v
    return out


# ---------------------------------------------------------------- the presentation

def _place_picture(slide, data: bytes, box: tuple[int, int, int, int]) -> None:
    from PIL import Image
    x, y, w, h = box
    with Image.open(io.BytesIO(data)) as im:
        iw, ih = im.size
    scale = min(w / iw, h / ih)
    pw, ph = int(iw * scale), int(ih * scale)
    slide.shapes.add_picture(io.BytesIO(data), x + (w - pw) // 2, y + (h - ph) // 2, pw, ph)


def _textbox_under(slide, prs, above, lines, size):
    """A text box for slides whose model has no place for the text: under the title, inside the margins."""
    from pptx.util import Emu
    w, h = prs.slide_width, prs.slide_height
    top = (above.top + above.height + int(h * 0.03)) if above is not None and above.top is not None else int(h * 0.22)
    box = slide.shapes.add_textbox(Emu(int(w * 0.07)), Emu(top), Emu(int(w * 0.86)), Emu(max(int(h * 0.9) - top, int(h * 0.2))))
    box.text_frame.word_wrap = True
    return box


def _fill(slide, prs, title: str, lines: list[str], image: bytes | None, notes: str, cover: bool, warnings: set) -> None:
    w, h = prs.slide_width, prs.slide_height
    roles = _roles(slide, w, h)
    t, b, pic = roles["title"], roles["body"], roles["picture"]
    if t is not None:
        size = _base_size(t, 44 if cover else 32)
        _write(t, [title], keep_bullets=False, size=_fit([title], t.width or w, t.height or h // 6, size, 18, 1.15))
    elif title:
        box = slide.shapes.add_textbox(int(w * 0.07), int(h * 0.06), int(w * 0.86), int(h * 0.16))
        box.text_frame.word_wrap = True
        _write(box, [title], keep_bullets=False, size=36 if cover else 30)
        t = box
        warnings.add("title")
    text_box = None
    if lines:
        target = b
        if target is None:
            target = _textbox_under(slide, prs, t, lines, 24)
            warnings.add("body")
        if image is not None and pic is None:
            # right to left: the text on the right, the picture on the left of the text's place
            x, y, bw, bh = target.left or 0, target.top or 0, target.width or w, target.height or h // 2
            # all four set: a placeholder that only inherited its place would otherwise get a top and height of 0
            target.left, target.top, target.width, target.height = int(x + bw * 0.42), int(y), int(bw * 0.58), int(bh)
            pic_box = (int(x), int(y), int(bw * 0.39), int(bh))
        else:
            pic_box = None
        size = _base_size(target, 28 if not cover else 22)
        is_ph = target.is_placeholder
        _write(target, lines, keep_bullets=is_ph or len(lines) > 1, bullets=(not is_ph and len(lines) > 1 and not cover),
               size=_fit(lines, target.width or w, target.height or h // 2, size, 12),
               center=None)
        text_box = target
    else:
        pic_box = None
        if b is not None and image is None and b._element.getparent() is not None:
            b._element.getparent().remove(b._element)  # the model's sample text does not stay
    if image is not None:
        if pic is not None:
            box = (pic.left, pic.top, pic.width, pic.height)
            pic._element.getparent().remove(pic._element)
        elif pic_box is not None:
            box = pic_box
        elif b is not None and text_box is None:
            box = (b.left or 0, b.top or 0, b.width or w, b.height or h // 2)
            if b._element.getparent() is not None:
                b._element.getparent().remove(b._element)
        else:
            top = (t.top + t.height) if t is not None and t.top is not None else int(h * 0.2)
            box = (int(w * 0.1), int(top + h * 0.03), int(w * 0.8), int(h * 0.92 - top - h * 0.03))
        _place_picture(slide, image, box)
    elif pic is not None and pic.is_placeholder:
        pic._element.getparent().remove(pic._element)
    # placeholders left empty would show «انقر لإضافة نص» while editing
    for sh in list(slide.placeholders):
        kind = _ph_type(sh)
        if kind in ("footer",):
            continue
        if sh.has_text_frame and not sh.text_frame.text.strip() and sh is not text_box:
            sh._element.getparent().remove(sh._element)
    if notes:
        slide.notes_slide.notes_text_frame.text = notes


def write(meta: dict, exam: dict, choice: dict, src: Path, dest: Path) -> dict:
    prs = _open(src)
    info = dict(meta["info"])
    info["choice_used"] = choice
    originals = list(prs.slides)
    models = {}
    if info["source"] == "slides":
        if not originals:
            raise ValueError(EXPIRED_MSG)
        models = {role: originals[i] for role, i in choice.items() if i is not None and i < len(originals)}
    warnings: set = set()
    made = 0
    deck_title = exam["title"] or (exam["slides"][0]["title"] if exam["slides"] else "")
    if exam["cover"]:
        s = _new_from(prs, info, "cover", models)
        _fill(s, prs, deck_title, exam["subtitle"], None, "", True, warnings)
        made += 1
    for sl in exam["slides"]:
        role = "cover" if sl["kind"] == "section" else "content"
        s = _new_from(prs, info, role, models)
        _fill(s, prs, sl["title"], sl["points"], sl["image"], sl["notes"], role == "cover", warnings)
        made += 1
    if choice.get("closing") is not None and "closing" in models:
        _duplicate(prs, models["closing"])
        made += 1
    for s in originals:
        _remove_slide(prs, s)
    tmp = dest.with_name(f".{dest.name}.{secrets.token_hex(4)}.part")
    prs.save(str(tmp))
    os.replace(tmp, dest)
    return {"slides": made, "images": sum(1 for s in exam["slides"] if s["image"]), "placed": sorted(warnings)}


def build(payload: dict) -> dict:
    payload = payload if isinstance(payload, dict) else {}
    token = payload.get("token")
    meta = _meta(token)
    deck = parse(payload)
    choice = _choice(payload, meta["info"])
    facts = write(meta, deck, choice, _path(token, "tpl.pptx"), _path(token, "out.pptx"))
    _path(token, "out.pdf").unlink(missing_ok=True)
    name = stem(deck["title"]) if deck["title"] else meta["stem"]
    meta["out"] = {"name": name, **facts}
    _save_meta(token, meta)
    log.info("deck built slides=%d images=%d", facts["slides"], facts["images"])
    return {"token": token, **_facts(meta)}


def _facts(meta: dict) -> dict:
    out = meta["out"]
    facts = [["الشرائح", str(out["slides"])]]
    if out["images"]:
        facts.append(["الصور", str(out["images"])])
    warnings = []
    if "title" in out["placed"] or "body" in out["placed"]:
        warnings.append("بعض شرائح القالب ليس فيها مكان واضح للعنوان أو النص، فوُضع في مكان تقريبي؛ راجع الشرائح.")
    return {"name": out["name"], "facts": facts, "warnings": warnings}


def _built(payload) -> tuple[str, dict]:
    payload = payload if isinstance(payload, dict) else {}
    token = payload.get("token")
    meta = _meta(token)
    if not meta.get("out") or not _path(token, "out.pptx").is_file():
        raise ValueError("جهّز العرض أولًا.")
    return token, meta


def pdf(token: str) -> Path:
    out = _path(token, "out.pdf")
    if not out.is_file():
        _render(_path(token, "out.pptx"), out, timeout=150)
    return out


def output(payload: dict, fmt: str) -> tuple[Path, str, str, dict]:
    token, meta = _built(payload)
    info = _facts(meta)
    summary = {"facts": info["facts"], "warnings": info["warnings"]}
    if fmt == "pptx":
        return _path(token, "out.pptx"), f"{info['name']}.pptx", PPTX_MEDIA, summary
    if fmt == "pdf":
        return pdf(token), f"{info['name']}.pdf", "application/pdf", summary
    raise ValueError("صيغة غير مدعومة؛ التنزيل بصيغة PowerPoint أو PDF.")
