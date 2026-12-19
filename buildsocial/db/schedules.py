"""Schedule operations: save schedules, work out when each next comes due, and start its builds.

A schedule is the New post form's brief, built again on a timetable. When one comes due, the worker calls
`start_due` and an ordinary pipeline run is queued (trigger "schedule"); the worker then builds it like any
other run. If the worker was off when a schedule was due, it builds ONE post when it comes back (not one per
missed time), and the next time is counted from then.
"""

import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from buildsocial.db.models import Brand, Organization, Post, Run, RunTrigger, Schedule, ScheduleRepeat
from buildsocial.db.runs import create_run, now
from buildsocial.schemas import PostBrief

DEFAULT_ZONE = "Asia/Kolkata"  # India time
RECENT_HOOKS = 5  # how many earlier openings a scheduled build is told to steer away from


def _utc(t: datetime) -> datetime:
    """SQLite (tests) hands datetimes back without their zone; everything is stored in UTC."""
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def next_run(s: Schedule, after: datetime) -> datetime | None:
    """The first time strictly after `after` when this schedule is due (UTC), or None if never again."""
    if s.repeat == ScheduleRepeat.ONCE:
        return s.run_at if s.run_at and _utc(s.run_at) > after else None
    if not s.weekdays or not s.time_of_day:
        return None
    zone = ZoneInfo(s.time_zone or DEFAULT_ZONE)  # the column default only fills in on insert
    hour, minute = (int(x) for x in s.time_of_day.split(":"))
    today = after.astimezone(zone).date()
    for days in range(8):  # within a week and a day, one of the chosen weekdays comes round
        day: date = today + timedelta(days=days)
        if day.weekday() in s.weekdays:
            when = datetime.combine(day, time(hour, minute), zone)
            if when > after:
                return when.astimezone(timezone.utc)
    return None


async def get_schedule(db: AsyncSession, org: Organization, schedule_id: uuid.UUID) -> Schedule | None:
    result = await db.execute(select(Schedule).where(Schedule.id == schedule_id, Schedule.organization_id == org.id))
    return result.scalar_one_or_none()


async def list_schedules(db: AsyncSession, org: Organization, brand_id: uuid.UUID | None = None) -> list[Schedule]:
    q = select(Schedule).where(Schedule.organization_id == org.id)
    if brand_id:
        q = q.where(Schedule.brand_id == brand_id)
    result = await db.execute(q.order_by(Schedule.created_at.desc()))
    return list(result.scalars())


async def save_schedule(db: AsyncSession, s: Schedule) -> Schedule:
    """Add or update: the next time is worked out again from now (paused schedules have none)."""
    s.next_run_at = next_run(s, now()) if s.active else None
    db.add(s)
    await db.flush()
    await db.refresh(s)
    return s


async def set_active(db: AsyncSession, s: Schedule, active: bool) -> Schedule:
    """Pause (no next time) or resume (next time from now: times missed while paused are skipped)."""
    s.active = active
    if active:
        s.last_error = None
    return await save_schedule(db, s)


async def delete_schedule(db: AsyncSession, s: Schedule) -> None:
    """Its runs and posts stay; they just no longer point at it."""
    await db.execute(update(Run).where(Run.schedule_id == s.id).values(schedule_id=None))
    await db.delete(s)
    await db.flush()


async def last_run(db: AsyncSession, s: Schedule) -> Run | None:
    result = await db.execute(select(Run).where(Run.schedule_id == s.id).order_by(Run.created_at.desc()).limit(1))
    return result.scalar_one_or_none()


async def recent_hooks(db: AsyncSession, s: Schedule, limit: int = RECENT_HOOKS) -> list[str]:
    """How this schedule's latest posts opened, newest first."""
    result = await db.execute(
        select(Post.draft).join(Run, Post.run_id == Run.id).where(Run.schedule_id == s.id)
        .order_by(Post.created_at.desc()).limit(limit)
    )
    return [d["hook"] for d in result.scalars() if d.get("hook")]


def with_variety(brief: PostBrief, hooks: list[str]) -> PostBrief:
    """The same brief every time drifts toward the same post, so name the openings already used."""
    if not hooks:
        return brief
    used = "; ".join(f'"{h}"' for h in hooks)
    ask = f"Earlier posts on this topic opened with: {used}. Take a different angle and a different opening."
    return brief.model_copy(update={"notes": f"{brief.notes}\n{ask}" if brief.notes else ask})


async def start_build(db: AsyncSession, s: Schedule) -> Run:
    """Queue one build of this schedule's brief now (also what "Run now" does). Doesn't move the next time."""
    brand = await db.get(Brand, s.brand_id)
    brief = with_variety(PostBrief.model_validate(s.brief), await recent_hooks(db, s))
    run = await create_run(db, brand, brief, trigger=RunTrigger.SCHEDULE)
    run.schedule_id = s.id
    s.last_run_at = now()
    await db.flush()
    return run


async def claim_due(db: AsyncSession, at: datetime) -> Schedule | None:
    """The most overdue active schedule, locked so another worker skips it (as claim_next_run does)."""
    result = await db.execute(
        select(Schedule)
        .where(Schedule.active.is_(True), Schedule.next_run_at.is_not(None), Schedule.next_run_at <= at)
        .order_by(Schedule.next_run_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    return result.scalar_one_or_none()


async def fire(db: AsyncSession, s: Schedule, at: datetime) -> Run:
    """A due schedule: queue its build and move it to its next time (counted from `at`, so missed times
    collapse into this one build)."""
    run = await start_build(db, s)
    s.next_run_at = next_run(s, at)
    await db.flush()
    return run


async def pause_with_error(db: AsyncSession, schedule_id: uuid.UUID, error: str) -> None:
    """It couldn't start a build (e.g. its brief no longer validates): stop it rather than retry every pass."""
    await db.execute(update(Schedule).where(Schedule.id == schedule_id).values(
        active=False, next_run_at=None, last_error=error[:2000]))
