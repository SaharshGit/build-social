"""Image evals: run fixed image posts through the image step and score them, to compare changes.

Only the image step runs (design -> render -> measured checks -> visual check, with its retries). Each
case fixes the words, so every run designs the same thing. Test photos come with a saved photo reading
(made once with --make-readings), so a run pays only for design and the visual check.

Nothing real is touched: each run uses a throwaway in-memory database (like the tests) and keeps its
working files (photo copies, fonts, images) in memory. Only the results and the final PNGs are saved.

A case PASSES when its image ends "ok": every measured check and every visual check passed, on any
of its attempts. "First try" means attempt 1 already passed.
"""

import base64
import html
import json
import time
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, model_validator
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from buildsocial.agents.content import IMAGE_HEADLINE_MAX, IMAGE_SUBLINE_MAX
from buildsocial.agents.photo_reader import PhotoReaderAgent, PhotoReading, PhotoReadInput
from buildsocial.db import assets as asset_ops
from buildsocial.db import brands as brand_ops
from buildsocial.db.models import AssetKind, Base, Organization
from buildsocial.harness.llm.base import LLMClient
from buildsocial.harness.llm.registry import Pricing
from buildsocial.harness.llm.types import ImageInput
from buildsocial.harness.storage import MemoryStorage, Storage
from buildsocial.harness.trace import Tracer
from buildsocial.images import for_model
from buildsocial.imaging import ImageDeps, make_image
from buildsocial.pipeline import StepRunner
from buildsocial.schemas import BrandProfile, ImageText, PostBrief, PostDraft

RESULTS_PREFIX = "evals/results"     # saved through a Storage (the bucket), like the other evals
CONTACT_SHEETS = Path("evals/local")  # local only (git-ignored): the bucket is private, a page there can't show its images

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


# ----------------------------------------------------------------------
# Running cases
# ----------------------------------------------------------------------


class Attempt(BaseModel):
    layout: str | None = None
    problems: list[str] = []


class ImageCaseResult(BaseModel):
    id: str
    error: str | None = None          # the case couldn't run at all
    status: str | None = None         # ok / needs_attention
    layout: str | None = None         # of the kept image
    photo: str | None = None          # test photo name in the kept image, if any
    attempts: list[Attempt] = []
    design_agent_failures: int = 0    # attempts where the design agent failed and a rule chose instead
    text_on_photo_offered: bool = False  # some photo had a measured place for text in the photo layout
    failed_checks: list[str] = []     # on the kept image: "name: why"
    visual_error: str | None = None   # the visual check model couldn't run
    headline_px: int | None = None
    cost: dict[str, float] = {}
    seconds: float = 0.0
    image_key: str | None = None      # where the PNG was saved

    @property
    def passed(self) -> bool:
        return self.error is None and self.status == "ok"

    @property
    def first_try(self) -> bool:
        return self.passed and len(self.attempts) == 1


def _check_name(problem: str) -> str:
    return problem.split(":", 1)[0].strip()


def placeholder_draft(case: ImageCase) -> PostDraft:
    """The image step only reads the image words; the caption fields are placeholders."""
    return PostDraft(platform=case.brief.platform, hook=case.headline, body="(eval)", call_to_action="(eval)",
                     hashtags=[], image_idea="(eval)", rationale="(eval)",
                     image_text=ImageText(headline=case.headline, subline=case.subline))


async def memory_db() -> async_sessionmaker[AsyncSession]:
    """A throwaway in-memory database with the app's tables: nothing a run does is ever kept."""
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool,
                                 connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False)


