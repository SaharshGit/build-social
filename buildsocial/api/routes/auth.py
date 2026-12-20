"""Sign in with Google.

1. The login page shows Google's button (it gets the client id from GET /auth/config).
2. Google signs the person in and gives the page an ID token: a short message, signed by Google, saying who they are.
3. The page sends it to POST /auth/google. We check Google's signature, that the token was made for OUR client id,
   that it hasn't expired, and that the email is allowed; then set our own session cookie (HttpOnly: page scripts
   can't read it; Secure: https only; SameSite=Lax: other sites can't send it).
4. Every other request carries the cookie; `current_user` (deps.py) looks it up.
"""

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from buildsocial.api.deps import SESSION_COOKIE, app_settings, current_user, get_db
from buildsocial.config import Settings
from buildsocial.db import users as user_ops
from buildsocial.db.models import User

router = APIRouter(prefix="/auth", tags=["sign-in"])

Verifier = Callable[[str, str], dict[str, Any]]


def _google_verify(credential: str, client_id: str) -> dict[str, Any]:
    from google.auth.transport import requests
    from google.oauth2 import id_token

    # Fetches Google's public keys (cached) and checks the signature, issuer, audience (our client id) and expiry.
    return id_token.verify_oauth2_token(credential, requests.Request(), client_id)


def token_verifier() -> Verifier:
    """Checks a Google ID token and returns its claims. Tests replace this with a fake."""
    return _google_verify


class AuthConfig(BaseModel):
    google_client_id: str


class GoogleSignIn(BaseModel):
    credential: str  # the ID token Google gave the page


class Usage(BaseModel):
    used_inr: float
    limit_inr: float | None  # None: no limit


class Me(BaseModel):
    email: str
    name: str
    picture: str | None
    is_admin: bool
    usage: Usage


async def _me(db: AsyncSession, user: User) -> Me:
    return Me(email=user.email, name=user.name, picture=user.picture, is_admin=user.is_admin,
              usage=Usage(**await user_ops.usage(db, user)))


@router.get("/config", response_model=AuthConfig)
async def auth_config(settings: Settings = Depends(app_settings)) -> AuthConfig:
    """What the login page needs to show Google's button."""
    return AuthConfig(google_client_id=settings.google_client_id)


@router.post("/google", response_model=Me)
async def sign_in_with_google(body: GoogleSignIn, response: Response, db: AsyncSession = Depends(get_db),
                              settings: Settings = Depends(app_settings),
                              verify: Verifier = Depends(token_verifier)) -> Me:
    if not settings.google_client_id:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Sign-in isn't set up (GOOGLE_CLIENT_ID is empty).")
    try:
        claims = await run_in_threadpool(verify, body.credential, settings.google_client_id)
    except ValueError:  # bad signature, wrong client id, expired...
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Google sign-in failed. Please try again.")
    email = claims.get("email", "")
    if not email or not claims.get("email_verified"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This Google account has no verified email.")
    if not settings.may_sign_in(email):
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            f"{email} isn't on the list for this demo.")
    user = await user_ops.sign_in(db, settings, claims)
    if user.blocked:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account has been blocked from the demo.")
    token = await user_ops.create_session(db, user, settings.session_days)
    response.set_cookie(SESSION_COOKIE, token, max_age=settings.session_days * 86_400, httponly=True,
                        secure=settings.cookie_secure, samesite="lax", path="/")
    return await _me(db, user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def sign_out(response: Response, db: AsyncSession = Depends(get_db),
                   token: str | None = Cookie(None, alias=SESSION_COOKIE),
                   settings: Settings = Depends(app_settings)) -> None:
    if token:
        await user_ops.end_session(db, token)
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, secure=settings.cookie_secure, samesite="lax")


@router.get("/me", response_model=Me)
async def me(db: AsyncSession = Depends(get_db), user: User = Depends(current_user)) -> Me:
    """Who is signed in and how much of their limit they've used. 401 if no one is."""
    return await _me(db, user)
