"""Sign in with Google (with a fake token checker), separate workspaces, and the spending limit."""

import dataclasses
from datetime import datetime, timedelta, timezone

import pytest
import yaml
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from buildsocial.api.app import create_app
from buildsocial.api.deps import SESSION_COOKIE, app_settings, get_chat_deps, get_db
from buildsocial.api.routes.auth import token_verifier
from buildsocial.chat import ChatDeps
from buildsocial.db import brands as brand_ops
from buildsocial.db import runs as run_ops
from buildsocial.db.spend import ESTIMATES_INR
from buildsocial.db.models import Brand, LoginSession, Organization, Schedule, Spend, User
from buildsocial.schemas import BrandProfile
from buildsocial.worker import start_due_schedules
from buildsocial.config import Settings
from tests.conftest import TEST_SETTINGS
from tests.test_api_runs import BRIEF, EXAMPLES, INR, scripted, worker_deps

IMAGE_BRIEF = BRIEF | {"format": "single_image"}


def profile(name: str) -> dict:
    return yaml.safe_load((EXAMPLES / "brew-house.yaml").read_text()) | {"name": name}


def fake_verify(credential: str, client_id: str) -> dict:
    """Stands in for Google: the 'credential' is just the email, optionally with '|unverified'."""
    assert client_id == "test-client"
    if credential == "forged":
        raise ValueError("Could not verify token signature.")
    email, _, flag = credential.partition("|")
    return {"sub": f"sub-{email.lower()}", "email": email, "email_verified": flag != "unverified",
            "name": email.split("@")[0].title(), "picture": None}


@pytest.fixture
def browser(db_maker):
    """browser(): a new browser (its own cookie jar) talking to the app with real sign-in."""
    async def test_db():
        async with db_maker() as s:
            try:
                yield s
                await s.commit()
            except Exception:
                await s.rollback()
                raise

    app = create_app()
    app.dependency_overrides[get_db] = test_db
    app.dependency_overrides[app_settings] = lambda: TEST_SETTINGS
    app.dependency_overrides[token_verifier] = lambda: fake_verify
    def new():
        return AsyncClient(transport=ASGITransport(app=app), base_url="https://test")

    new.app = app
    return new


async def signed_in(browser, email: str) -> AsyncClient:
    c = browser()
    r = await c.post("/auth/google", json={"credential": email})
    assert r.status_code == 200, r.text
    return c


async def test_everything_needs_sign_in_except_health_and_config(browser):
    c = browser()
    for path in ("/brands", "/runs", "/posts", "/schedules", "/conversations", "/auth/me", "/admin/users"):
        assert (await c.get(path)).status_code == 401, path
    assert (await c.get("/health")).status_code == 200
    assert (await c.get("/auth/config")).json() == {"google_client_id": "test-client"}


async def test_sign_in_sets_a_safe_cookie_and_makes_a_workspace(browser, db_maker):
    c = browser()
    r = await c.post("/auth/google", json={"credential": "friend@example.com"})
    assert r.status_code == 200
    assert r.json()["usage"] == {"used_inr": 0.0, "limit_inr": 10.0} and not r.json()["is_admin"]
    cookie = r.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}=") and "HttpOnly" in cookie and "Secure" in cookie
    assert "samesite=lax" in cookie.lower()
    assert (await c.get("/auth/me")).json()["email"] == "friend@example.com"
    assert [b["name"] for b in (await c.get("/brands")).json()] == ["Brew House"]  # the example brand
    async with db_maker() as db:
        user = (await db.execute(select(User))).scalar_one()
        assert user.google_sub == "sub-friend@example.com" and user.last_login_at is not None
        token = cookie.split(";")[0].split("=", 1)[1]
        assert (await db.execute(select(LoginSession))).scalar_one().token_hash != token  # only the hash is kept

    # Signing in again finds the same user and workspace.
    again = await signed_in(browser, "Friend@Example.com")
    assert len((await again.get("/brands")).json()) == 1
    async with db_maker() as db:
        assert len((await db.execute(select(User))).scalars().all()) == 1


async def test_who_may_not_sign_in(browser, db_maker):
    c = browser()
    assert (await c.post("/auth/google", json={"credential": "stranger@example.com"})).status_code == 403
    assert (await c.post("/auth/google", json={"credential": "friend@example.com|unverified"})).status_code == 403
    assert (await c.post("/auth/google", json={"credential": "forged"})).status_code == 401
    async with db_maker() as db:
        assert (await db.execute(select(User))).first() is None