async def run_case(
    case: ImageCase, data: ImageCases, *, maker: async_sessionmaker[AsyncSession], deps: ImageDeps,
    client_for: Callable[[str], LLMClient], pricing_for: Callable[[str], Pricing], tracer: Tracer,
) -> tuple[ImageCaseResult, bytes | None]:
    """Make one case's image in a fresh organization. Returns the result and the kept PNG."""
    started = time.perf_counter()
    run = StepRunner(tracer, client_for, pricing_for)
    try:
        async with maker() as db:
            org = Organization(name=f"eval {case.id}")
            db.add(org)
            await db.flush()
            brand = await brand_ops.create_brand(db, org, load_brand(case.brand))
            names: dict[str, str] = {}  # asset id -> test photo name
            attached: list[str] = []
            for name in dict.fromkeys(case.library + case.attached):  # each photo once, in order
                photo, reading = data.photos[name], load_reading(name)
                asset = await asset_ops.create_asset(
                    db, deps.store, brand, photo.file.read_bytes(), kind=photo.kind, original_name=photo.file.name,
                    product=photo.product, in_library=name in case.library)
                asset.analysis = reading.model_dump(mode="json")  # as if read on upload
                asset.description = reading.summary
                names[str(asset.id)] = name
                if name in case.attached:
                    attached.append(str(asset.id))
            await db.flush()
            brief = case.brief.model_copy(update={"photo_ids": attached})
            image = await make_image(db, deps, run, org, brand, uuid.uuid4(), brief, placeholder_draft(case))
            await db.rollback()
    except Exception as e:  # one failing case shouldn't stop the others
        return ImageCaseResult(id=case.id, error=f"{type(e).__name__}: {str(e)[:400]}", cost=_cost(run),
                               seconds=round(time.perf_counter() - started, 1)), None

    visual = image.get("visual") or {}
    failed = ([f"{c['name']}: {c['detail']}" for c in image["checks"] if not c["passed"]]
              + [f"{c['name']}: {c['reason']}" for c in visual.get("checks", []) if not c["passed"]])
    result = ImageCaseResult(
        id=case.id, status=image["status"], layout=image["layout"],
        photo=names.get(image["photo_ids"][0]) if image["photo_ids"] else None,
        attempts=[Attempt(layout=a["layout"], problems=a["problems"]) for a in image["attempts"] if "layout" in a],
        design_agent_failures=sum(1 for a in image["attempts"] if "problem" in a),
        text_on_photo_offered=any(n > 0 for n in (image.get("text_on_photo") or {}).values()),
        failed_checks=failed, visual_error=visual.get("error"), headline_px=image.get("headline_px"),
        cost=_cost(run), seconds=round(time.perf_counter() - started, 1))
    return result, deps.store.read_bytes(image["key"])


def _cost(run: StepRunner) -> dict[str, float]:
    cost: dict[str, float] = {}
    for s in run.steps:
        cost[s.pricing.currency] = round(cost.get(s.pricing.currency, 0.0) + s.cost, 6)
    return cost


async def run_eval(
    data: ImageCases, *, client_for: Callable[[str], LLMClient], pricing_for: Callable[[str], Pricing],
    tracer_for: Callable[[ImageCase], Tracer] = lambda case: Tracer(), deps: ImageDeps | None = None,
    on_case: Callable[[ImageCaseResult], None] | None = None,
) -> tuple[list[ImageCaseResult], dict[str, bytes]]:
    """Run the cases one at a time (a render takes about 400 MB). Returns the results and the PNGs."""
    deps = deps or ImageDeps(store=MemoryStorage())  # fonts are fetched once per run, then reused
    maker = await memory_db()
    results, images = [], {}
    for case in data.cases:
        tracer = tracer_for(case)
        try:
            result, png = await run_case(case, data, maker=maker, deps=deps, client_for=client_for,
                                         pricing_for=pricing_for, tracer=tracer)
        finally:
            tracer.close()
        results.append(result)
        if png:
            images[case.id] = png
        if on_case:
            on_case(result)
    return results, images


# ----------------------------------------------------------------------
# Results: summarize, save, show, compare
# ----------------------------------------------------------------------


