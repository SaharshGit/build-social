"""Image evals: the cases file, running cases, and saving, showing and comparing runs."""

import json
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


# --- running cases (fake models, fake renderer: no cost, no browser) ----------------------------------

import re  # noqa: E402

from buildsocial.harness.storage import MemoryStorage  # noqa: E402
from buildsocial.imaging import ImageDeps  # noqa: E402
from tests.test_api_runs import INR  # noqa: E402
from tests.test_imaging import FakeRenderer, design, no_fonts, verdict  # noqa: E402
from tests.test_photo_reader import RecordingLLM  # noqa: E402


class Scripted(RecordingLLM):
    """A reply can be a function of the message, e.g. to pick a photo id that only exists at run time."""

    async def complete(self, messages, **kw):
        if self.replies and callable(self.replies[0]):
            self.replies[0] = self.replies[0](messages[-1].content)
        return await super().complete(messages, **kw)


def photo_ids(message: str) -> list[str]:
    return re.findall(r"^- id (\S+)", message, re.M)


def use_photo(layout="framed"):
    return lambda message: design(layout=layout, photo_id=photo_ids(message)[0])


def models(designer, visual_check):
    llms = {"designer": Scripted(designer), "visual_check": Scripted(visual_check)}
    return llms, (lambda name: llms[name])


def subset(*ids):
    return ie.load(only=list(ids))


async def run(data, llms_for):
    deps = ImageDeps(store=MemoryStorage(), renderer=FakeRenderer, font_css=no_fonts)
    return await ie.run_eval(data, client_for=llms_for, pricing_for=lambda n: INR, deps=deps)


def words(case_id):
    c = next(c for c in ie.load().cases if c.id == case_id)
    return c.headline, c.subline


async def test_cases_run_in_their_own_brand_with_their_photos():
    llms, llms_for = models(
        designer=[use_photo(), design(layout="type_led", field_role="accent"), design(layout="type_led", field_role="accent")],
        visual_check=[verdict(*words("brewhouse-attached-iced")), verdict(*words("brewhouse-no-photos")),
                      verdict(*words("zerodha-headline-only"))])
    results, images = await run(subset("brewhouse-attached-iced", "brewhouse-no-photos", "zerodha-headline-only"), llms_for)

    assert [r.error for r in results] == [None, None, None]
    assert all(r.passed and r.first_try for r in results)
    assert results[0].photo == "iced-drink" and results[0].layout == "framed"
    assert results[1].photo is None and results[2].layout == "type_led"
    assert set(images) == {r.id for r in results} and all(p[:4] == b"\x89PNG" for p in images.values())
    assert all(r.cost["INR"] > 0 for r in results)
    first, second = (msgs[-1].content for msgs in llms["designer"].sent[:2])
    assert "ATTACHED BY THE PERSON" in first and "Zerodha" not in first
    assert photo_ids(second) == []  # the no-photos case sees no photos at all: a fresh brand every case


async def test_the_library_only_offers_photos_without_problems():
    llms, llms_for = models(designer=[use_photo("split")], visual_check=[verdict(*words("brewhouse-library"))])
    results, _ = await run(subset("brewhouse-library"), llms_for)
    sent = llms["designer"].sent[0][-1].content
    assert len(photo_ids(sent)) == 1 and "dark brown" in sent  # chai-glass has issues: never offered unasked
    assert results[0].photo == "iced-drink"


async def test_a_retry_is_counted_and_one_broken_case_never_stops_the_rest(tmp_path):
    no_kit = tmp_path / "no-kit.yaml"
    profile = yaml.safe_load(Path("examples/zerodha.yaml").read_text())
    profile.pop("design")
    no_kit.write_text(yaml.safe_dump(profile))
    data = subset("brewhouse-attached-iced", "zerodha-linkedin")  # file order: Brew House first
    data.cases[1] = data.cases[1].model_copy(update={"brand": no_kit})

    h, s = words("brewhouse-attached-iced")
    llms, llms_for = models(designer=[use_photo("framed"), use_photo("split")],
                            visual_check=[verdict(h, s, fail=["not_generic"]), verdict(h, s)])
    results, images = await run(data, llms_for)

    assert results[1].error and "no look & feel" in results[1].error and results[1].id not in images
    r = results[0]
    assert r.passed and not r.first_try and [a.layout for a in r.attempts] == ["framed", "split"]
    s = ie.summarize(results)
    assert (s["passed"], s["first_try"], s["errors"], s["check_failures"]) == (1, 0, 1, {"not_generic": 1})
    out = ie.format_results(results)
    assert "✓ after retry" in out and "ERROR" in out and "not_generic 1" in out


async def test_a_run_is_saved_with_its_images_shown_and_compared(tmp_path, monkeypatch):
    llms, llms_for = models(designer=[design(layout="type_led", field_role="accent")],
                            visual_check=[verdict(*words("zerodha-headline-only"))])
    results, images = await run(subset("zerodha-headline-only"), llms_for)
    store = MemoryStorage()
    key = ie.save_results(results, images, "base", store)
    saved = json.loads(store.read_text(key))
    assert saved["kind"] == "images" and saved["summary"]["passed"] == 1
    assert store.read_bytes(saved["results"][0]["image_key"])[:4] == b"\x89PNG"

    monkeypatch.setattr(ie, "CONTACT_SHEETS", tmp_path)
    page = ie.contact_sheet(results, images, "base", key)
    path = ie.save_contact_sheet(page, key)
    assert path.parent == tmp_path and "data:image/png;base64," in page and "first try" in page

    worse = json.loads(store.read_text(key))
    worse["label"], worse["results"][0]["passed"], worse["results"][0]["first_try"] = "worse", False, False
    worse["summary"]["passed"] = 0
    out = ie.compare(store.read_text(key), json.dumps(worse))
    assert "passed" in out and "(-1.00)" in out and "zerodha-headline-only: first try -> fail" in out
