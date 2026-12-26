"""قوالب الشهادات: twelve ready designs drawn with reportlab, ready texts per occasion, the teacher's own background
picture with the name and text placed where they want, and templates kept by name (tool data "certificate_kit")."""
import io
import math
import re
import secrets

import branding
import uploads
from branding import INK, MUTED, Identity, ar

DESIGNS = {  # id: (name, primary, accent, paper)
    "classic": ("كلاسيكي", "164E3B", "B8892B", "FBF8F1"),
    "islamic": ("زخرفة إسلامية", "0F5C4D", "C9A227", "FAF7EE"),
    "modern": ("عصري", "1F3A5F", "E39B3B", "FFFFFF"),
    "kids": ("للصغار ملوّن", "2D7DD2", "F4B400", "FFFDF5"),
    "gold": ("ذهبي فاخر", "7A5A12", "C9A227", "FFFBF0"),
    "minimal": ("بسيط", "222222", "B4533A", "FFFFFF"),
    "seal": ("ختم وشريط", "7A1F2B", "C9A227", "FCF8F2"),
    "waves": ("أمواج", "0F6B6F", "7FC8C1", "FFFFFF"),
    "geometric": ("مثلثات هندسية", "4B2E83", "E0B04A", "FFFFFF"),
    "arch": ("قوس ومحراب", "164E3B", "A8721F", "F8F4EA"),
    "laurel": ("إكليل الغار", "2F5D34", "B8892B", "FBFAF4"),
    "sash": ("وشاح جانبي", "B4533A", "2D5F8B", "FFFFFF"),
}
COLORS = {  # a colour the teacher may put on any design: (primary, accent)
    "green": ("أخضر", "164E3B", "B8892B"), "navy": ("كحلي", "1F3A5F", "C9A227"), "maroon": ("عنابي", "7A1F2B", "C9A227"),
    "purple": ("بنفسجي", "4B2E83", "E0B04A"), "teal": ("فيروزي", "0F6B6F", "E39B3B"), "brown": ("بني", "6B4423", "C9A227"),
    "blue": ("أزرق", "2D7DD2", "F4B400"), "pink": ("وردي", "B03A6E", "F2B134"), "black": ("أسود", "222222", "B8892B"),
}
OCCASIONS = [  # id, label, title, text for a boy, text for a girl
    ("thanks", "شكر وتقدير", "شهادة شكر وتقدير",
     "يسرّنا أن نقدّم هذه الشهادة للطالب {الاسم} في {الصف}، تقديرًا لتميّزه وجهوده المبذولة، متمنّين له دوام التفوّق والنجاح.",
     "يسرّنا أن نقدّم هذه الشهادة للطالبة {الاسم} في {الصف}، تقديرًا لتميّزها وجهودها المبذولة، متمنّين لها دوام التفوّق والنجاح."),
    ("excellence", "تفوّق دراسي", "شهادة تفوّق",
     "تُمنح هذه الشهادة للطالب {الاسم} في {الصف}، لتفوّقه الدراسي وحصوله على أعلى الدرجات، سائلين الله له مزيدًا من النجاح.",
     "تُمنح هذه الشهادة للطالبة {الاسم} في {الصف}، لتفوّقها الدراسي وحصولها على أعلى الدرجات، سائلين الله لها مزيدًا من النجاح."),
    ("attendance", "حضور مثالي", "شهادة الانضباط والحضور المثالي",
     "تقديرًا لانضباط الطالب {الاسم} في {الصف} وحرصه على الحضور المبكر وعدم الغياب، نقدّم له هذه الشهادة.",
     "تقديرًا لانضباط الطالبة {الاسم} في {الصف} وحرصها على الحضور المبكر وعدم الغياب، نقدّم لها هذه الشهادة."),
    ("behaviour", "سلوك متميّز", "شهادة السلوك المتميّز",
     "يسرّنا أن نشكر الطالب {الاسم} في {الصف} على حسن خلقه وسلوكه المتميّز وتعاونه مع زملائه ومعلّميه.",
     "يسرّنا أن نشكر الطالبة {الاسم} في {الصف} على حسن خلقها وسلوكها المتميّز وتعاونها مع زميلاتها ومعلّماتها."),
    ("participation", "مشاركة فاعلة", "شهادة مشاركة",
     "تُمنح هذه الشهادة للطالب {الاسم} في {الصف}، تقديرًا لمشاركته الفاعلة وحماسه داخل الصف وخارجه.",
     "تُمنح هذه الشهادة للطالبة {الاسم} في {الصف}، تقديرًا لمشاركتها الفاعلة وحماسها داخل الصف وخارجه."),
    ("quran", "حفظ القرآن", "شهادة حفظ القرآن الكريم",
     "يسرّنا أن نهنّئ الطالب {الاسم} في {الصف} على إتمامه حفظ ما قُرّر من كتاب الله، جعله الله من أهل القرآن.",
     "يسرّنا أن نهنّئ الطالبة {الاسم} في {الصف} على إتمامها حفظ ما قُرّر من كتاب الله، جعلها الله من أهل القرآن."),
    ("progress", "تحسّن ملحوظ", "شهادة التحسّن والتقدّم",
     "تقديرًا لما أظهره الطالب {الاسم} في {الصف} من تحسّن ملحوظ واجتهاد مستمر، نقدّم له هذه الشهادة تشجيعًا له.",
     "تقديرًا لما أظهرته الطالبة {الاسم} في {الصف} من تحسّن ملحوظ واجتهاد مستمر، نقدّم لها هذه الشهادة تشجيعًا لها."),
    ("project", "إنجاز مشروع", "شهادة إنجاز",
     "تُمنح هذه الشهادة للطالب {الاسم} في {الصف}، لإنجازه المتميّز للمشروع وإبداعه في عرضه.",
     "تُمنح هذه الشهادة للطالبة {الاسم} في {الصف}، لإنجازها المتميّز للمشروع وإبداعها في عرضه."),
    ("reading", "القراءة", "شهادة القارئ المتميّز",
     "تقديرًا لحب الطالب {الاسم} في {الصف} للقراءة وإتمامه عددًا من الكتب، نقدّم له هذه الشهادة.",
     "تقديرًا لحب الطالبة {الاسم} في {الصف} للقراءة وإتمامها عددًا من الكتب، نقدّم لها هذه الشهادة."),
    ("ideal", "الطالب المثالي", "شهادة الطالب المثالي",
     "يسرّنا أن نمنح الطالب {الاسم} في {الصف} لقب الطالب المثالي، لتميّزه علمًا وخلقًا وانضباطًا.",
     "يسرّنا أن نمنح الطالبة {الاسم} في {الصف} لقب الطالبة المثالية، لتميّزها علمًا وخلقًا وانضباطًا."),
    ("activity", "نشاط", "شهادة شكر على المشاركة في النشاط",
     "نشكر الطالب {الاسم} في {الصف} على مشاركته المتميّزة في النشاط، وما بذله من جهد وتعاون.",
     "نشكر الطالبة {الاسم} في {الصف} على مشاركتها المتميّزة في النشاط، وما بذلته من جهد وتعاون."),
    ("graduation", "تخرّج", "شهادة تهنئة بالتخرّج",
     "نبارك للطالب {الاسم} إتمامه {الصف} بنجاح، متمنّين له مستقبلًا مشرقًا ومزيدًا من التفوّق.",
     "نبارك للطالبة {الاسم} إتمامها {الصف} بنجاح، متمنّين لها مستقبلًا مشرقًا ومزيدًا من التفوّق."),
]
TOOL_ID = "certificate_kit"
MAX_TEMPLATES = 20
MAX_BACKGROUNDS = 8
MAX_BG_BYTES = 8 * 1024 * 1024
BG_DIR = uploads.STORAGE_DIR / "certificates"
TEXT_COLORS = {"dark": "2A2723", "white": "FFFFFF", "primary": None}
_HEX = re.compile(r"^[0-9a-f]{10}$")


