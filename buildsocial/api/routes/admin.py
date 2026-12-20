"""Admin only: who has signed in and what each person's model calls have cost."""

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from buildsocial.api.deps import admin_user, get_db
from buildsocial.db import users as user_ops
from buildsocial.db.models import Organization

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(admin_user)])


class UserRow(BaseModel):
    email: str
    name: str
    is_admin: bool
    used_inr: float
    limit_inr: float | None
    created_at: datetime
    last_login_at: datetime | None


@router.get("/users", response_model=list[UserRow])
async def list_users(db: AsyncSession = Depends(get_db)) -> list[UserRow]:
    rows = []
    for user, used in await user_ops.all_users(db):
        org = await db.get(Organization, user.organization_id)
        rows.append(UserRow(email=user.email, name=user.name, is_admin=user.is_admin, used_inr=used,
                            limit_inr=org.spend_limit_inr, created_at=user.created_at,
                            last_login_at=user.last_login_at))
    return rows