async def test_workspaces_are_separate_and_the_admin_keeps_the_old_data(browser, db_maker):
    async with db_maker() as db:  # made before sign-in existed
        org = await brand_ops.default_org(db)
        await brand_ops.create_brand(db, org, BrandProfile.model_validate(profile("Old Brand")))
        await db.commit()

    admin = await signed_in(browser, "admin@example.com")
    friend = await signed_in(browser, "friend@example.com")
    me = (await admin.get("/auth/me")).json()
    assert me["is_admin"] and me["usage"]["limit_inr"] is None
    assert [b["name"] for b in (await admin.get("/brands")).json()] == ["Old Brand"]
    friend_brand = (await friend.get("/brands")).json()[0]
    assert friend_brand["name"] == "Brew House"
    assert (await admin.get(f"/brands/{friend_brand['id']}")).status_code == 404  # not theirs

    users = (await admin.get("/admin/users")).json()["users"]
    assert {u["email"] for u in users} == {"admin@example.com", "friend@example.com"}
    assert (await friend.get("/admin/users")).status_code == 403


async def test_taking_someone_off_the_list_signs_them_out(browser):
    c = await signed_in(browser, "friend@example.com")
    browser.app.dependency_overrides[app_settings] = lambda: Settings(  # the list no longer has the friend
        google_client_id="test-client", allowed_emails=frozenset({"other@example.com"}),
        admin_emails=TEST_SETTINGS.admin_emails)
    assert (await c.get("/brands")).status_code == 401


