"""The design step around the design agent: which photos are candidates, the agent's choice turned into a
page to render, and a plain fallback if the agent can't be used.

Photo rules (code, not model):
- Photos the person attached to this post come first and must be used.
- Library photos fill the rest: only product / lifestyle / place photos, only ones the photo reader has
  checked, never one showing another brand, never one with problems (blur, faces...) unless attached.
- A photo that shows another brand is never used, even if attached.
"""

import uuid
from dataclasses import dataclass, field
from io import BytesIO

from PIL import Image as PILImage

from sqlalchemy.ext.asyncio import AsyncSession

from buildsocial.agents.designer import FOCUS_CSS, DesignChoice, DesignerAgent, DesignInput, PhotoOption, TextSpotOption
from buildsocial.db import assets as asset_ops
from buildsocial.db.models import Asset, AssetKind, Brand, Organization
from buildsocial.design_specs import Box, canvas_for
from buildsocial.harness.storage import Storage
from buildsocial.images import for_model
from buildsocial.render.layouts import Image, PageSpec
from buildsocial.render.photo_space import TextBoxes, TextSpot, describe, text_spots
from buildsocial.schemas import BrandProfile, PostBrief, PostDraft

MAX_OPTIONS = 6  # photos the design agent sees
LIBRARY_KINDS = (AssetKind.PRODUCT, AssetKind.LIFESTYLE, AssetKind.PLACE)
PHOTO_PX = 1600  # long side of the photo placed in the image: plenty for a 1080 px canvas


@dataclass
class Candidates:
    assets: list[Asset] = field(default_factory=list)  # in the order the agent sees them
    attached: list[str] = field(default_factory=list)  # ids of the ones the person attached (usable)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (asset id, why it can't be used)


def _analysis(a: Asset) -> dict:
    return a.analysis or {}


def _unusable(a: Asset) -> str | None:
    """Why a photo can never go in an image, even if the person attached it."""
    an = _analysis(a)
    if "other_brands" not in an:
        return "it hasn't been read yet"
    if an["other_brands"]:
        return "it shows another brand (" + ", ".join(an["other_brands"]) + ")"
    return None


async def candidates(db: AsyncSession, org: Organization, brand: Brand, brief: PostBrief) -> Candidates:
    out = Candidates()
    seen: set[str] = set()
    for photo_id in brief.photo_ids:  # attached first, in the order the person gave them
        try:
            a = await asset_ops.get_asset(db, org, uuid.UUID(photo_id))
        except ValueError:
            a = None
        if a is None or a.brand_id != brand.id:
            out.skipped.append((photo_id, "it isn't one of this brand's photos"))
        elif (why := _unusable(a)):
            out.skipped.append((photo_id, why))
        else:
            out.assets.append(a)
            out.attached.append(str(a.id))
            seen.add(str(a.id))

    topic = brief.topic.lower()
    library = [a for a in await asset_ops.list_assets(db, org, brand.id, in_library=True)
               if a.kind in LIBRARY_KINDS and str(a.id) not in seen and _unusable(a) is None
               and not _analysis(a).get("issues")]
    # Photos of the product the post is about first, then the rest (newest first, as listed).
    library.sort(key=lambda a: 0 if a.product and a.product.lower() in topic else 1)
    for a in library:
        if len(out.assets) >= MAX_OPTIONS:
            break
        out.assets.append(a)
    return out


Spots = dict[str, list[TextSpot]]  # asset id -> where text reads on it in the photo layout


def blank_photo_spec(profile: BrandProfile, brief: PostBrief, draft: PostDraft, area: str) -> PageSpec:
    """The photo layout on a plain page: rendered once per area to learn where the words will sit and how
    big they will be (that depends on the words, fonts and layout, never on the photo)."""
    out = BytesIO()
    PILImage.new("RGB", (64, 80), profile.design.color("background").hex).save(out, "PNG")
    return PageSpec(layout="photo", headline=draft.image_text.headline, subline=draft.image_text.subline,
                    brand_name=profile.name, design=profile.design, canvas=canvas_for(brief.platform, brief.format),
                    photo=Image(out.getvalue(), "image/png"), text_area=area)


async def text_boxes(renderer, font_css: str, profile: BrandProfile, brief: PostBrief, draft: PostDraft) -> TextBoxes:
    """Where the headline and subline sit in the photo layout, for each text area (two quick renders)."""
    boxes: TextBoxes = {}
    for area in ("top", "bottom"):
        out = await renderer.render(blank_photo_spec(profile, brief, draft, area), font_css)
        boxes[area] = {name: Box(round(b["left"]), round(b["top"]), round(b["right"]), round(b["bottom"]))
                       for name in ("headline", "subline") if (b := out.boxes.get(name))}
    return boxes


def measure_photos(store: Storage, cands: Candidates, brief: PostBrief, draft: PostDraft,
                   profile: BrandProfile, boxes: TextBoxes | None = None) -> Spots:
    """Where text can go on each candidate photo, measured on the post's own crop (render/photo_space.py)."""
    if profile.design is None:
        return {}
    canvas = canvas_for(brief.platform, brief.format)
    has_subline = bool(draft.image_text and draft.image_text.subline)
    usable = [a for a in cands.assets if not cands.attached or str(a.id) in cands.attached]  # attached: only it
    return {str(a.id): text_spots(_image(store, a, PHOTO_PX).data, canvas, profile.design, has_subline, boxes)
            for a in usable}  # about 0.65 s a photo


