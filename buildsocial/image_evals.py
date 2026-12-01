"""Image evals: run fixed image posts through the image step and score them, to compare changes.

Only the image step runs (design -> render -> measured checks -> visual check, with its retries). Each
case fixes the words, so every run designs the same thing. Test photos come with a saved photo reading
(made once with --make-readings), so a run pays only for design and the visual check.
"""

import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, model_validator

from buildsocial.agents.content import IMAGE_HEADLINE_MAX, IMAGE_SUBLINE_MAX
from buildsocial.agents.photo_reader import PhotoReaderAgent, PhotoReading, PhotoReadInput
from buildsocial.db.models import AssetKind
from buildsocial.harness.llm.types import ImageInput
from buildsocial.harness.trace import Tracer
from buildsocial.images import for_model
from buildsocial.pipeline import StepRunner
from buildsocial.schemas import BrandProfile, PostBrief

DEFAULT_CASES = Path("evals/image_cases.yaml")
READINGS_DIR = Path("evals/photos/readings")


class EvalPhoto(BaseModel):
    file: Path
    brand: Path
    kind: Literal[AssetKind.PRODUCT, AssetKind.LIFESTYLE, AssetKind.PLACE]
    product: str | None = None


class ImageCase(BaseModel):
    id: str
    brand: Path
    brief: PostBrief
    headline: str
    subline: str | None = None
    library: list[str] = []   # photo names in the brand's library
    attached: list[str] = []  # photo names the person attached to the post

    @model_validator(mode="after")
    def _words_follow_the_rules(self) -> "ImageCase":
        if self.brief.format != "single_image":
            raise ValueError(f"{self.id}: brief.format must be single_image")
        if len(self.headline) > IMAGE_HEADLINE_MAX:
            raise ValueError(f"{self.id}: headline is over {IMAGE_HEADLINE_MAX} characters")
        if self.subline and len(self.subline) > IMAGE_SUBLINE_MAX:
            raise ValueError(f"{self.id}: subline is over {IMAGE_SUBLINE_MAX} characters")
        return self


class ImageCases(BaseModel):
    photos: dict[str, EvalPhoto]
    cases: list[ImageCase]

    @model_validator(mode="after")
    def _photos_exist_and_match_the_brand(self) -> "ImageCases":
        for c in self.cases:
            for name in c.library + c.attached:
                if name not in self.photos:
                    raise ValueError(f"{c.id}: unknown photo '{name}'")
                if self.photos[name].brand != c.brand:
                    raise ValueError(f"{c.id}: photo '{name}' belongs to {self.photos[name].brand}")
        return self


def load(path: Path = DEFAULT_CASES, only: list[str] | None = None) -> ImageCases:
    data = ImageCases.model_validate(yaml.safe_load(path.read_text()))
    if only:
        unknown = set(only) - {c.id for c in data.cases}
        if unknown:
            raise KeyError(f"unknown case ids: {sorted(unknown)}")
        data.cases = [c for c in data.cases if c.id in only]
    return data


def load_brand(path: Path) -> BrandProfile:
    return BrandProfile.model_validate(yaml.safe_load(path.read_text()))


def reading_path(name: str) -> Path:
    return READINGS_DIR / f"{name}.json"


def load_reading(name: str) -> PhotoReading:
    path = reading_path(name)
    if not path.exists():
        raise FileNotFoundError(f"no saved reading for photo '{name}': run with --make-readings first")
    return PhotoReading.model_validate_json(path.read_text(encoding="utf-8"))


async def make_reading(name: str, photo: EvalPhoto, run: StepRunner) -> Path:
    """Read one test photo with the photo reader (as an upload would) and save what it said."""
    profile = load_brand(photo.brand)
    data, mime = for_model(photo.file.read_bytes(), max_side=1536)  # same as read_photo
    reading = await run(PhotoReaderAgent(), PhotoReadInput(
        brand_name=profile.name, products=[p.name for p in profile.products],
        image=ImageInput(mime_type=mime, data=data, resolution="high")))
    path = reading_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(reading.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def default_runner(tracer: Tracer) -> StepRunner:
    from buildsocial.harness.llm.registry import get_client
    from buildsocial.pipeline import default_pricing
    return StepRunner(tracer, get_client, default_pricing)