def summarize(results: list[ImageCaseResult]) -> dict:
    ran = [r for r in results if r.error is None]
    cost: dict[str, float] = {}
    for r in results:
        for cur, amount in r.cost.items():
            cost[cur] = round(cost.get(cur, 0.0) + amount, 6)
    failures = Counter(_check_name(p) for r in ran for a in r.attempts for p in a.problems)
    return {
        "cases": len(results),
        "passed": sum(r.passed for r in results),
        "first_try": sum(r.first_try for r in results),
        "errors": len(results) - len(ran),
        "avg_attempts": round(sum(len(r.attempts) for r in ran) / len(ran), 2) if ran else None,
        "design_agent_failures": sum(r.design_agent_failures for r in ran),
        "text_on_photo_offered": sum(r.text_on_photo_offered for r in ran),
        "text_on_photo_tried": sum(1 for r in ran if any(a.layout == "photo" for a in r.attempts)),
        "text_on_photo_kept": sum(1 for r in ran if r.layout == "photo"),
        "visual_check_errors": sum(1 for r in ran if r.visual_error),
        "check_failures": dict(failures.most_common()),  # over every attempt, not only the kept image
        "layouts": dict(Counter(r.layout for r in ran if r.layout).most_common()),
        "cost": cost,
        "cost_per_image": {cur: round(a / len(ran), 6) for cur, a in cost.items()} if ran else {},
        "avg_seconds": round(sum(r.seconds for r in ran) / len(ran), 1) if ran else None,
    }


