"""Where text can go on a photo: measured on the post's own crop, and agreeing with the real checks."""

import asyncio
from io import BytesIO

import pytest
from PIL import Image as PILImage
from PIL import ImageDraw

from buildsocial.design_specs import Box, canvas_for
from buildsocial.render.checks import run_checks
from buildsocial.render.layouts import FOCUS_CSS, Image, PageSpec, build_html, colors, scrim_color
from buildsocial.render.photo_space import cover, describe, text_spots
from tests.test_render import BREW, _browser_installed

CANVAS = canvas_for("instagram", "single_image")
ESPRESSO, OAT = "#2E1D14", "#F3EADB"  # Brew House's text and background colours


def jpeg(im: PILImage.Image) -> bytes:
    out = BytesIO()
    im.save(out, "JPEG", quality=95)
    return out.getvalue()


def stripes(draw: ImageDraw.ImageDraw, box, a, b, step=6):
    for x in range(box[0], box[2], step * 2):
        draw.rectangle((x, box[1], x + step - 1, box[3]), fill=a)
        draw.rectangle((x + step, box[1], x + 2 * step - 1, box[3]), fill=b)


def plain_top_busy_bottom() -> bytes:
    """Portrait, same shape as the post: a plain light wall on top, a cluttered table below."""
    im = PILImage.new("RGB", (1080, 1350), (236, 228, 214))
    stripes(ImageDraw.Draw(im), (0, 700, 1080, 1350), (40, 30, 20), (220, 200, 170))
    return jpeg(im)


def spots_of(photo: bytes, subline=True):
    return {(s.area, s.focus): s for s in text_spots(photo, CANVAS, BREW.design, subline)}


def test_text_goes_only_where_the_crop_is_calm_and_readable():
    spots = spots_of(plain_top_busy_bottom())
    assert ("top", "center") in spots and not any(area == "bottom" for area, _ in spots)
    top = spots[("top", "center")]
    assert top.text_hex == ESPRESSO and not top.scrim  # the kit's own text colour reads on the light wall
    assert top.contrast >= 4.5 and top.edges <= 0.008


def test_a_dark_photo_gets_the_light_kit_colour():
    spots = spots_of(jpeg(PILImage.new("RGB", (1080, 1350), (30, 26, 24))))
    assert spots and all(s.text_hex == OAT and not s.scrim for s in spots.values())
    assert "text in Oat cream" in describe(list(spots.values()), BREW.design)


def test_a_mildly_busy_photo_needs_the_fade():
    im = PILImage.new("RGB", (1080, 1350))  # soft texture: 5-10% strong edges, gone under the fade
    stripes(ImageDraw.Draw(im), (0, 0, 1080, 1350), (150, 150, 150), (168, 168, 168), step=20)
    spots = spots_of(jpeg(im))
    assert spots and all(s.scrim for s in spots.values())  # busy without the fade, calm with it
    assert "with a fade behind it" in describe(list(spots.values()), BREW.design)


def test_a_photo_with_no_calm_place_gets_none():
    im = PILImage.new("RGB", (1080, 1350))
    stripes(ImageDraw.Draw(im), (0, 0, 1080, 1350), (0, 0, 0), (255, 255, 255))
    assert spots_of(jpeg(im)) == {}
    assert describe([], BREW.design).startswith("none")


def test_exact_text_boxes_allow_clutter_just_below_the_words():
    # Plain wall down to y=470, then clutter: inside the top band (104-590), but below where the words sit.
    im = PILImage.new("RGB", (1080, 1350), (236, 228, 214))
    stripes(ImageDraw.Draw(im), (0, 470, 1080, 1350), (40, 30, 20), (220, 200, 170))
    photo = jpeg(im)
    assert ("top", "center") not in spots_of(photo)  # no render: the whole band, strip by strip, is too strict
    boxes = {"top": {"headline": Box(98, 104, 982, 370), "subline": Box(98, 398, 982, 450)},
             "bottom": {"headline": Box(98, 820, 982, 1086), "subline": Box(98, 1114, 982, 1166)}}
    exact = {(s.area, s.focus) for s in text_spots(photo, CANVAS, BREW.design, True, boxes)}
    assert ("top", "center") in exact and not any(a == "bottom" for a, _ in exact)


def test_the_crop_follows_the_focus_like_the_browser():
    # A wide photo, red on its left third: cropped to 4:5, the left focus keeps more of the red.
    im = PILImage.new("RGB", (1600, 900), (255, 255, 255))
    ImageDraw.Draw(im).rectangle((0, 0, 533, 900), fill=(255, 0, 0))
    def red_share(focus):
        page = cover(im, CANVAS, focus, OAT).resize((108, 135))
        return sum(1 for p in page.get_flattened_data() if p == (255, 0, 0)) / (108 * 135)
    assert red_share("left") > red_share("center") > red_share("right") == 0
    assert cover(im, CANVAS, "top", OAT).tobytes() == cover(im, CANVAS, "center", OAT).tobytes()  # wide: no vertical play


def test_the_fade_is_the_colour_opposite_the_text():
    base = dict(layout="photo", headline="H", subline=None, brand_name="Brew House", design=BREW.design, canvas=CANVAS,
                photo=Image(plain_top_busy_bottom(), "image/jpeg"), scrim=True)
    dark_text, light_text = PageSpec(**base), PageSpec(**base, photo_text=OAT)
    assert colors(dark_text)[1] == ESPRESSO and scrim_color(dark_text) == OAT
    assert colors(light_text)[1] == OAT and scrim_color(light_text) == ESPRESSO
    assert f"{ESPRESSO}e6" in build_html(light_text, "")


@pytest.mark.skipif(not _browser_installed(), reason="run: uv run playwright install --only-shell chromium")
def test_a_predicted_place_passes_the_real_checks_in_the_browser():
    from buildsocial.render.renderer import Renderer

    from buildsocial.design import text_boxes
    from buildsocial.schemas import ImageText, PostBrief
    from tests.test_content_agent import make_draft

    photo = plain_top_busy_bottom()
    brief = PostBrief(topic="t", platform="instagram", format="single_image")
    draft = make_draft(image_text=ImageText(headline="Cold chai weather, anyone?",
                                            subline="Masala Chai Cold Brew, new on the menu"))

    async def place():
        async with Renderer() as r:
            return await text_boxes(r, "", BREW, brief, draft)

    boxes = asyncio.run(place())
    spot = {(s.area, s.focus): s for s in text_spots(photo, CANVAS, BREW.design, True, boxes)}[("top", "center")]
    spec = PageSpec(layout="photo", headline="Cold chai weather, anyone?", subline="Masala Chai Cold Brew, new on the menu",
                    brand_name="Brew House", design=BREW.design, canvas=CANVAS, photo=Image(photo, "image/jpeg"),
                    text_area="top", photo_focus=FOCUS_CSS["center"], scrim=spot.scrim, photo_text=spot.text_hex)
    bottom = PageSpec(**{**spec.__dict__, "text_area": "bottom"})

    async def run():
        async with Renderer() as r:
            return await r.render(spec, ""), await r.render(bottom, "")

    good, bad = asyncio.run(run())
    passed = lambda s, out: {c.name: c.passed for c in run_checks(s, out)}  # noqa: E731
    assert passed(spec, good)["contrast"] and passed(spec, good)["calm_behind"]  # where it said text reads
    assert not passed(bottom, bad)["calm_behind"]                                   # and where it said it doesn't