class CertError(ValueError):
    pass


def _text(v, n):
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f<>]", "", str(v or ""))).strip()[:n]


def _num(v, lo, hi, default):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def clean_style(d) -> dict:
    """The look of a certificate: design (or «custom» with a background), colour, and for a background where the parts go."""
    d = d if isinstance(d, dict) else {}
    design = d.get("design") if d.get("design") in DESIGNS or d.get("design") == "custom" else "classic"
    color = d.get("color") if d.get("color") in COLORS or d.get("color") in ("design", "logo") else "design"
    out = {"design": design, "color": color}
    if design == "custom":
        bg = str(d.get("background") or "")
        out["background"] = bg if _HEX.match(bg) else ""
        out["title_on"] = bool(d.get("title_on", True))
        out["title_y"] = _num(d.get("title_y"), 5, 95, 22)
        out["name_y"] = _num(d.get("name_y"), 5, 95, 45)
        out["body_y"] = _num(d.get("body_y"), 5, 95, 60)
        out["foot_y"] = _num(d.get("foot_y"), 5, 98, 85)
        out["ink"] = d.get("ink") if d.get("ink") in TEXT_COLORS else "dark"
        out["logo_on"] = bool(d.get("logo_on", False))
    return out


# ---------------------------------------------------------------- the teacher's kit: templates and backgrounds

