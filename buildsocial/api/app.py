"""The BuildSocial API (FastAPI).

Run:   uv run buildsocial api            (admins: API docs at http://localhost:5173/api/docs, through the app)
The API only reads and writes the database; slow work (pipeline runs) will be done by a
separate worker process (`buildsocial worker`), so every request returns quickly.
"""

from fastapi import Depends, FastAPI, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse

from buildsocial.api.deps import admin_user, current_user
from buildsocial.api.routes import (
    admin, assets, auth, brands, conversations, fonts, health, posts, runs, schedules, style,
)
from buildsocial.db.spend import OverBudget


async def over_budget(request: Request, exc: OverBudget) -> JSONResponse:
    # 402 Payment Required: the request was fine, but the workspace has used up its spending limit.
    return JSONResponse(status_code=402, content={"detail": str(exc)})


def create_app() -> FastAPI:
    app = FastAPI(
        title="BuildSocial API",
        version="0.1.0",
        description="Brands, pipeline runs and the post review queue. Sign in with Google first (POST "
        "/auth/google); each person works in their own workspace, with a spending limit on model calls.",
        docs_url=None, redoc_url=None, openapi_url=None,  # served below, to admins only
    )
    add_admin_docs(app)
    app.add_exception_handler(OverBudget, over_budget)
    app.include_router(health.router)  # open: health checks and sign-in work without a session
    app.include_router(auth.router)
    signed_in = [Depends(current_user)]  # everything else needs a signed-in user
    for module in (brands, assets, style, runs, posts, conversations, schedules, fonts, admin):
        app.include_router(module.router, dependencies=signed_in)
    return app


def add_admin_docs(app: FastAPI) -> None:
    """/docs and /openapi.json, for admins only: a public map of every route only helps people probing the site.

    Both use relative links, so they work at http://127.0.0.1:8000/docs and behind the web server at /api/docs.
    (`npm run gen:api` builds the frontend's types from app.openapi() directly, so it needs no sign-in.)
    """
    admins = [Depends(admin_user)]

    @app.get("/openapi.json", include_in_schema=False, dependencies=admins)
    async def openapi() -> JSONResponse:
        # "." = wherever this file was loaded from, so "Try it out" on /api/docs calls /api/... too.
        return JSONResponse({**app.openapi(), "servers": [{"url": "."}]})

    @app.get("/docs", include_in_schema=False, dependencies=admins)
    async def docs() -> HTMLResponse:
        return get_swagger_ui_html(openapi_url="openapi.json", title=f"{app.title} docs")


app = create_app()
