"""Where text can go on a photo in the `photo` layout, measured on the exact crop the post will use.

The photo reader describes a photo's calm areas once, on the photo as uploaded. A post crops it to fill
its canvas (CSS object-fit: cover), which can push the subject into the areas that looked empty. So before
the design agent chooses, code rebuilds that crop for every focus, composes the page the way the browser
will (page colour, cropped photo, optional fade), and measures each text band with the same functions the
measured checks use afterwards (render/checks.py). Only places that pass are offered to the agent.

Where the text sits comes from a render of the words on a blank page (`text_boxes`, one per area: the
headline's size depends only on the words, fonts and layout, never on the photo), so each headline and
subline box is measured exactly as the checks will measure it. Without that render, each band is judged
by its worst line-height strip instead (safe, but stricter).

For each band it tries, in order: the kit's text colour, then its background colour (dark or light text),
each first without and then with the fade. The first that passes is the spot offered.
"""

from dataclasses import dataclass
from io import BytesIO
from typing import Literal

from PIL import Image as PILImage
from PIL import ImageFilter

from buildsocial.design_specs import CONTRAST_PERCENTILE, MAX_EDGE_SHARE, TYPE, Box, CanvasSpec
from buildsocial.render.checks import SAMPLE_MAX, _hex_lum, _luminance, contrast_behind, edge_share
from buildsocial.render.layouts import FOCUS_CSS, SCRIM_ALPHA, SCRIM_SHARE, text_band
from buildsocial.schemas import BrandDesign

Area = Literal["top", "bottom"]

# A margin on the limits: the browser scales and smooths the photo a little differently from Pillow.
# Measured against real Chromium renders (2026-12-02, both eval photos, 48 combinations): edge share
# within about 10% (dark, grainy photos read lower here), contrast within 1%.
EDGE_MARGIN = 0.8       # predicted strong-edge share must be under 80% of the limit
CONTRAST_MARGIN = 1.05  # predicted contrast must be 5% above the limit

# Text lines run the full width of the band but are only about one line tall, and the checks measure each
# text box on its own. So the band is judged by its WORST line-height strip, not its average: a straw
# crossing one line would vanish in the band's average (seen on a real packshot: 0.5% vs 1.5%).
STRIP_PX = 56   # about one subline / headline line
STRIP_STEP = 28


@dataclass(frozen=True)
class TextSpot:
    area: Area
    focus: str          # a FOCUS_CSS key
    text_hex: str       # the kit colour that reads there
    scrim: bool         # needs the fade behind the text
    contrast: float     # measured, for the record
    edges: float


def _position(css: str) -> tuple[float, float]:
    """CSS object-position 'x y' (center / NN%) as fractions."""
    def frac(v: str) -> float:
        return 0.5 if v == "center" else float(v.rstrip("%")) / 100
    x, y = css.split()
    return frac(x), frac(y)


def cover(photo: PILImage.Image, canvas: CanvasSpec, focus: str, page_bg: str) -> PILImage.Image:
    """The photo as the browser draws it full-bleed: scaled to cover the canvas, placed by object-position."""
    W, H = canvas.width, canvas.height
    scale = max(W / photo.width, H / photo.height)
    sw, sh = max(W, round(photo.width * scale)), max(H, round(photo.height * scale))
    fx, fy = _position(FOCUS_CSS[focus])
    page = PILImage.new("RGB", (W, H), page_bg)
    page.paste(photo.resize((sw, sh), PILImage.Resampling.BILINEAR), (round((W - sw) * fx), round((H - sh) * fy)))
    return page


def with_scrim(page: PILImage.Image, area: Area, color: str) -> PILImage.Image:
    """The layout's fade: `color` at SCRIM_ALPHA at the edge, to nothing over SCRIM_SHARE of the height."""
    W, H = page.size
    span = round(H * SCRIM_SHARE)
    mask = PILImage.new("L", (W, H), 0)
    ramp = PILImage.linear_gradient("L").resize((1, span))  # 0 at the top, 255 at the bottom
    ramp = ramp.point(lambda v: round(SCRIM_ALPHA * (255 - v) / 255))  # strongest at the image edge
    if area == "bottom":
        ramp = ramp.transpose(PILImage.Transpose.FLIP_TOP_BOTTOM)
    mask.paste(ramp.resize((W, span)), (0, 0 if area == "top" else H - span))
    return PILImage.composite(PILImage.new("RGB", (W, H), color), page, mask)


def strips(band: Box) -> list[Box]:
    tops = range(band.top, max(band.top, band.bottom - STRIP_PX) + 1, STRIP_STEP)
    return [Box(band.left, t, band.right, min(band.bottom, t + STRIP_PX)) for t in tops]


def worst_edges(edges: PILImage.Image, band: Box) -> float:
    return max(edge_share(edges, s) for s in strips(band))


