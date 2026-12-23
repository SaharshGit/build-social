"""Costs in rupees, and Gemini web searches inside the monthly free allowance (fake runs, no API calls)."""

import dataclasses
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from buildsocial.db import runs as run_ops
from buildsocial.db import spend as spend_ops
from buildsocial.db.models import Spend
from buildsocial.harness.llm.registry import Pricing, TokenPrices
from buildsocial.harness.agent import AgentResult
from buildsocial.harness.llm.types import Usage
from buildsocial.pipeline import StepRecord
from tests.conftest import TEST_SETTINGS
from tests.test_api_runs import BRIEF
from tests.test_auth import _friend_brand, _org, browser, signed_in  # noqa: F401 (browser is a fixture)

# A research step as the pipeline reports it: 5 searches at $14/1,000 ($0.07) plus $0.0075 of tokens.
RESEARCH = {"agent": "topic_research", "model": "gemini", "attempts": 1, "seconds": 3.0, "cost": 0.0775,
            "currency": "USD", "web_searches": 5, "search_cost": 0.07}
WRITING = {"agent": "content", "model": "sarvam", "attempts": 1, "seconds": 2.0, "cost": 0.28, "currency": "INR"}


@pytest.fixture
def allowance(monkeypatch):
    """allowance(n): the server counts n searches a month as free (₹90 a dollar either way)."""
    def set_to(n: int) -> None:
        settings = dataclasses.replace(TEST_SETTINGS, usd_inr=90.0, free_web_searches=n)
        monkeypatch.setattr(spend_ops, "get_settings", lambda: settings)
    set_to(4000)
    return set_to


async def _run_steps(c, db_maker, *steps) -> dict:
    """Start a build, have the 'worker' record these finished steps, and return the run as the API shows it."""
    brand_id = await _friend_brand(c)
    run_id = (await c.post(f"/brands/{brand_id}/runs", json=BRIEF)).json()["id"]
    async with db_maker() as db:
        run = await run_ops.claim_next_run(db)
        for s in steps:
            await run_ops.record_progress(db, run.id, s["agent"], dict(s))
        await run_ops.finish_run(db, run.id, None)
        await db.commit()
    return (await c.get(f"/runs/{run_id}")).json()


async def _add_searches(db_maker, email: str, n: int, when: datetime | None = None) -> None:
    async with db_maker() as db:
        db.add(Spend(organization_id=(await _org(db, email)).id, kind="build", amount_inr=0.0, cost=0.0,
                     currency="USD", web_searches=n, created_at=when or datetime.now(timezone.utc)))
        await db.commit()


def test_search_cost_is_the_search_part_of_the_price():
    p = Pricing(currency="USD", per_1m_tokens=TokenPrices(input=0.1, output=0.4), per_1k_web_searches=14)
    u = Usage(input_tokens=10_000, output_tokens=1_000, web_searches=5)
    assert p.search_cost(u) == pytest.approx(0.07)
    assert p.cost(u) == pytest.approx(0.001 + 0.0004 + 0.07)


async def test_searches_inside_the_allowance_are_free_and_every_total_agrees(browser, db_maker, allowance):
    c = await signed_in(browser, "friend@example.com")
    run = await _run_steps(c, db_maker, RESEARCH, WRITING)
    research, writing = run["steps"]
    assert research["free_web_searches"] == 5 and research["cost"] == pytest.approx(0.0075)  # tokens only
    assert research["cost_inr"] == pytest.approx(0.675) and writing["cost_inr"] == pytest.approx(0.28)
    # The run page, the sidebar and the spending limit all see the same rupees.
    assert run["cost_inr"] == pytest.approx(0.955) == research["cost_inr"] + writing["cost_inr"]
    assert (await c.get("/auth/me")).json()["usage"]["used_inr"] == pytest.approx(0.955)
    assert run["cost"] == {"USD": pytest.approx(0.0075), "INR": pytest.approx(0.28)}  # raw amounts are kept
    async with db_maker() as db:
        assert sorted((await db.execute(select(Spend.web_searches))).scalars()) == [0, 5]
        assert await spend_ops.searches_this_month(db) == 5


