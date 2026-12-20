"""The prototype's spending limit: what each workspace's model calls cost, and stopping them at the limit.

Every model step writes a row to `spend` as soon as it finishes (builds step by step, chat replies,
photo and style readings). Before anything paid starts, `check` adds up:

    spent so far  +  what queued or running builds are still expected to cost  +  this action's estimate

and refuses (OverBudget) if that would pass the workspace's limit. Counting queued builds matters:
without it, someone could queue ten builds at once before the first one had cost anything.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from buildsocial.config import get_settings
from buildsocial.db.models import Brand, Organization, Run, RunKind, RunStatus, Spend, SpendKind

# What each action is expected to cost, in rupees, a little above what they cost in practice
# (an image post's build was about ₹3.1 on 2026-12-19).
ESTIMATES_INR = {
    "build_image": 4.0,
    "build_text": 2.0,
    "revision": 2.0,
    "image": 1.5,  # another layout for the same post
    SpendKind.CHAT: 0.3,
    SpendKind.PHOTO: 0.5,
    SpendKind.STYLE: 1.0,
}


class OverBudget(Exception):
    """The action would take the workspace past its spending limit."""


def to_inr(cost: float, currency: str | None) -> float:
    """A model price list's cost in rupees. Unknown currencies count as rupees (they're all INR or USD today)."""
    return cost * get_settings().usd_inr if (currency or "").upper() == "USD" else cost


def run_estimate(kind: str, brief: dict) -> float:
    if kind == RunKind.REVISION:
        return ESTIMATES_INR["revision"]
    if kind == RunKind.IMAGE:
        return ESTIMATES_INR["image"]
    return ESTIMATES_INR["build_image" if brief.get("format") == "single_image" else "build_text"]


def _run_cost_inr(run: Run) -> float:
    return sum(to_inr(v, c) for c, v in (run.cost or {}).items())


async def spent(db: AsyncSession, org_id: uuid.UUID) -> float:
    total = await db.scalar(select(func.coalesce(func.sum(Spend.amount_inr), 0.0)).where(Spend.organization_id == org_id))
    return round(float(total or 0.0), 4)


async def reserved(db: AsyncSession, org_id: uuid.UUID) -> float:
    """What the workspace's queued and running builds are still expected to cost."""
    runs = (await db.execute(
        select(Run).join(Brand, Run.brand_id == Brand.id)
        .where(Brand.organization_id == org_id, Run.status.in_([RunStatus.QUEUED, RunStatus.RUNNING]))
    )).scalars()
    # A running build's finished steps are already in `spend`; only the rest of its estimate is still to come.
    return round(sum(max(run_estimate(r.kind, r.brief) - _run_cost_inr(r), 0.0) for r in runs), 4)


async def check(db: AsyncSession, org_id: uuid.UUID, estimate: float) -> None:
    """Raise OverBudget if an action expected to cost `estimate` would pass the workspace's limit."""
    org = await db.get(Organization, org_id)
    if org is None or org.spend_limit_inr is None:
        return
    used = await spent(db, org_id)
    if used + await reserved(db, org_id) + estimate > org.spend_limit_inr:
        raise OverBudget(
            f"This would pass your ₹{org.spend_limit_inr:g} limit for the demo (₹{used:.2f} used so far, "
            "and builds in progress count too). Thanks for trying BuildSocial!")


async def charge(db: AsyncSession, org_id: uuid.UUID, kind: SpendKind, ref_id: uuid.UUID | None,
                 cost: float, currency: str | None) -> None:
    """Record what one model step cost. Always recorded, even past the limit: the money is already spent."""
    if not cost:
        return
    db.add(Spend(organization_id=org_id, kind=kind, ref_id=ref_id, cost=round(cost, 6), currency=currency,
                 amount_inr=round(to_inr(cost, currency), 6)))
    await db.flush()


async def org_of_brand(db: AsyncSession, brand_id: uuid.UUID) -> uuid.UUID | None:
    return await db.scalar(select(Brand.organization_id).where(Brand.id == brand_id))