def option_from(a: Asset, attached: bool, spots: list[TextSpot], profile: BrandProfile) -> PhotoOption:
    an = _analysis(a)
    return PhotoOption(
        id=str(a.id), product=a.product or an.get("suggested_product"), description=a.description,
        text_space=list(an.get("text_space") or []),
        text_spots=[TextSpotOption(area=s.area, focus=s.focus, text_hex=s.text_hex, scrim=s.scrim) for s in spots],
        text_on_photo=describe(spots, profile.design) if profile.design else "",
        background=an.get("background"), lighting=an.get("lighting"),
        colors=list(an.get("colors") or []), issues=list(an.get("issues") or []), attached=attached)


def design_input(brand: Brand, brief: PostBrief, draft: PostDraft, cands: Candidates,
                 spots: Spots | None = None) -> DesignInput:
    reading = (brand.style or {}).get("reading")
    profile = BrandProfile.model_validate(brand.profile)
    return DesignInput(
        brand=profile, brief=brief,
        headline=draft.image_text.headline if draft.image_text else "",
        subline=draft.image_text.subline if draft.image_text else None,
        platform=brief.platform,
        photos=[option_from(a, str(a.id) in cands.attached, (spots or {}).get(str(a.id), []), profile)
                for a in cands.assets],
        style=reading)


def spot_for(choice: DesignChoice, spots: Spots | None) -> TextSpot | None:
    """The measured place a photo-layout choice uses (None for other layouts or an unmeasured one)."""
    if choice.layout != "photo" or choice.photo_id is None:
        return None
    return next((s for s in (spots or {}).get(choice.photo_id, [])
                 if s.area == choice.text_area and s.focus == choice.focus), None)


def settle(choice: DesignChoice, spots: Spots | None) -> DesignChoice:
    """Code's part of the choice: the fade is on exactly when the measured place needs it."""
    spot = spot_for(choice, spots)
    return choice.model_copy(update={"scrim": bool(spot and spot.scrim)})


def fallback_choice(inp: DesignInput) -> DesignChoice:
    """A safe design without the agent: the attached or best-matching photo with the text beside it
    (split), or a plain colour field when there is no photo. Never puts text on a photo."""
    note = "chosen by rule: the design agent wasn't used"
    if inp.photos:
        photo = next((p for p in inp.photos if p.attached), inp.photos[0])
        return DesignChoice(directions=[note], rationale=note, layout="split", photo_id=photo.id, text_area=None,
                            focus="center", field_role=None, scrim=False)
    readable = DesignerAgent.readable_fields(inp)
    order = [r for r in ("accent", "background", "secondary", "highlight") if r in readable] or ["background"]
    role = next((r for r in order if r != inp.avoid_field_role), order[0])  # a retry: a different colour if any
    return DesignChoice(directions=[note], rationale=note, layout="type_led", photo_id=None, text_area=None,
                        focus="center", field_role=role, scrim=False)


def _image(store: Storage, a: Asset, max_side: int | None) -> Image:
    data = store.read_bytes(a.key)
    if max_side is None:  # the logo: keep it exactly as uploaded (it may be transparent)
        return Image(data, a.content_type)
    data, mime = for_model(data, max_side=max_side)
    return Image(data, mime)


async def page_spec(db: AsyncSession, store: Storage, org: Organization, brand: Brand, brief: PostBrief,
                    draft: PostDraft, choice: DesignChoice, cands: Candidates, spots: Spots | None = None) -> PageSpec:
    """The page to render: the approved words, the brand's kit and logo, and the agent's choices."""
    profile = BrandProfile.model_validate(brand.profile)
    if profile.design is None or draft.image_text is None:
        raise ValueError("a design needs the brand's kit and the post's image text")
    photo = None
    if choice.layout != "type_led":
        asset = next((a for a in cands.assets if str(a.id) == choice.photo_id), None)
        if asset is None:
            raise ValueError(f"photo {choice.photo_id} isn't one of the candidates")
        photo = _image(store, asset, PHOTO_PX)
    logo = None
    if profile.design.logo_asset_id:
        logo_asset = await asset_ops.get_asset(db, org, uuid.UUID(profile.design.logo_asset_id))
        if logo_asset is not None:
            logo = _image(store, logo_asset, None)
    return PageSpec(
        layout=choice.layout, headline=draft.image_text.headline, subline=draft.image_text.subline,
        brand_name=profile.name, design=profile.design, canvas=canvas_for(brief.platform, brief.format),
        photo=photo, logo=logo, text_area=choice.text_area or "top", photo_focus=FOCUS_CSS[choice.focus],
        field_role=choice.field_role or "accent", scrim=choice.scrim,
        photo_text=spot.text_hex if (spot := spot_for(choice, spots)) else None)