def kit(data) -> dict:
    data = data if isinstance(data, dict) else {}
    bgs = [b for b in data.get("backgrounds") or [] if isinstance(b, dict) and _HEX.match(str(b.get("id", "")))][:MAX_BACKGROUNDS]
    tps = []
    for t in data.get("templates") or []:
        if not isinstance(t, dict) or not _HEX.match(str(t.get("id", ""))):
            continue
        tps.append(clean_template(t, t["id"]))
    return {"templates": tps[:MAX_TEMPLATES], "backgrounds": [{"id": b["id"], "name": _text(b.get("name"), 60) or "خلفية"} for b in bgs]}


def clean_template(t, tid=None) -> dict:
    t = t if isinstance(t, dict) else {}
    name = _text(t.get("name"), 60)
    if not name:
        raise CertError("اكتب اسمًا للقالب.")
    return {"id": tid or secrets.token_hex(5), "name": name, "style": clean_style(t.get("style")),
            "title": _text(t.get("title"), 80), "body": str(t.get("body") or "")[:600].strip(),
            "role": _text(t.get("role"), 60), "signer": _text(t.get("signer"), 80), "gender": "f" if t.get("gender") == "f" else "m"}


def _bg_path(uid: int, bid: str):
    return BG_DIR / f"u{int(uid)}_{bid}.jpg"


def save_background(uid: int, data: bytes) -> str:
    if not data:
        raise CertError("الملف فارغ.")
    if len(data) > MAX_BG_BYTES:
        raise CertError("حجم الصورة يتجاوز 8 ميجابايت.")
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            probe.verify()
        if fmt not in ("PNG", "JPEG"):
            raise CertError("استخدم صورة PNG أو JPG.")
        img = Image.open(io.BytesIO(data))
        img.load()
    except CertError:
        raise
    except Exception:
        raise CertError("الصورة غير صالحة أو تالفة.")
    if img.width < img.height:
        img = img.rotate(90, expand=True)  # certificates are landscape
    img = img.convert("RGB")
    img.thumbnail((3508, 2480))
    bid = secrets.token_hex(5)
    BG_DIR.mkdir(parents=True, exist_ok=True)
    img.save(_bg_path(uid, bid), "JPEG", quality=88)
    return bid


def delete_background(uid: int, bid: str) -> None:
    if _HEX.match(bid or ""):
        try:
            _bg_path(uid, bid).unlink()
        except OSError:
            pass


def remove_user(uid: int) -> None:
    for p in BG_DIR.glob(f"u{int(uid)}_*.jpg") if BG_DIR.exists() else []:
        try:
            p.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------- drawing

def _colors(style: dict, ident: Identity) -> tuple[str, str, str]:
    _, primary, accent, paper = DESIGNS.get(style["design"], DESIGNS["classic"])
    if style["color"] in COLORS:
        _, primary, accent = COLORS[style["color"]]
    elif style["color"] == "logo" and ident.palette.from_logo:
        primary, accent = ident.palette.primary, ident.palette.secondary
    return primary, accent, paper


