"""Things endpoints receive automatically ("dependencies" in FastAPI terms)."""

from collections.abc import AsyncIterator

from fastapi import Cookie, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from buildsocial.chat import ChatDeps
from buildsocial.config import Settings, get_settings
from buildsocial.db import users as user_ops
from buildsocial.db.models import Organization, User
from buildsocial.db.session import session
from buildsocial.harness.storage import Storage, get_storage
from buildsocial.harness.trace import tracer_for_storage
from buildsocial.photo_reading import ModelDeps


async def get_db() -> AsyncIterator[AsyncSession]:
    """One database session per request: committed if the request succeeds, rolled back if not.

    Tests replace this with a session on a throwaway database.
    """
    async with session() as s:
        yield s


SESSION_COOKIE = "buildsocial_session"


def app_settings() -> Settings:
    """Sign-in and spending settings. Tests replace this with their own."""
    return get_settings()


async def current_user(db: AsyncSession = Depends(get_db), settings: Settings = Depends(app_settings),
                       token: str | None = Cookie(None, alias=SESSION_COOKIE)) -> User:
    """The signed-in user, from the session cookie. 401 if there's no valid session.

    Blocking someone, or taking them off the allowlist, signs them out at once: both are checked on every request.
    """
    user = await user_ops.user_for_token(db, token) if token else None
    if user is None or user.blocked or not settings.may_sign_in(user.email):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in.")
    user.is_admin = settings.is_admin(user.email)  # follows the settings too
    return user


async def current_org(db: AsyncSession = Depends(get_db), user: User = Depends(current_user)) -> Organization:
    """The workspace the request works in: the signed-in user's own."""
    return await db.get(Organization, user.organization_id)


async def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an admin can do that.")
    return user


def get_store() -> Storage:
    """Where files (uploaded images) go: the configured bucket or folder. Tests use memory storage."""
    return get_storage()


def get_model_deps() -> ModelDeps:
    """Models for one-off model steps (e.g. reading an uploaded photo), traced like the chat's."""
    store = get_storage()
    return ModelDeps(tracer_for=lambda label: tracer_for_storage(store, label))


def get_chat_deps() -> ChatDeps:
    """The chat's LLM clients and tracing (traces go to the same local folder / bucket as the CLI's).

    Tests replace this with fake LLMs.
    """
    store = get_storage()
    return ChatDeps(tracer_for=lambda conversation_id: tracer_for_storage(store, f"chat_{str(conversation_id)[:8]}"))