async def test_searches_past_the_allowance_are_charged(browser, db_maker, allowance):
    c = await signed_in(browser, "friend@example.com")
    await signed_in(browser, "admin@example.com")
    await _add_searches(db_maker, "admin@example.com", 3998)  # anyone's searches use up the project's allowance
    research = (await _run_steps(c, db_maker, RESEARCH))["steps"][0]
    assert research["free_web_searches"] == 2  # 3 of the 5 are paid: $0.0075 + 3 x $0.014
    assert research["cost"] == pytest.approx(0.0495) and research["cost_inr"] == pytest.approx(4.455)
    # With free searches gone a new post is expected to cost ₹6, and 4.455 + 6 passes the ₹10 limit.
    assert (await c.post(f"/brands/{await _friend_brand(c)}/runs", json=BRIEF)).status_code == 402


async def test_with_no_allowance_searches_are_charged_in_full(browser, db_maker, allowance):
    allowance(0)
    c = await signed_in(browser, "friend@example.com")
    research = (await _run_steps(c, db_maker, RESEARCH))["steps"][0]
    assert "free_web_searches" not in research and research["cost_inr"] == pytest.approx(0.0775 * 90)


async def test_last_months_searches_dont_count(browser, db_maker, allowance):
    c = await signed_in(browser, "friend@example.com")
    last_month = datetime.now(timezone.utc).replace(day=1) - timedelta(days=1)
    await _add_searches(db_maker, "friend@example.com", 4000, when=last_month)
    assert (await _run_steps(c, db_maker, RESEARCH))["steps"][0]["free_web_searches"] == 5


async def test_a_new_post_is_expected_to_cost_more_once_free_searches_run_out(browser, db_maker, allowance):
    await signed_in(browser, "friend@example.com")
    async with db_maker() as db:
        assert await spend_ops.build_estimate(db) == spend_ops.ESTIMATES_INR["build"]
    await _add_searches(db_maker, "friend@example.com", 3990)
    async with db_maker() as db:
        assert await spend_ops.build_estimate(db) == spend_ops.ESTIMATES_INR["build_paid_searches"]


async def test_a_real_research_steps_summary_gets_its_free_searches(browser, db_maker, allowance):
    """What the pipeline actually hands the worker, not a hand-written dict."""
    gemini = Pricing(currency="USD", per_1m_tokens=TokenPrices(input=0.3, output=2.5), per_1k_web_searches=14)
    result = AgentResult.model_construct(output=None, model="gemini", attempts=1,
                                         usage=Usage(input_tokens=10_000, output_tokens=1_000, web_searches=5))
    summary = StepRecord("topic_research", result, gemini, 3.0).summary()
    assert summary["web_searches"] == 5 and summary["search_cost"] == pytest.approx(0.07)
    c = await signed_in(browser, "friend@example.com")
    step = (await _run_steps(c, db_maker, summary))["steps"][0]
    assert step["free_web_searches"] == 5 and step["cost"] == pytest.approx(0.003 + 0.0025)


async def test_a_new_dollar_rate_doesnt_change_what_was_charged(browser, db_maker, allowance, monkeypatch):
    c = await signed_in(browser, "friend@example.com")
    run_id = (await _run_steps(c, db_maker, RESEARCH, WRITING))["id"]
    later = dataclasses.replace(TEST_SETTINGS, usd_inr=100.0)
    monkeypatch.setattr(spend_ops, "get_settings", lambda: later)
    run = (await c.get(f"/runs/{run_id}")).json()
    assert run["cost_inr"] == pytest.approx(0.955) == (await c.get("/auth/me")).json()["usage"]["used_inr"]