def worst_contrast(page: PILImage.Image, band: Box, text_hex: str) -> float:
    """The lowest per-strip contrast, measured like checks.contrast_behind (worst CONTRAST_PERCENTILE of a
    SAMPLE_MAX-wide sample), with the band's pixels converted once."""
    area = page.crop((band.left, band.top, band.right, band.bottom)).convert("RGB")
    scale = min(1.0, SAMPLE_MAX / area.width)
    area = area.resize((max(1, round(area.width * scale)), max(1, round(area.height * scale))))
    text = _hex_lum(text_hex)
    px = list(area.get_flattened_data())
    w = area.width
    ratios_by_row = [[(max(l, text) + 0.05) / (min(l, text) + 0.05) for l in (_luminance(p) for p in px[r * w:(r + 1) * w])]
                     for r in range(area.height)]
    worst = float("inf")
    for s in strips(band):
        rows = range(round((s.top - band.top) * scale), max(round((s.bottom - band.top) * scale), round((s.top - band.top) * scale) + 1))
        ratios = sorted(x for r in rows if r < len(ratios_by_row) for x in ratios_by_row[r])
        if ratios:
            worst = min(worst, ratios[max(0, len(ratios) * CONTRAST_PERCENTILE // 100 - 1)])
    return worst


def _edges(page: PILImage.Image) -> PILImage.Image:
    """Exactly as run_checks does it: grey, half size, edge filter on the whole page."""
    return page.convert("L").resize((page.width // 2, page.height // 2)).filter(ImageFilter.FIND_EDGES)


TextBoxes = dict[str, dict[str, Box]]  # area -> {"headline": Box, "subline": Box}, from a blank render


def _measure(page: PILImage.Image, edges: PILImage.Image, band: Box, boxes: dict[str, Box] | None,
             color: str, has_subline: bool) -> tuple[float, float, bool]:
    """(worst edge share, worst contrast vs its own limit as a ratio, passes) for one text area."""
    max_edges = MAX_EDGE_SHARE * EDGE_MARGIN
    parts = [(b, TYPE.contrast_large if name == "headline" else TYPE.contrast_normal)
             for name, b in (boxes or {}).items() if b.width > 4 and b.height > 4]
    if parts:  # exactly the text boxes the checks will measure, each against its own limit
        worst_e = max(edge_share(edges, b) for b, _ in parts)
        if worst_e > max_edges:
            return worst_e, 0.0, False
        ratios = [(contrast_behind(page, b, color), need) for b, need in parts]
        return worst_e, min(r for r, _ in ratios), all(r >= need * CONTRAST_MARGIN for r, need in ratios)
    need = (TYPE.contrast_normal if has_subline else TYPE.contrast_large) * CONTRAST_MARGIN
    worst_e = worst_edges(edges, band)
    if worst_e > max_edges:
        return worst_e, 0.0, False
    c = worst_contrast(page, band, color)
    return worst_e, c, c >= need


def text_spots(photo_bytes: bytes, canvas: CanvasSpec, design: BrandDesign, has_subline: bool,
               text_boxes: TextBoxes | None = None) -> list[TextSpot]:
    """Every (area, focus) where the headline and subline would pass the contrast and calm checks."""
    bg, text = design.color("background").hex, design.color("text").hex
    with PILImage.open(BytesIO(photo_bytes)) as im:
        photo = im.convert("RGB")
    spots: list[TextSpot] = []
    seen: dict[tuple, PILImage.Image] = {}  # edge maps, by crop
    done: dict[tuple, TextSpot | None] = {}  # results, by crop and area: focus values that crop alike are measured once
    for focus in FOCUS_CSS:
        page = cover(photo, canvas, focus, bg)
        key = page.resize((32, 40)).tobytes()
        for area in ("top", "bottom"):
            if (key, area) in done:
                same = done[(key, area)]
                if same:
                    spots.append(TextSpot(area, focus, same.text_hex, same.scrim, same.contrast, same.edges))
                continue
            band = text_band(canvas, area)
            found = None
            for color in (text, bg):  # the kit's own text colour first
                fade = text if color.lower() == bg.lower() else bg
                for scrim in (False, True):
                    measured = with_scrim(page, area, fade) if scrim else page
                    cache = (key, area, scrim, fade)
                    if cache not in seen:
                        seen[cache] = _edges(measured)
                    edges, contrast, ok = _measure(measured, seen[cache], band, (text_boxes or {}).get(area),
                                                   color, has_subline)
                    if ok:
                        found = TextSpot(area, focus, color, scrim, round(contrast, 2), round(edges, 4))
                        break
                if found:
                    break
            done[(key, area)] = found
            if found:
                spots.append(found)
    return spots


def describe(spots: list[TextSpot], design: BrandDesign) -> str:
    """For the design agent: where text can go on this photo, e.g. 'top (focus center or left; text in Espresso)'."""
    if not spots:
        return "none (use split or framed: text beside the photo, not on it)"
    names = {c.hex.lower(): c.name for c in design.colors}
    groups: dict[tuple, list[str]] = {}
    for s in spots:
        groups.setdefault((s.area, s.text_hex.lower(), s.scrim), []).append(s.focus)
    parts = []
    for (area, hex_, scrim), focuses in groups.items():
        how = f"text in {names.get(hex_, hex_)}" + (", with a fade behind it" if scrim else "")
        parts.append(f"{area} (focus {' or '.join(focuses)}; {how})")
    return "; ".join(parts)
