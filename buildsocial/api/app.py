"""The BuildSocial API (FastAPI).

Run:   uv run buildsocial api            (then open http://127.0.0.1:8000/docs)
The API only reads and writes the database; slow work (pipeline runs) will be done by a
separate worker process (`buildsocial worker`), so every request returns quickly.
"""

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from buildsocial.api.deps import current_user
from buildsocial.api.routes import (
    admin, assets, auth, brands, conversations, health, posts, runs, schedules, style,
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
    )
    app.add_exception_handler(OverBudget, over_budget)
    app.include_router(health.router)  # open: health checks and sign-in work without a session
    app.include_router(auth.router)
    signed_in = [Depends(current_user)]  # everything else needs a signed-in user
    for module in (brands, assets, style, runs, posts, conversations, schedules, admin):
        app.include_router(module.router, dependencies=signed_in)
    return app


app = create_app()