def _star(c, cx, cy, r, points=8, inner=0.55):
    p = c.beginPath()
    for i in range(points * 2):
        a = math.pi / points * i - math.pi / 2
        rr = r if i % 2 == 0 else r * inner
        x, y = cx + rr * math.cos(a), cy + rr * math.sin(a)
        p.moveTo(x, y) if i == 0 else p.lineTo(x, y)
    p.close()
    return p


def _decor(c, design, W, H, P, A, hx, mm):
    """The frame and ornaments of a design. Returns the text area's side margin (from each edge)."""
    if design == "classic":
        c.setStrokeColor(hx(P)); c.setLineWidth(5); c.rect(10 * mm, 10 * mm, W - 20 * mm, H - 20 * mm)
        c.setStrokeColor(hx(A)); c.setLineWidth(1.2); c.rect(14 * mm, 14 * mm, W - 28 * mm, H - 28 * mm)
        s = 9 * mm
        for x, y in [(10 * mm, H - 10 * mm - s), (W - 10 * mm - s, H - 10 * mm - s), (W - 10 * mm - s, 10 * mm), (10 * mm, 10 * mm)]:
            c.setFillColor(hx(P)); c.rect(x, y, s, s, stroke=0, fill=1)
        return 45 * mm
    if design == "islamic":
        c.setFillColor(hx(P)); c.rect(8 * mm, 8 * mm, W - 16 * mm, H - 16 * mm, stroke=0, fill=1)
        c.setFillColor(hx("FAF7EE")); c.rect(20 * mm, 20 * mm, W - 40 * mm, H - 40 * mm, stroke=0, fill=1)
        c.setStrokeColor(hx(A)); c.setLineWidth(0.8)
        step = 12 * mm
        n = int((W - 16 * mm) / step)
        for i in range(n + 1):
            x = 8 * mm + (W - 16 * mm) * i / n
            for y in (14 * mm, H - 14 * mm):
                c.drawPath(_star(c, x, y, 4.2 * mm), stroke=1, fill=0)
        m = int((H - 40 * mm) / step)
        for i in range(m + 1):
            y = 20 * mm + (H - 40 * mm) * i / m
            for x in (14 * mm, W - 14 * mm):
                c.drawPath(_star(c, x, y, 4.2 * mm), stroke=1, fill=0)
        c.setStrokeColor(hx(A)); c.setLineWidth(1.4); c.rect(24 * mm, 24 * mm, W - 48 * mm, H - 48 * mm)
        for x, y in [(24 * mm, 24 * mm), (W - 24 * mm, 24 * mm), (24 * mm, H - 24 * mm), (W - 24 * mm, H - 24 * mm)]:
            c.setFillColor(hx(A)); c.drawPath(_star(c, x, y, 7 * mm), stroke=0, fill=1)
            c.setFillColor(hx(P)); c.drawPath(_star(c, x, y, 3.5 * mm), stroke=0, fill=1)
        return 50 * mm
    if design == "modern":
        c.setFillColor(hx(P))
        p = c.beginPath(); p.moveTo(0, H); p.lineTo(95 * mm, H); p.lineTo(0, H - 70 * mm); p.close(); c.drawPath(p, stroke=0, fill=1)
        p = c.beginPath(); p.moveTo(W, 0); p.lineTo(W - 95 * mm, 0); p.lineTo(W, 70 * mm); p.close(); c.drawPath(p, stroke=0, fill=1)
        c.setFillColor(hx(A))
        p = c.beginPath(); p.moveTo(0, H - 78 * mm); p.lineTo(0, H - 90 * mm); p.lineTo(110 * mm, H); p.lineTo(103 * mm, H); p.close(); c.drawPath(p, stroke=0, fill=1)
        p = c.beginPath(); p.moveTo(W, 78 * mm); p.lineTo(W, 90 * mm); p.lineTo(W - 110 * mm, 0); p.lineTo(W - 103 * mm, 0); p.close(); c.drawPath(p, stroke=0, fill=1)
        return 45 * mm
    if design == "kids":
        tones = [P, A, "E4572E", "29A36A", "9B5DE5"]
        c.setStrokeColor(hx(P)); c.setLineWidth(3); c.setDash(8, 5)
        c.roundRect(12 * mm, 12 * mm, W - 24 * mm, H - 24 * mm, 14 * mm); c.setDash()
        import random
        rnd = random.Random(7)
        for i in range(26):
            side = i % 4
            x = rnd.uniform(6, W / mm - 6) * mm if side < 2 else (rnd.uniform(4, 11) if side == 2 else W / mm - rnd.uniform(4, 11)) * mm
            y = (rnd.uniform(3, 10) if side == 0 else H / mm - rnd.uniform(3, 10)) * mm if side < 2 else rnd.uniform(15, H / mm - 15) * mm
            c.setFillColor(hx(tones[i % len(tones)]))
            if i % 3 == 0:
                c.drawPath(_star(c, x, y, rnd.uniform(3, 5.5) * mm, 5, 0.45), stroke=0, fill=1)
            else:
                c.circle(x, y, rnd.uniform(1.6, 3.4) * mm, stroke=0, fill=1)
        for k, (x, col) in enumerate([(34 * mm, "E4572E"), (46 * mm, A), (W - 46 * mm, "29A36A"), (W - 34 * mm, "9B5DE5")]):  # balloons
            y = H - 46 * mm - (k % 2) * 8 * mm
            c.setStrokeColor(hx("8A8A8A")); c.setLineWidth(0.6); c.line(x, y - 9 * mm, x + (2 if k % 2 else -2) * mm, y - 30 * mm)
            c.setFillColor(hx(col)); c.ellipse(x - 6 * mm, y - 9 * mm, x + 6 * mm, y + 7 * mm, stroke=0, fill=1)
        return 60 * mm
    if design == "gold":
        for i, w in enumerate((3.2, 0.7, 0.7, 1.6)):
            o = (9 + i * 2.4) * mm
            c.setStrokeColor(hx(A if i != 3 else P)); c.setLineWidth(w); c.rect(o, o, W - 2 * o, H - 2 * o)
        L = 34 * mm
        for sx, sy in [(1, 1), (-1, 1), (1, -1), (-1, -1)]:
            x0 = 22 * mm if sx > 0 else W - 22 * mm
            y0 = 22 * mm if sy > 0 else H - 22 * mm
            c.setStrokeColor(hx(A)); c.setLineWidth(2.2)
            c.line(x0, y0, x0 + sx * L, y0); c.line(x0, y0, x0, y0 + sy * L)
            c.setFillColor(hx(A)); c.circle(x0 + sx * 5 * mm, y0 + sy * 5 * mm, 2.4 * mm, stroke=0, fill=1)
            c.circle(x0 + sx * L, y0, 1.3 * mm, stroke=0, fill=1); c.circle(x0, y0 + sy * L, 1.3 * mm, stroke=0, fill=1)
        return 48 * mm
    if design == "minimal":
        c.setStrokeColor(hx(P)); c.setLineWidth(0.8); c.rect(16 * mm, 16 * mm, W - 32 * mm, H - 32 * mm)
        c.setFillColor(hx(A)); c.rect(W / 2 - 15 * mm, H - 16 * mm - 1.5 * mm, 30 * mm, 3 * mm, stroke=0, fill=1)
        return 48 * mm
    if design == "seal":
        c.setStrokeColor(hx(P)); c.setLineWidth(2.5); c.rect(11 * mm, 11 * mm, W - 22 * mm, H - 22 * mm)
        c.setStrokeColor(hx(A)); c.setLineWidth(0.8); c.rect(14 * mm, 14 * mm, W - 28 * mm, H - 28 * mm)
        cx, cy = W / 2, 30 * mm
        c.setFillColor(hx(P))
        for dx in (-1, 1):
            p = c.beginPath(); p.moveTo(cx + dx * 3 * mm, cy); p.lineTo(cx + dx * 14 * mm, cy - 24 * mm); p.lineTo(cx + dx * 8 * mm, cy - 20 * mm)
            p.lineTo(cx + dx * 5 * mm, cy - 26 * mm); p.lineTo(cx - dx * 2 * mm, cy); p.close(); c.drawPath(p, stroke=0, fill=1)
        c.setFillColor(hx(A)); c.drawPath(_star(c, cx, cy, 15 * mm, 24, 0.86), stroke=0, fill=1)
        c.setFillColor(hx(P)); c.circle(cx, cy, 10 * mm, stroke=0, fill=1)
        c.setFillColor(hx(A)); c.drawPath(_star(c, cx, cy, 5.5 * mm, 5, 0.45), stroke=0, fill=1)
        c.setFillColor(hx(P))
        c.rect(0, H - 34 * mm, 26 * mm, 9 * mm, stroke=0, fill=1); c.rect(W - 26 * mm, H - 34 * mm, 26 * mm, 9 * mm, stroke=0, fill=1)
        return 48 * mm
    if design == "waves":
        for k, (col, off) in enumerate([(A, 0), (P, 6)]):
            c.setFillColor(hx(col))
            p = c.beginPath(); p.moveTo(0, H); p.lineTo(0, H - (36 - off) * mm)
            p.curveTo(W * 0.3, H - (12 - off) * mm, W * 0.6, H - (52 - off) * mm, W, H - (22 - off) * mm); p.lineTo(W, H); p.close()
            c.drawPath(p, stroke=0, fill=1)
            p = c.beginPath(); p.moveTo(0, 0); p.lineTo(0, (22 - off) * mm)
            p.curveTo(W * 0.4, (52 - off) * mm, W * 0.7, (12 - off) * mm, W, (36 - off) * mm); p.lineTo(W, 0); p.close()
            c.drawPath(p, stroke=0, fill=1)
        return 45 * mm
    if design == "geometric":
        s = 13 * mm
        for corner in range(4):
            fx = corner in (1, 2); fy = corner in (2, 3)
            for i in range(4):
                for j in range(4 - i):
                    x = (W - (i + 1) * s) if fx else i * s
                    y = (j * s) if fy else (H - (j + 1) * s)
                    c.setFillColor(hx(P if (i + j) % 2 == 0 else A))
                    p = c.beginPath()
                    if (i + j) % 2 == 0:
                        p.moveTo(x, y); p.lineTo(x + s, y); p.lineTo(x + (s if fx else 0), y + s)
                    else:
                        p.moveTo(x, y + s); p.lineTo(x + s, y + s); p.lineTo(x + (0 if fx else s), y)
                    p.close(); c.drawPath(p, stroke=0, fill=1)
        c.setStrokeColor(hx(P)); c.setLineWidth(0.8); c.rect(18 * mm, 18 * mm, W - 36 * mm, H - 36 * mm)
        return 55 * mm
    if design == "arch":
        c.setFillColor(hx(P)); c.rect(0, 0, W, H, stroke=0, fill=1)
        x0, x1, y0, top = 26 * mm, W - 26 * mm, 12 * mm, H - 12 * mm
        p = c.beginPath(); p.moveTo(x0, y0); p.lineTo(x0, top - 62 * mm)
        p.curveTo(x0, top - 20 * mm, W / 2 - 30 * mm, top - 8 * mm, W / 2, top)
        p.curveTo(W / 2 + 30 * mm, top - 8 * mm, x1, top - 20 * mm, x1, top - 62 * mm); p.lineTo(x1, y0); p.close()
        c.setFillColor(hx("F8F4EA")); c.drawPath(p, stroke=0, fill=1)
        c.setStrokeColor(hx(A)); c.setLineWidth(2); c.drawPath(p, stroke=1, fill=0)
        c.setFillColor(hx(A))
        for x in (13 * mm, W - 13 * mm):
            for y in range(int(20), int(H / mm - 15), 18):
                c.drawPath(_star(c, x, y * mm, 3.6 * mm), stroke=0, fill=1)
        return 50 * mm
    if design == "laurel":
        c.setStrokeColor(hx(A)); c.setLineWidth(1.2); c.setDash(1, 3); c.rect(12 * mm, 12 * mm, W - 24 * mm, H - 24 * mm); c.setDash()
        c.setStrokeColor(hx(P)); c.setLineWidth(1.8); c.rect(16 * mm, 16 * mm, W - 32 * mm, H - 32 * mm)
        cx, cy, r = W / 2, 34 * mm, 15 * mm  # a wreath of two branches around a star, between the signatures
        for side in (-1, 1):
            for k in range(8):
                t = math.radians(-75 + k * 19)
                x, y = cx + side * r * math.cos(t), cy + r * math.sin(t)
                c.saveState(); c.translate(x, y); c.rotate(side * -math.degrees(t) + (0 if side > 0 else 0) - side * 25)
                c.setFillColor(hx(P if k % 2 else A)); c.ellipse(-1.8 * mm, -4.8 * mm, 1.8 * mm, 4.8 * mm, stroke=0, fill=1)
                c.restoreState()
        c.setFillColor(hx(A)); c.drawPath(_star(c, cx, cy, 6 * mm, 5, 0.45), stroke=0, fill=1)
        c.setFillColor(hx(A)); c.drawPath(_star(c, W / 2, H - 24 * mm, 5 * mm, 5, 0.45), stroke=0, fill=1)
        return 48 * mm
    if design == "sash":
        c.setFillColor(hx(P)); c.rect(W - 44 * mm, 0, 44 * mm, H, stroke=0, fill=1)
        c.setFillColor(hx(A)); c.rect(W - 50 * mm, 0, 4 * mm, H, stroke=0, fill=1)
        c.setStrokeColor(hx("FFFFFF")); c.setLineWidth(0.6)
        for y in range(0, int(H / mm), 9):
            c.line(W - 44 * mm, y * mm, W, (y + 12) * mm)
        c.setFillColor(hx("FFFFFF")); c.drawPath(_star(c, W - 22 * mm, H / 2, 11 * mm, 8, 0.6), stroke=0, fill=1)
        c.setFillColor(hx(P)); c.circle(W - 22 * mm, H / 2, 5 * mm, stroke=0, fill=1)
        c.setStrokeColor(hx(P)); c.setLineWidth(0.8); c.rect(12 * mm, 12 * mm, W - 74 * mm, H - 24 * mm)
        return 52 * mm
    return 45 * mm


