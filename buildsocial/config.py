"""Settings for sign-in and the spending limit, read from the environment (.env locally, secrets on the server).

    GOOGLE_CLIENT_ID              the OAuth "Web application" client id (not a secret; the login page uses it too)
    BUILDSOCIAL_ALLOWED_EMAILS    who may sign in, comma separated. Empty (default): anyone with a Google account
    BUILDSOCIAL_ADMIN_EMAILS      admins: may always sign in, see every user's spend, and have no spending limit
    BUILDSOCIAL_SPEND_LIMIT_INR   the most one person's model calls may cost in total (default 10)
    BUILDSOCIAL_TOTAL_LIMIT_INR   the most everyone's model calls together may cost (default 500; admins don't count)
    BUILDSOCIAL_USD_INR           rupees per dollar, for models priced in dollars (default 90)
    BUILDSOCIAL_FREE_WEB_SEARCHES Gemini web searches a month the server counts as free (default 4000). Google gives
                                  5,000 a month free per project; the rest is left for local development, which uses
                                  the same project but which the server can't see
    BUILDSOCIAL_COOKIE_SECURE     1 (default): the session cookie is only sent over https. 0 for plain http.
"""

import os
from dataclasses import dataclass, field
from functools import lru_cache


def _emails(value: str | None) -> frozenset[str]:
    return frozenset(e.strip().lower() for e in (value or "").split(",") if e.strip())


@dataclass(frozen=True)
class Settings:
    google_client_id: str = ""
    allowed_emails: frozenset[str] = field(default_factory=frozenset)
    admin_emails: frozenset[str] = field(default_factory=frozenset)
    spend_limit_inr: float = 10.0
    total_limit_inr: float = 500.0
    usd_inr: float = 90.0
    free_web_searches: int = 4000
    cookie_secure: bool = True
    session_days: int = 7

    def may_sign_in(self, email: str) -> bool:
        """Anyone, unless an allowlist is set (admins are always let in)."""
        email = email.lower()
        return not self.allowed_emails or email in self.allowed_emails or email in self.admin_emails

    def is_admin(self, email: str) -> bool:
        return email.lower() in self.admin_emails


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    from dotenv import load_dotenv

    load_dotenv()
    env = os.environ.get
    return Settings(
        google_client_id=env("GOOGLE_CLIENT_ID", "").strip(),
        allowed_emails=_emails(env("BUILDSOCIAL_ALLOWED_EMAILS")),
        admin_emails=_emails(env("BUILDSOCIAL_ADMIN_EMAILS")),
        spend_limit_inr=float(env("BUILDSOCIAL_SPEND_LIMIT_INR", "10")),
        total_limit_inr=float(env("BUILDSOCIAL_TOTAL_LIMIT_INR", "500")),
        usd_inr=float(env("BUILDSOCIAL_USD_INR", "90")),
        free_web_searches=int(env("BUILDSOCIAL_FREE_WEB_SEARCHES", "4000")),
        cookie_secure=env("BUILDSOCIAL_COOKIE_SECURE", "1").strip() != "0",
    )
