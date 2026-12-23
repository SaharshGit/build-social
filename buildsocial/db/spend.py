"""The prototype's spending limit: what each workspace's model calls cost, and stopping them at the limit.

Every model step writes a row to `spend` as soon as it finishes (builds step by step, chat replies,
photo and style readings). Before anything paid starts, `check` adds up:

    spent so far  +  what queued or running builds are still expected to cost  +  this action's estimate

and refuses (OverBudget) if that would pass the workspace's limit (₹10), or the same sum over everyone
would pass the demo's total budget (₹500), so open sign-up can't run up an unbounded bill. Counting queued builds matters:
without it, someone could queue ten builds at once before the first one had cost anything.

Google search through Gemini is free for the first 5,000 queries a month (per Google project), then $14 per 1,000.
The server counts the first BUILDSOCIAL_FREE_WEB_SEARCHES (4,000) of each month as free and charges the rest at the
paid rate, so the limits still hold if the allowance runs out. Every spend row records its searches for this count.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from buildsocial.config import get_settings
from buildsocial.db.models import Brand, Organization, Run, RunKind, RunStatus, Spend, SpendKind

# What each action is expected to cost, in rupees, from the runs on 2026-12-20 and 2026-12-23. A new post's searches
# are free inside the monthly allowance, leaving ₹0.3-0.5 of model tokens; past the allowance its web research
# (Google search through Gemini, $0.03-0.08) makes it ₹3-4 on average, ₹7 at most. The check runs before an action
# starts, so a build that costs more than its estimate can still finish and take a workspace a little past its limit.
ESTIMATES_INR = {
    "build": 1.0,  # while free searches are left
    "build_paid_searches": 6.0,  # once they're used up
    "revision": 1.0,  # no research: ₹0.04 measured
    "image": 0.5,  # another layout for the same post
    SpendKind.CHAT: 0.3,
    SpendKind.PHOTO: 0.5,  # ₹0.08 measured
    SpendKind.STYLE: 1.0,
}


class OverBudget(Exception):
    """The action would take the workspace past its spending limit."""


def to_inr(cost: float, currency: str | None) -> float:
    """A model price list's cost in rupees. Unknown currencies count as rupees (they're all INR or USD today)."""
    return cost * get_settings().usd_inr if (currency or "").upper() == "USD" else cost


def step_cost_inr(step: dict) -> float:
    """One recorded step's cost in rupees: as charged, or (steps from before 2026-12-23) converted now."""
    if "cost_inr" in step:
        return step["cost_inr"]
    return to_inr(step.get("cost", 0.0), step.get("currency"))


def run_cost_inr(run: Run) -> float:
    """A build's cost so far, in rupees: its steps as charged, so it matches the `spend` rows."""
    if run.steps:
        return sum(step_cost_inr(s) for s in run.steps)
    return sum(to_inr(v, c) for c, v in (run.cost or {}).items())


def _month_start() -> datetime:
    return datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def searches_this_month(db: AsyncSession) -> int:
    """Web searches recorded this calendar month (UTC), by everyone: Google's allowance is per project."""
    q = select(func.coalesce(func.sum(Spend.web_searches), 0)).where(Spend.created_at >= _month_start())
    return int(await db.scalar(q) or 0)


async def free_searches(db: AsyncSession, searches: int) -> int:
    """How many of a step's `searches` still fit in this month's free allowance."""
    left = get_settings().free_web_searches - await searches_this_month(db)
    return max(min(searches, left), 0)


async def build_estimate(db: AsyncSession) -> float:
    """A new post's expected cost: far less while this month's free searches last (a build runs about 5-10)."""
    left = get_settings().free_web_searches - await searches_this_month(db)
    return ESTIMATES_INR["build"] if left >= 20 else ESTIMATES_INR["build_paid_searches"]


def run_estimate(kind: str, build: float = ESTIMATES_INR["build"]) -> float:
    if kind == RunKind.REVISION:
        return ESTIMATES_INR["revision"]
    if kind == RunKind.IMAGE:
        return ESTIMATES_INR["image"]
    return build


async def spent(db: AsyncSession, org_id: uuid.UUID | None = None) -> float:
    """What one workspace has spent; or, with no org_id, all workspaces that have a limit (admins don't count)."""
    q = select(func.coalesce(func.sum(Spend.amount_inr), 0.0))
    if org_id is not None:
        q = q.where(Spend.organization_id == org_id)
    else:
        q = q.join(Organization, Spend.organization_id == Organization.id).where(Organization.spend_limit_inr.is_not(None))
    return round(float(await db.scalar(q) or 0.0), 4)


async def reserved(db: AsyncSession, org_id: uuid.UUID | None = None) -> float:
    """What queued and running builds are still expected to cost: one workspace's, or (no org_id) all limited ones."""
    q = select(Run).join(Brand, Run.brand_id == Brand.id).where(Run.status.in_([RunStatus.QUEUED, RunStatus.RUNNING]))
    if org_id is not None:
        q = q.where(Brand.organization_id == org_id)
    else:
        q = q.join(Organization, Brand.organization_id == Organization.id).where(
            Organization.spend_limit_inr.is_not(None))
    build = await build_estimate(db)
    # A running build's finished steps are already in `spend`; only the rest of its estimate is still to come.
    return round(sum(max(run_estimate(r.kind, build) - run_cost_inr(r), 0.0) for r in (await db.execute(q)).scalars()), 4)


async def check(db: AsyncSession, org_id: uuid.UUID, estimate: float) -> None:
    """Raise OverBudget if an action expected to cost `estimate` would pass the workspace's limit, or the
    demo's total budget (everyone's spending together). Admin workspaces have no limit and don't count."""
    org = await db.get(Organization, org_id)
    if org is None or org.spend_limit_inr is None:
        return
    used = await spent(db, org_id)
    if used + await reserved(db, org_id) + estimate > org.spend_limit_inr:
        raise OverBudget(
            f"This would pass your ₹{org.spend_limit_inr:g} limit for the demo (₹{used:.2f} used so far, "
            "and builds in progress count too). Thanks for trying BuildSocial!")
    total = get_settings().total_limit_inr
    if await spent(db) + await reserved(db) + estimate > total:
        raise OverBudget("This demo's budget is used up for now, so new AI work is paused for everyone. "
                         "Thanks for trying BuildSocial!")


async def charge(db: AsyncSession, org_id: uuid.UUID, kind: SpendKind, ref_id: uuid.UUID | None,
                 cost: float, currency: str | None, web_searches: int = 0) -> None:
    """Record what one model step cost. Always recorded, even past the limit: the money is already spent."""
    if not cost and not web_searches:
        return
    db.add(Spend(organization_id=org_id, kind=kind, ref_id=ref_id, cost=round(cost, 6), currency=currency,
                 amount_inr=round(to_inr(cost, currency), 6), web_searches=web_searches))
    await db.flush()


async def org_of_brand(db: AsyncSession, brand_id: uuid.UUID) -> uuid.UUID | None:
    return await db.scalar(select(Brand.organization_id).where(Brand.id == brand_id))