async def test_sign_out_and_expired_sessions(browser, db_maker):
    c = await signed_in(browser, "friend@example.com")
    assert (await c.post("/auth/logout")).status_code == 204
    assert (await c.get("/auth/me")).status_code == 401

    c = await signed_in(browser, "friend@example.com")
    async with db_maker() as db:
        await db.execute(update(LoginSession).values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
        await db.commit()
    assert (await c.get("/auth/me")).status_code == 401


# --- The spending limit -----------------------------------------------------------------------------


async def _friend_brand(c) -> str:
    return (await c.get("/brands")).json()[0]["id"]


async def _org(db, email) -> Organization:
    user = (await db.execute(select(User).where(User.email == email))).scalar_one()
    return await db.get(Organization, user.organization_id)


async def test_queued_builds_count_against_the_limit(browser):
    c = await signed_in(browser, "friend@example.com")
    brand_id = await _friend_brand(c)
    start = lambda brief: c.post(f"/brands/{brand_id}/runs", json=brief)  # noqa: E731
    fits = int(TEST_SETTINGS.spend_limit_inr // ESTIMATES_INR["build"])  # nothing has cost anything yet
    for _ in range(fits):
        assert (await start(IMAGE_BRIEF)).status_code == 202
    refused = await start(BRIEF)
    assert refused.status_code == 402 and "₹10" in refused.json()["detail"]


async def test_costs_are_charged_in_rupees_and_then_block(browser, db_maker):
    c = await signed_in(browser, "friend@example.com")
    brand_id = await _friend_brand(c)
    run_id = (await c.post(f"/brands/{brand_id}/runs", json=BRIEF)).json()["id"]
    async with db_maker() as db:  # the worker finishing a step that cost 11 cents
        run = await run_ops.claim_next_run(db)
        await run_ops.record_progress(db, run.id, "strategy", {"cost": 0.11, "currency": "USD"})
        await run_ops.finish_run(db, run.id, None)
        await db.commit()
        spend = (await db.execute(select(Spend))).scalar_one()
        assert str(spend.ref_id) == run_id and spend.amount_inr == pytest.approx(9.9)  # at ₹90 a dollar
    assert (await c.get("/auth/me")).json()["usage"]["used_inr"] == pytest.approx(9.9)
    assert (await c.post(f"/brands/{brand_id}/runs", json=BRIEF)).status_code == 402  # 9.9 + 1 > 10
    # The admin has no limit.
    admin = await signed_in(browser, "admin@example.com")
    admin_brand = (await admin.post("/brands", json=profile("Admin cafe"))).json()["id"]
    for _ in range(5):
        assert (await admin.post(f"/brands/{admin_brand}/runs", json=IMAGE_BRIEF)).status_code == 202


async def test_chat_is_charged_and_says_when_the_limit_is_reached(browser, db_maker):
    c = await signed_in(browser, "friend@example.com")
    client_for, queues = scripted(chat=['{"action": "answer", "reply": "Hi there!"}'])
    browser.app.dependency_overrides[get_chat_deps] = lambda: ChatDeps(client_for=client_for, pricing_for=lambda n: INR)
    conv = (await c.post("/conversations", json={})).json()
    reply = (await c.post(f"/conversations/{conv['id']}/messages", json={"text": "hello"})).json()
    assert reply["assistant"]["content"] == "Hi there!"
    async with db_maker() as db:
        assert (await db.execute(select(Spend.kind))).scalars().all() == ["chat"]
        org = await _org(db, "friend@example.com")
        db.add(Spend(organization_id=org.id, kind="build", amount_inr=9.9, cost=9.9, currency="INR"))
        await db.commit()
    reply = (await c.post(f"/conversations/{conv['id']}/messages", json={"text": "hello again"})).json()
    assert "₹10 limit" in reply["assistant"]["content"] and queues["chat"] == []  # the model wasn't called


async def test_a_schedule_pauses_when_its_owner_runs_out(browser, db_maker):
    c = await signed_in(browser, "friend@example.com")
    body = {"brand_id": await _friend_brand(c), "brief": BRIEF, "repeat": "weekly", "weekdays": [0],
            "time_of_day": "09:00"}
    s = (await c.post("/schedules", json=body)).json()
    async with db_maker() as db:
        org = await _org(db, "friend@example.com")
        db.add(Spend(organization_id=org.id, kind="build", amount_inr=9.5, cost=9.5, currency="INR"))
        await db.execute(update(Schedule).values(next_run_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
        await db.commit()
    assert await start_due_schedules(worker_deps(db_maker, None)) == []
    paused = (await c.get(f"/schedules/{s['id']}")).json()
    assert paused["state"] == "paused" and paused["last_error"].startswith("This would pass your ₹10 limit")


async def test_new_users_get_only_the_fictional_example(db_maker):
    from buildsocial.db import users as user_ops

    async with db_maker() as db:
        user = await user_ops.sign_in(db, TEST_SETTINGS, {"sub": "s", "email": "friend@example.com", "name": "F"})
        names = (await db.execute(select(Brand.name).where(Brand.organization_id == user.organization_id))).scalars()
        assert list(names) == ["Brew House"]


async def test_with_no_allowlist_anyone_may_sign_in(browser):
    browser.app.dependency_overrides[app_settings] = lambda: Settings(
        google_client_id="test-client", admin_emails=frozenset({"admin@example.com"}))
    c = await signed_in(browser, "anyone@example.com")
    assert (await c.get("/auth/me")).json()["usage"]["limit_inr"] == 10.0


async def test_the_demo_has_a_total_budget(browser, db_maker, monkeypatch):
    from buildsocial.db import spend as spend_ops

    small = dataclasses.replace(TEST_SETTINGS, total_limit_inr=12.0)
    monkeypatch.setattr(spend_ops, "get_settings", lambda: small)
    browser.app.dependency_overrides[app_settings] = lambda: small
    friend = await signed_in(browser, "friend@example.com")
    admin = await signed_in(browser, "admin@example.com")
    async with db_maker() as db:  # someone else has spent ₹11.5 of the ₹12 total; the admin's spending doesn't count
        other = Organization(name="Other", spend_limit_inr=10.0)
        db.add(other)
        await db.flush()
        db.add(Spend(organization_id=other.id, kind="build", amount_inr=11.5, cost=11.5, currency="INR"))
        db.add(Spend(organization_id=(await _org(db, "admin@example.com")).id, kind="build", amount_inr=50.0,
                     cost=50.0, currency="INR"))
        await db.commit()
    brand_id = await _friend_brand(friend)
    refused = await friend.post(f"/brands/{brand_id}/runs", json=BRIEF)  # 11.5 + 1 > 12, though the friend spent ₹0
    assert refused.status_code == 402 and "demo's budget is used up" in refused.json()["detail"]
    overview = (await admin.get("/admin/users")).json()
    assert overview["total_used_inr"] == 11.5 and overview["total_limit_inr"] == 12.0
    admin_brand = (await admin.post("/brands", json=profile("Admin cafe"))).json()["id"]
    assert (await admin.post(f"/brands/{admin_brand}/runs", json=BRIEF)).status_code == 202  # admins: no limit


async def test_an_admin_can_block_and_unblock_someone(browser):
    friend = await signed_in(browser, "friend@example.com")
    admin = await signed_in(browser, "admin@example.com")
    users = {u["email"]: u for u in (await admin.get("/admin/users")).json()["users"]}
    friend_id, admin_id = users["friend@example.com"]["id"], users["admin@example.com"]["id"]

    assert (await admin.post(f"/admin/users/{friend_id}/block")).status_code == 204
    assert (await friend.get("/brands")).status_code == 401  # signed out at once
    again = await browser().post("/auth/google", json={"credential": "friend@example.com"})
    assert again.status_code == 403 and "blocked" in again.json()["detail"]
    assert (await admin.post(f"/admin/users/{admin_id}/block")).status_code == 422
    assert (await friend.post(f"/admin/users/{admin_id}/block")).status_code == 401

    assert (await admin.post(f"/admin/users/{friend_id}/unblock")).status_code == 204
    assert (await signed_in(browser, "friend@example.com")).is_closed is False
