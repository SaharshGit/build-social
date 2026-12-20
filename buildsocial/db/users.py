"""People who sign in with Google, their workspaces, and their sign-in sessions.

First sign-in: a `users` row from what Google says about the account, plus a workspace of their own with a
fictional example brand to try. The first admin to sign in takes over the existing default workspace instead,
so the brands and posts made before sign-in existed stay theirs.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from buildsocial.config import Settings
from buildsocial.db import brands as brand_ops
from buildsocial.db import spend as spend_ops
from buildsocial.db.models import LoginSession, Organization, Spend, User
from buildsocial.schemas import BrandProfile

# New workspaces start with this brand, so there's something to try at once. It's fictional on purpose:
# the other examples describe real companies and are for local development only.
EXAMPLE_BRANDS = [Path(__file__).resolve().parents[2] / "examples" / "brew-house.yaml"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _unclaimed_default_org(db: AsyncSession) -> Organization | None:
    """The workspace from before sign-in existed (the oldest one), if no one uses it yet."""
    org = (await db.execute(select(Organization).order_by(Organization.created_at).limit(1))).scalar_one_or_none()
    if org is None or await db.scalar(select(func.count()).select_from(User).where(User.organization_id == org.id)):
        return None
    return org


async def _new_workspace(db: AsyncSession, name: str) -> Organization:
    org = Organization(name=f"{name}'s workspace"[:200])
    db.add(org)
    await db.flush()
    for path in EXAMPLE_BRANDS:
        if path.exists():
            await brand_ops.create_brand(db, org, BrandProfile.model_validate(yaml.safe_load(path.read_text())))
    return org


async def sign_in(db: AsyncSession, settings: Settings, google: dict) -> User:
    """The user for a verified Google ID token's claims (created on first sign-in), kept up to date."""
    email = google["email"].lower()
    name = google.get("name") or email.split("@")[0]
    admin = settings.is_admin(email)
    user = (await db.execute(select(User).where(User.google_sub == google["sub"]))).scalar_one_or_none()
    if user is None:  # (Google's id for an account doesn't change; matching the email too is just a safety net)
        user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if user is not None:
            user.google_sub = google["sub"]
    if user is None:
        org = (await _unclaimed_default_org(db) if admin else None) or await _new_workspace(db, name)
        user = User(google_sub=google["sub"], email=email, organization_id=org.id)
        db.add(user)
    user.email, user.name, user.picture = email, name, google.get("picture")
    user.is_admin, user.last_login_at = admin, _now()
    org = await db.get(Organization, user.organization_id)
    org.spend_limit_inr = None if admin else settings.spend_limit_inr  # follows the settings at each sign-in
    await db.flush()
    return user


async def create_session(db: AsyncSession, user: User, days: int) -> str:
    """A new random session token for the cookie. Only its hash is stored."""
    token = secrets.token_urlsafe(32)
    db.add(LoginSession(token_hash=_hash(token), user_id=user.id, expires_at=_now() + timedelta(days=days)))
    await db.flush()
    return token


async def user_for_token(db: AsyncSession, token: str) -> User | None:
    row = await db.get(LoginSession, _hash(token))
    if row is None:
        return None
    expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)  # SQLite
    if expires < _now():
        await db.delete(row)
        return None
    return await db.get(User, row.user_id)


async def end_session(db: AsyncSession, token: str) -> None:
    await db.execute(delete(LoginSession).where(LoginSession.token_hash == _hash(token)))


async def usage(db: AsyncSession, user: User) -> dict:
    """What the user's workspace has spent, against its limit (None = no limit)."""
    org = await db.get(Organization, user.organization_id)
    return {"used_inr": await spend_ops.spent(db, org.id), "limit_inr": org.spend_limit_inr}


async def set_blocked(db: AsyncSession, user: User, blocked: bool) -> None:
    """Block or unblock someone. Blocking also ends their sessions."""
    user.blocked = blocked
    if blocked:
        await db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    await db.flush()


async def all_users(db: AsyncSession) -> list[tuple[User, float]]:
    """Every user with what their workspace has spent, newest sign-in first (for the admin page)."""
    totals = (select(Spend.organization_id, func.sum(Spend.amount_inr).label("total"))
              .group_by(Spend.organization_id).subquery())
    rows = await db.execute(
        select(User, func.coalesce(totals.c.total, 0.0))
        .outerjoin(totals, totals.c.organization_id == User.organization_id)
        .order_by(User.last_login_at.desc().nulls_last()))
    return [(u, round(float(t), 4)) for u, t in rows.all()]
