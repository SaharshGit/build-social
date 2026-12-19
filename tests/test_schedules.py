"""Schedules: India-time timing, the API, and the worker starting builds when they come due.
Fake LLMs and a throwaway database: no API calls, no cost."""

import uuid
from datetime import datetime, timedelta, timezone

from buildsocial.db import schedules as schedule_ops
from buildsocial.db.models import Run, Schedule
from buildsocial.worker import process_one, start_due_schedules
from tests.test_api_runs import BRIEF, create_brand, happy_path, worker_deps

UTC = timezone.utc


def weekly(days, at):
    return Schedule(repeat="weekly", weekdays=days, time_of_day=at, time_zone="Asia/Kolkata")


def utc(*args):
    return datetime(*args, tzinfo=UTC)


# --- timing -----------------------------------------------------------------------------


def test_weekly_times_are_india_time():
    mon_wed_10am = weekly([0, 2], "10:00")  # 10:00 IST = 04:30 UTC; 2026-12-21 is a Monday
    assert schedule_ops.next_run(mon_wed_10am, utc(2026, 12, 21, 4, 0)) == utc(2026, 12, 21, 4, 30)
    assert schedule_ops.next_run(mon_wed_10am, utc(2026, 12, 21, 4, 30)) == utc(2026, 12, 23, 4, 30)  # strictly after
    assert schedule_ops.next_run(mon_wed_10am, utc(2026, 12, 24, 0, 0)) == utc(2026, 12, 28, 4, 30)  # into next week
    unsaved = Schedule(repeat="weekly", weekdays=[0], time_of_day="10:00")  # no zone set yet: India time
    assert schedule_ops.next_run(unsaved, utc(2026, 12, 21, 4, 0)) == utc(2026, 12, 21, 4, 30)


def test_a_late_evening_time_is_on_the_india_date():
    tue_1130pm = weekly([1], "23:30")  # Tuesday 23:30 IST = Tuesday 18:00 UTC
    assert schedule_ops.next_run(tue_1130pm, utc(2026, 12, 22, 17, 0)) == utc(2026, 12, 22, 18, 0)
    # 18:30 UTC Tuesday is already Wednesday in India: next Tuesday
    assert schedule_ops.next_run(tue_1130pm, utc(2026, 12, 22, 18, 30)) == utc(2026, 12, 29, 18, 0)


def test_a_one_off_runs_once():
    once = Schedule(repeat="once", run_at=utc(2026, 12, 25, 4, 30))
    assert schedule_ops.next_run(once, utc(2026, 12, 20)) == utc(2026, 12, 25, 4, 30)
    assert schedule_ops.next_run(once, utc(2026, 12, 25, 4, 30)) is None
    assert schedule_ops.next_run(Schedule(repeat="once", run_at=datetime(2026, 12, 25, 4, 30)), utc(2026, 12, 20))  # naive = UTC


# --- API --------------------------------------------------------------------------------