def render(ident: Identity, grade: str, names: list[str], title: str, body: str, signer: str, role: str, when: str,
           style: dict, uid: int | None = None) -> bytes:
    """One landscape A4 page per student in the chosen design (or on the teacher's own background)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    if not names:
        raise CertError("اختر طالبًا واحدًا على الأقل.")
    style = clean_style(style)
    import terms
    title, body, role = terms.apply(title), terms.apply(body), terms.apply(role or "")
    branding.register_fonts()
    W, H = landscape(A4)
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=(W, H))
    c.setTitle(f"{title} — {grade}")
    c.setAuthor(ident.author or ident.organization or branding.PLATFORM)
    c.setCreator(branding.PLATFORM)
    P, A, paper = _colors(style, ident)
    hx = lambda h: colors.HexColor("#" + h)
    logo = None
    if ident.logo:
        from reportlab.lib.utils import ImageReader
        lb, lw, lh = branding.logo_image(ident.logo, 260, 600)
        logo = (ImageReader(lb), lw, lh)
    custom = style["design"] == "custom"
    bg = None
    if custom:
        path = _bg_path(uid, style["background"]) if uid and style.get("background") else None
        if not path or not path.exists():
            raise CertError("ارفع صورة خلفية الشهادة أولًا.")
        from reportlab.lib.utils import ImageReader
        bg = ImageReader(str(path))
    ink = (TEXT_COLORS[style["ink"]] or P) if custom else INK
    soft = ink if custom else MUTED
    body_ink = ink if custom else "3A3631"
    for name in names:
        if custom:
            c.drawImage(bg, 0, 0, W, H)
            margin = 40 * mm
            yt = H * (1 - style["title_y"] / 100)
            yn = H * (1 - style["name_y"] / 100)
            yb = H * (1 - style["body_y"] / 100)
            yf = H * (1 - style["foot_y"] / 100)
            if style.get("logo_on") and logo:
                reader, w, h = logo
                sc = min(20 * mm / h, 50 * mm / w)
                c.drawImage(reader, (W - w * sc) / 2, min(H - 8 * mm - h * sc, yt + 14 * mm), w * sc, h * sc, mask="auto")
            if style["title_on"]:
                c.setFont("Amiri-Bold", 36); c.setFillColor(hx(P if style["ink"] == "dark" else ink)); c.drawCentredString(W / 2, yt, ar(title))
            c.setFont("Amiri-Bold", 34); c.setFillColor(hx(ink)); c.drawCentredString(W / 2, yn, ar(name))
            y = yb
        else:
            c.setFillColor(hx(paper)); c.rect(0, 0, W, H, stroke=0, fill=1)
            margin = _decor(c, style["design"], W, H, P, A, hx, mm)
            cx_shift = -24 * mm if style["design"] == "sash" else 0
            top = H - 26 * mm - (8 * mm if style["design"] in ("islamic", "arch", "geometric") else 12 * mm if style["design"] == "waves" else 0)
            c.saveState(); c.translate(cx_shift, 0)
            if logo:
                reader, w, h = logo
                sc = min(22 * mm / h, 55 * mm / w)
                c.drawImage(reader, (W - w * sc) / 2, top - h * sc, w * sc, h * sc, mask="auto")
                top -= h * sc + 3 * mm
            if ident.organization:
                c.setFont("Amiri", 13); c.setFillColor(hx(MUTED)); c.drawCentredString(W / 2, top - 4 * mm, ar(ident.organization))
                top -= 10 * mm
            c.setFont("Amiri-Bold", 36 if style["design"] != "kids" else 38); c.setFillColor(hx(P))
            c.drawCentredString(W / 2, top - 15 * mm, ar(title))
            c.setStrokeColor(hx(A)); c.setLineWidth(1.5); c.line(W / 2 - 40 * mm, top - 20 * mm, W / 2 + 40 * mm, top - 20 * mm)
            c.setFont("Amiri", 15); c.setFillColor(hx(MUTED)); c.drawCentredString(W / 2, top - 33 * mm, ar("تُمنح إلى"))
            c.setFont("Amiri-Bold", 32); c.setFillColor(hx(INK)); c.drawCentredString(W / 2, top - 48 * mm, ar(name))
            y = top - 66 * mm
            yf = 34 * mm
        filled = body.replace("{الاسم}", name).replace("{الصف}", grade).replace("{الدورة}", grade).replace("{الشعبة}", grade).replace("{البرنامج}", grade)
        size = 18
        lines = branding.wrap(filled, "Amiri", size, W - 2 * margin).split("\n")
        c.setFont("Amiri", size); c.setFillColor(hx(body_ink))
        for line in lines[:5]:
            c.drawCentredString(W / 2, y, line)
            y -= 10 * mm
        c.setFont("Amiri", 13)
        left, right = (66 * mm, W - 66 * mm)
        if when:
            c.setFillColor(hx(soft)); c.drawCentredString(right, yf + 8 * mm, ar("التاريخ"))
            c.setFillColor(hx(ink if custom else INK)); c.drawCentredString(right, yf, ar(when))
        if signer or role:
            c.setFillColor(hx(soft)); c.drawCentredString(left, yf + 8 * mm, ar(role or terms.apply("المعلم")))
            c.setFillColor(hx(ink if custom else INK)); c.drawCentredString(left, yf, ar(signer))
            c.setStrokeColor(hx(branding.GRID)); c.line(left - 25 * mm, yf - 4 * mm, left + 25 * mm, yf - 4 * mm)
        if not custom:
            c.restoreState()
        c.showPage()
    c.save()
    return buf.getvalue()


def thumbs(ident: Identity) -> dict[str, str]:
    """A small picture of each design, for the picker (made once per palette)."""
    from classes import preview_pages
    out = {}
    for d in DESIGNS:
        pdf = render(ident, "الصف", ["اسم الطالب"], "شهادة شكر وتقدير", OCCASIONS[0][3], "", "", "", {"design": d})
        out[d] = preview_pages(pdf, 300)[0]
    return out
