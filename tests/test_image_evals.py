"""Image evals: the cases file and its rules."""

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from buildsocial import image_evals as ie


def test_the_real_cases_file_loads_and_every_photo_has_a_saved_reading():
    data = ie.load()
    assert len(data.cases) >= 8
    for name, photo in data.photos.items():
        assert photo.file.exists()
        assert ie.load_reading(name).other_brands == []
    for c in data.cases:
        assert ie.load_brand(c.brand).design is not None  # every eval brand has a look & feel


def test_only_picks_cases_and_rejects_unknown_ids():
    assert [c.id for c in ie.load(only=["zerodha-linkedin"]).cases] == ["zerodha-linkedin"]
    with pytest.raises(KeyError, match="nope"):
        ie.load(only=["nope"])


def write(tmp_path: Path, cases: list[dict]) -> Path:
    path = tmp_path / "cases.yaml"
    path.write_text(yaml.safe_dump({
        "photos": {"iced": {"file": "evals/photos/iced-drink.jpg", "brand": "examples/brew-house.yaml",
                            "kind": "product"}},
        "cases": cases}))
    return path


BASE = {"id": "c", "brand": "examples/brew-house.yaml", "headline": "Hi",
        "brief": {"topic": "t", "platform": "instagram", "format": "single_image"}}


@pytest.mark.parametrize("change, error", [
    ({"headline": "x" * 41}, "headline is over 40"),
    ({"subline": "x" * 91}, "subline is over 90"),
    ({"brief": BASE["brief"] | {"format": "text"}}, "must be single_image"),
    ({"library": ["missing"]}, "unknown photo 'missing'"),
    ({"brand": "examples/zerodha.yaml", "attached": ["iced"]}, "belongs to examples/brew-house.yaml"),
])
def test_cases_that_break_the_rules_are_refused(tmp_path, change, error):
    with pytest.raises(ValidationError, match=error):
        ie.load(write(tmp_path, [BASE | change]))


def test_a_missing_reading_says_how_to_make_it():
    with pytest.raises(FileNotFoundError, match="--make-readings"):
        ie.load_reading("never-saved")