def save_results(results: list[ImageCaseResult], images: dict[str, bytes], label: str, store: Storage,
                 now: datetime | None = None) -> str:
    """Save the run (JSON) and its PNGs next to it; returns the JSON's storage key."""
    now = now or datetime.now()
    stem = f"{RESULTS_PREFIX}/{now:%Y-%m-%d_%H%M%S}_images_{label}"
    for r in results:
        if r.id in images:
            r.image_key = f"{stem}/{r.id}.png"
            store.write_bytes(r.image_key, images[r.id], "image/png")
    record = {
        "kind": "images",
        "label": label,
        "ran_at": now.isoformat(timespec="seconds"),
        "summary": summarize(results),
        "results": [{**r.model_dump(mode="json"), "passed": r.passed, "first_try": r.first_try} for r in results],
    }
    store.write_text(f"{stem}.json", json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    return f"{stem}.json"


def _money(cost: dict[str, float]) -> str:
    return ", ".join(f"{cur} {a:.4f}" for cur, a in cost.items()) or "0"


def format_results(results: list[ImageCaseResult]) -> str:
    lines = [f"{'case':<34} {'result':<16} {'layout':<9} {'photo':<11} {'tries':>5} {'time':>6}  cost"]
    for r in results:
        if r.error:
            lines.append(f"{r.id:<34} ERROR  {r.error[:90]}")
            continue
        result = "✓ first try" if r.first_try else "✓ after retry" if r.passed else "✗ needs a look"
        lines.append(f"{r.id:<34} {result:<16} {r.layout or '-':<9} {r.photo or '-':<11} {len(r.attempts):>5} "
                     f"{r.seconds:>5.0f}s  {_money(r.cost)}")
    s = summarize(results)
    lines += ["", f"passed {s['passed']}/{s['cases']}  |  first try {s['first_try']}  |  avg tries {s['avg_attempts']}  |  "
                  f"errors {s['errors']}  |  cost per image {_money(s['cost_per_image'])}  |  total {_money(s['cost'])}"]
    lines.append(f"text on a photo: offered in {s['text_on_photo_offered']}  |  tried in {s['text_on_photo_tried']}  |  "
                 f"kept in {s['text_on_photo_kept']}")
    if s["check_failures"]:
        lines.append("checks that failed (any attempt): "
                     + ", ".join(f"{n} {k}" for n, k in s["check_failures"].items()))
    if s["design_agent_failures"] or s["visual_check_errors"]:
        lines.append(f"design agent failures {s['design_agent_failures']}  |  "
                     f"visual check couldn't run {s['visual_check_errors']}")
    details = []
    for r in results:
        for n, a in enumerate(r.attempts, 1):
            details += [f"  {r.id} try {n} ({a.layout}): {p[:140]}" for p in a.problems]
    if details:
        lines += ["", "Problems found:"] + details
    return "\n".join(lines)


def contact_sheet(results: list[ImageCaseResult], images: dict[str, bytes], label: str, ran_at: str) -> str:
    """One HTML page with every image (embedded, so it opens offline) and how it did."""
    s = summarize(results)
    cards = []
    for r in results:
        png = images.get(r.id)
        pic = (f'<img src="data:image/png;base64,{base64.b64encode(png).decode()}" alt="{html.escape(r.id)}">'
               if png else '<div class="none">no image</div>')
        if r.error:
            verdict, cls = "error", "bad"
        else:
            verdict = "first try" if r.first_try else "passed after retry" if r.passed else "needs a look"
            cls = "ok" if r.passed else "bad"
        tries = " → ".join(a.layout or "?" for a in r.attempts)
        failed = "".join(f"<li>{html.escape(f)}</li>" for f in r.failed_checks)
        cards.append(f"""<figure>{pic}<figcaption>
<b>{html.escape(r.id)}</b> <span class="{cls}">{verdict}</span><br>
<small>{html.escape(r.layout or '')}{' · photo ' + html.escape(r.photo) if r.photo else ''} · tried {html.escape(tries)}
· {r.seconds:.0f}s · {html.escape(_money(r.cost))}</small>
{f'<p class="bad"><small>{html.escape(r.error)}</small></p>' if r.error else ''}
{f'<ul>{failed}</ul>' if failed else ''}</figcaption></figure>""")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Image eval: {html.escape(label)}</title>
<style>
body{{font:14px/1.4 system-ui,sans-serif;margin:24px;background:#f6f5f2;color:#222}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:20px}}
figure{{margin:0;background:#fff;border-radius:8px;padding:10px;box-shadow:0 1px 3px #0002}}
img{{width:100%;height:auto;display:block;border-radius:4px}} .none{{aspect-ratio:4/5;display:grid;place-items:center;background:#eee}}
.ok{{color:#1a7f37}} .bad{{color:#b42318}} ul{{margin:6px 0 0;padding-left:18px;color:#b42318;font-size:12px}}
</style></head><body>
<h1>Image eval: {html.escape(label)}</h1>
<p>{html.escape(ran_at)} · passed {s['passed']}/{s['cases']} · first try {s['first_try']} ·
avg tries {s['avg_attempts']} · cost per image {html.escape(_money(s['cost_per_image']))}</p>
<div class="grid">{''.join(cards)}</div></body></html>
"""


def save_contact_sheet(page: str, json_key: str) -> Path:
    path = CONTACT_SHEETS / (Path(json_key).stem + ".html")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
    return path


def compare(a_text: str, b_text: str) -> str:
    """Compare two saved image runs (their JSON text)."""
    a, b = json.loads(a_text), json.loads(b_text)
    lines = [f"A: {a['label']} ({a['ran_at']})", f"B: {b['label']} ({b['ran_at']})", ""]
    for key in ("passed", "first_try", "errors", "avg_attempts", "design_agent_failures", "text_on_photo_offered",
                "text_on_photo_tried", "text_on_photo_kept", "avg_seconds"):
        va, vb = a["summary"].get(key), b["summary"].get(key)
        delta = "" if va is None or vb is None else f"  ({vb - va:+.2f})"
        lines.append(f"  {key:<24} {va!s:>6} -> {vb!s:<6}{delta}")
    lines.append(f"  {'cost_per_image':<24} {a['summary']['cost_per_image']} -> {b['summary']['cost_per_image']}")
    names = sorted(set(a["summary"]["check_failures"]) | set(b["summary"]["check_failures"]))
    if names:
        lines += ["", "Check failures (any attempt):"] + [
            f"  {n:<24} {a['summary']['check_failures'].get(n, 0):>6} -> {b['summary']['check_failures'].get(n, 0)}"
            for n in names]
    verdict = lambda r: "error" if r.get("error") else "first try" if r["first_try"] else "pass" if r["passed"] else "fail"  # noqa: E731
    a_cases = {r["id"]: r for r in a["results"]}
    changed = [f"  {r['id']}: {verdict(a_cases[r['id']])} -> {verdict(r)}"
               for r in b["results"] if r["id"] in a_cases and verdict(a_cases[r["id"]]) != verdict(r)]
    if changed:
        lines += ["", "Cases that changed:"] + changed
    return "\n".join(lines)