async def new_schedule(client, **timing):
    brand_id = await create_brand(client)
    body = {"brand_id": brand_id, "brief": BRIEF, **(timing or {"repeat": "weekly", "weekdays": [0, 3],
                                                                "time_of_day": "18:00"})}
    r = await client.post("/schedules", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_create_a_weekly_schedule(client):
    s = await new_schedule(client)
    assert s["name"] == BRIEF["topic"] and s["state"] == "active" and s["time_zone"] == "Asia/Kolkata"
    nxt = datetime.fromisoformat(s["next_run_at"]).astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert nxt > datetime.now(UTC) and nxt.weekday() in (0, 3) and (nxt.hour, nxt.minute) == (18, 0)
    assert s["last_run"] is None
    assert [x["id"] for x in (await client.get("/schedules")).json()] == [s["id"]]


async def test_a_one_off_without_an_offset_is_india_time(client):
    when = (datetime.now(UTC) + timedelta(days=2)).astimezone(timezone(timedelta(hours=5, minutes=30)))
    local = when.replace(tzinfo=None, microsecond=0).isoformat()
    s = await new_schedule(client, repeat="once", run_at=local)
    assert datetime.fromisoformat(s["next_run_at"]) == when.replace(microsecond=0)


async def test_bad_timing_and_unknown_brand_are_refused(client):
    brand_id = await create_brand(client)
    base = {"brand_id": brand_id, "brief": BRIEF}
    for timing in ({"repeat": "weekly", "weekdays": [], "time_of_day": "09:00"},
                   {"repeat": "weekly", "weekdays": [7], "time_of_day": "09:00"},
                   {"repeat": "weekly", "weekdays": [1], "time_of_day": "9am"},
                   {"repeat": "once"},
                   {"repeat": "once", "run_at": "2020-01-01T10:00:00+05:30"}):
        assert (await client.post("/schedules", json=base | timing)).status_code == 422, timing
    good = {"repeat": "weekly", "weekdays": [1], "time_of_day": "09:00"}
    assert (await client.post("/schedules", json=base | good | {"brand_id": str(uuid.uuid4())})).status_code == 404


async def test_edit_pause_resume_and_delete(client):
    s = await new_schedule(client)
    edited = await client.put(f"/schedules/{s['id']}", json={
        "brand_id": s["brand_id"], "name": "Weekend chai", "brief": BRIEF | {"topic": "weekend specials"},
        "repeat": "weekly", "weekdays": [5, 6, 5], "time_of_day": "08:15"})
    assert edited.json()["weekdays"] == [5, 6] and edited.json()["brief"]["topic"] == "weekend specials"

    paused = (await client.post(f"/schedules/{s['id']}/pause")).json()
    assert paused["state"] == "paused" and paused["next_run_at"] is None
    resumed = (await client.post(f"/schedules/{s['id']}/resume")).json()
    assert resumed["state"] == "active" and resumed["next_run_at"]

    assert (await client.delete(f"/schedules/{s['id']}")).status_code == 204
    assert (await client.get(f"/schedules/{s['id']}")).status_code == 404


# --- the worker -------------------------------------------------------------------------


async def make_due(db_maker, schedule_id, ago=timedelta(minutes=1)):
    async with db_maker() as db:
        s = await db.get(Schedule, uuid.UUID(schedule_id))
        s.next_run_at = datetime.now(UTC) - ago
        await db.commit()


async def test_a_due_schedule_queues_one_build_and_moves_on(client, db_maker):
    s = await new_schedule(client)
    logs: list[str] = []
    deps = worker_deps(db_maker, None, logs)
    assert await start_due_schedules(deps) == []  # not due yet

    await make_due(db_maker, s["id"], ago=timedelta(days=9))  # the worker was off: several times missed
    queued = await start_due_schedules(deps)
    assert len(queued) == 1  # one build, not one per missed time
    assert await start_due_schedules(deps) == []

    run = (await client.get(f"/runs/{queued[0]}")).json()
    assert run["trigger"] == "schedule" and run["schedule_id"] == s["id"] and run["status"] == "queued"
    after = (await client.get(f"/schedules/{s['id']}")).json()
    assert datetime.fromisoformat(after["next_run_at"]) > datetime.now(UTC)
    assert after["last_run"]["id"] == str(queued[0]) and after["last_run_at"]
    assert [r["id"] for r in (await client.get(f"/runs?schedule_id={s['id']}")).json()] == [str(queued[0])]
    assert "queued run" in logs[-1]


async def test_a_one_off_finishes_after_its_build(client, db_maker):
    when = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    s = await new_schedule(client, repeat="once", run_at=when)
    async with db_maker() as db:  # its time comes
        row = await db.get(Schedule, uuid.UUID(s["id"]))
        row.run_at = row.next_run_at = datetime.now(UTC) - timedelta(seconds=5)
        await db.commit()
    assert len(await start_due_schedules(worker_deps(db_maker, None))) == 1
    assert (await client.get(f"/schedules/{s['id']}")).json()["state"] == "finished"


async def test_paused_schedules_dont_run_and_run_now_keeps_the_next_time(client, db_maker):
    s = await new_schedule(client)
    await make_due(db_maker, s["id"])
    await client.post(f"/schedules/{s['id']}/pause")
    assert await start_due_schedules(worker_deps(db_maker, None)) == []

    await client.post(f"/schedules/{s['id']}/resume")
    before = (await client.get(f"/schedules/{s['id']}")).json()["next_run_at"]
    r = await client.post(f"/schedules/{s['id']}/run")
    assert r.status_code == 202 and r.json()["trigger"] == "schedule" and r.json()["schedule_id"] == s["id"]
    assert (await client.get(f"/schedules/{s['id']}")).json()["next_run_at"] == before


async def test_later_builds_are_told_the_openings_already_used(client, db_maker):
    s = await new_schedule(client)
    first = (await client.post(f"/schedules/{s['id']}/run")).json()
    client_for, _ = happy_path()
    await process_one(worker_deps(db_maker, client_for))  # builds the first post ("Baarish wali shaam?")
    assert (await client.get(f"/runs/{first['id']}")).json()["post_id"]
    assert (await client.get(f"/schedules/{s['id']}")).json()["last_run"]["post_status"] == "pending"
    assert first["brief"].get("notes") is None

    second = (await client.post(f"/schedules/{s['id']}/run")).json()
    assert '"Baarish wali shaam?"' in second["brief"]["notes"] and "different angle" in second["brief"]["notes"]


async def test_deleting_a_schedule_keeps_its_runs(client, db_maker):
    s = await new_schedule(client)
    run = (await client.post(f"/schedules/{s['id']}/run")).json()
    await client.delete(f"/schedules/{s['id']}")
    kept = (await client.get(f"/runs/{run['id']}")).json()
    assert kept["schedule_id"] is None and kept["trigger"] == "schedule"


async def test_a_schedule_that_cant_build_is_paused_with_the_reason(client, db_maker):
    s = await new_schedule(client)
    async with db_maker() as db:
        row = await db.get(Schedule, uuid.UUID(s["id"]))
        row.brief = {"topic": "x"}  # no platform: no longer a valid brief
        row.next_run_at = datetime.now(UTC) - timedelta(minutes=1)
        await db.commit()
    logs: list[str] = []
    assert await start_due_schedules(worker_deps(db_maker, None, logs)) == []
    async with db_maker() as db:
        row = await db.get(Schedule, uuid.UUID(s["id"]))
        assert not row.active and row.next_run_at is None and "ValidationError" in row.last_error
        assert (await db.execute(Run.__table__.select())).first() is None  # nothing half-queued
    assert "PAUSED" in logs[-1]
