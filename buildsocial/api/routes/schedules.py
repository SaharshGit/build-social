"""Schedule endpoints: a post brief built again on a timetable. The worker starts each build when it's due;
these only save schedules, pause or resume them, and start a build now."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from buildsocial.api.deps import current_org, get_db
from buildsocial.api.schemas import SCHEDULE_ZONE, LastRun, RunOut, ScheduleIn, ScheduleOut
from buildsocial.db import brands as brand_ops
from buildsocial.db import runs as run_ops
from buildsocial.db import schedules as schedule_ops
from buildsocial.db.models import Organization, Post, Schedule

router = APIRouter(prefix="/schedules", tags=["schedules"])


async def _out(db: AsyncSession, s: Schedule) -> ScheduleOut:
    run = await schedule_ops.last_run(db, s)
    if run is None:
        return ScheduleOut.from_row(s)
    post_id = await run_ops.post_id_for(db, run)
    post = await db.get(Post, post_id) if post_id else None
    return ScheduleOut.from_row(s, LastRun(id=run.id, status=run.status, post_id=post_id,
                                           post_status=post.status if post else None, created_at=run.created_at))


async def _get(db: AsyncSession, org: Organization, schedule_id: uuid.UUID) -> Schedule:
    s = await schedule_ops.get_schedule(db, org, schedule_id)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "schedule not found")
    return s


async def _fill(db: AsyncSession, org: Organization, s: Schedule, body: ScheduleIn) -> Schedule:
    if await brand_ops.get_brand(db, org, body.brand_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "brand not found")
    s.organization_id, s.brand_id = org.id, body.brand_id
    s.name = (body.name or "").strip() or body.brief.topic[:200]
    s.brief = body.brief.model_dump(mode="json")
    s.repeat, s.run_at, s.weekdays, s.time_of_day = body.repeat, body.run_at, body.weekdays, body.time_of_day
    s.time_zone = SCHEDULE_ZONE
    return await schedule_ops.save_schedule(db, s)


@router.get("", response_model=list[ScheduleOut])
async def list_schedules(brand_id: uuid.UUID | None = None, db: AsyncSession = Depends(get_db),
                         org: Organization = Depends(current_org)):
    return [await _out(db, s) for s in await schedule_ops.list_schedules(db, org, brand_id)]


@router.post("", response_model=ScheduleOut, status_code=status.HTTP_201_CREATED)
async def create_schedule(body: ScheduleIn, db: AsyncSession = Depends(get_db),
                          org: Organization = Depends(current_org)) -> ScheduleOut:
    return await _out(db, await _fill(db, org, Schedule(active=True), body))


@router.get("/{schedule_id}", response_model=ScheduleOut)
async def get_schedule(schedule_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                       org: Organization = Depends(current_org)) -> ScheduleOut:
    return await _out(db, await _get(db, org, schedule_id))


@router.put("/{schedule_id}", response_model=ScheduleOut)
async def update_schedule(schedule_id: uuid.UUID, body: ScheduleIn, db: AsyncSession = Depends(get_db),
                          org: Organization = Depends(current_org)) -> ScheduleOut:
    """Replace the brief and timing; the next time is worked out again from now."""
    return await _out(db, await _fill(db, org, await _get(db, org, schedule_id), body))


@router.post("/{schedule_id}/pause", response_model=ScheduleOut)
async def pause_schedule(schedule_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                         org: Organization = Depends(current_org)) -> ScheduleOut:
    return await _out(db, await schedule_ops.set_active(db, await _get(db, org, schedule_id), False))


@router.post("/{schedule_id}/resume", response_model=ScheduleOut)
async def resume_schedule(schedule_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                          org: Organization = Depends(current_org)) -> ScheduleOut:
    """Times missed while paused are skipped: the next one is counted from now."""
    return await _out(db, await schedule_ops.set_active(db, await _get(db, org, schedule_id), True))


@router.post("/{schedule_id}/run", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def run_now(schedule_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                  org: Organization = Depends(current_org)) -> RunOut:
    """Queue one build of the schedule's brief now; its next scheduled time stays as it was."""
    return RunOut.from_row(await schedule_ops.start_build(db, await _get(db, org, schedule_id)))


@router.delete("/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(schedule_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                          org: Organization = Depends(current_org)) -> Response:
    """The posts it built stay."""
    await schedule_ops.delete_schedule(db, await _get(db, org, schedule_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
