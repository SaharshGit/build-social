"""Admin only: who has signed in, what their model calls have cost, the demo's total budget, and blocking."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from buildsocial.api.deps import admin_user, app_settings, get_db
from buildsocial.config import Settings
from buildsocial.db import spend as spend_ops
from buildsocial.db import users as user_ops
from buildsocial.db.models import Organization, User

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(admin_user)])


class UserRow(BaseModel):
    id: uuid.UUID
    email: str
    name: str
    is_admin: bool
    blocked: bool
    used_inr: float
    limit_inr: float | None
    created_at: datetime
    last_login_at: datetime | None


class AdminOverview(BaseModel):
    users: list[UserRow]
    total_used_inr: float  # everyone with a limit together (admins don't count)
    total_limit_inr: float  # the demo's total budget


@router.get("/users", response_model=AdminOverview)
async def list_users(db: AsyncSession = Depends(get_db), settings: Settings = Depends(app_settings)) -> AdminOverview:
    rows = []
    for user, used in await user_ops.all_users(db):
        org = await db.get(Organization, user.organization_id)
        rows.append(UserRow(id=user.id, email=user.email, name=user.name, is_admin=user.is_admin,
                            blocked=user.blocked, used_inr=used, limit_inr=org.spend_limit_inr,
                            created_at=user.created_at, last_login_at=user.last_login_at))
    return AdminOverview(users=rows, total_used_inr=await spend_ops.spent(db),
                         total_limit_inr=settings.total_limit_inr)


async def _set_blocked(db: AsyncSession, user_id: uuid.UUID, blocked: bool) -> None:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found")
    if user.is_admin:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "an admin can't be blocked")
    await user_ops.set_blocked(db, user, blocked)


@router.post("/users/{user_id}/block", status_code=status.HTTP_204_NO_CONTENT)
async def block_user(user_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> None:
    """They're signed out at once and can't sign in again until unblocked. Their data stays."""
    await _set_blocked(db, user_id, True)


@router.post("/users/{user_id}/unblock", status_code=status.HTTP_204_NO_CONTENT)
async def unblock_user(user_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> None:
    await _set_blocked(db, user_id, False)
