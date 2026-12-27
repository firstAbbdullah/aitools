"""«بدون خلفية»: the plain background around a logo is removed on the server; a photo is refused."""
import io

from PIL import Image, ImageDraw

from conftest import browser


def _logo(fmt="PNG", bg=(255, 255, 255)):
    im = Image.new("RGB", (400, 240), bg)
    d = ImageDraw.Draw(im)
    d.ellipse((120, 30, 280, 190), fill=(20, 90, 60))
    d.ellipse((170, 80, 230, 140), fill=bg)  # a hole of the background colour inside the logo: stays
    buf = io.BytesIO()
    im.save(buf, fmt)
    return buf.getvalue()


def _post(data, name="logo.png"):
    c = browser()
    return c.post("/api/logo/remove-background", files={"file": (name, data, "image/png")})


def test_plain_background_becomes_transparent():
    for fmt, bg in (("PNG", (255, 255, 255)), ("JPEG", (246, 240, 226))):
        r = _post(_logo(fmt, bg), "logo." + fmt.lower())
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        out = Image.open(io.BytesIO(r.content))
        a = out.getchannel("A")
        w, h = out.size
        assert a.getpixel((0, 0)) == 0                # the background is gone
        assert a.getpixel((w // 2, h // 2 - 55)) == 255  # the ring stays
        assert a.getpixel((w // 2, h // 2)) == 255     # and so does the hole inside it
        assert w < 400 and h < 240                    # the empty margin is trimmed


def test_what_cannot_be_cleared_is_refused():
    noise = io.BytesIO()
    Image.effect_noise((300, 200), 90).convert("RGB").save(noise, "PNG")
    clear = io.BytesIO()
    Image.new("RGBA", (100, 100), (0, 0, 0, 0)).save(clear, "PNG")
    blank = io.BytesIO()
    Image.new("RGB", (100, 100), "white").save(blank, "PNG")
    for data in (noise.getvalue(), clear.getvalue(), blank.getvalue(), b"not an image"):
        r = _post(data)
        assert r.status_code == 422 and r.json()["detail"]


def test_a_logo_without_background_fills_the_portfolio_box():
    import portfolio_exporters as pe
    clear = _post(_logo()).content
    assert pe._clear_around(clear) and not pe._clear_around(_logo())
    drawn = {}

    class Canv:
        def setFillColor(self, c): pass
        def roundRect(self, *a, **k): pass
        def drawImage(self, img, x, y, width, height, mask=None): drawn["w"] = width
    for flag in (False, True):
        pe._logo_box(Canv(), (None, 200, 100, flag), 0, 100, 150, 96, 10)
        drawn[flag] = drawn["w"]
    assert drawn[True] > drawn[False]
