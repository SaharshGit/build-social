"""Brand-font previews without sending visitors to Google.

The Look & Feel page shows a brand's chosen Google Font in itself. Loading it straight from fonts.googleapis.com
would hand every visitor's IP address to Google (a GDPR problem in the EU). Instead the page asks us: the server
fetches the font once (the same code the image renderer uses), keeps it in storage, and serves it as CSS with the
font files inlined. Signed-in users only, so it can't be used as an open proxy.
"""

import re

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from buildsocial.api.deps import get_store
from buildsocial.harness.storage import Storage
from buildsocial.render.fonts import BROWSER_UA, FontNotFound, font_css as fetch_font_css

router = APIRouter(prefix="/fonts", tags=["fonts"])

# Google Fonts family names: letters, digits and spaces ("DM Sans", "Noto Serif 2"). Nothing else reaches Google.
_FAMILY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ]{0,59}$")
PREVIEW_WEIGHTS = [400, 700]


@router.get("/css", response_class=Response)
async def font_preview_css(family: str = Query(..., description="a Google Fonts family name, e.g. DM Sans"),
                            store: Storage = Depends(get_store)) -> Response:
    """@font-face CSS for a family (weights 400 and 700, Latin), with the font files inlined."""
    family = " ".join(family.split())
    if not _FAMILY.match(family):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not a font family name")
    parts = []
    try:
        async with httpx.AsyncClient(timeout=30, headers={"User-Agent": BROWSER_UA}) as client:
            for weight in PREVIEW_WEIGHTS:
                try:
                    css = await fetch_font_css(store, family, weight, client)
                except FontNotFound:
                    continue  # some families have only one weight; show what there is
                if css.strip():
                    parts.append(css)
    except httpx.HTTPError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "couldn't reach Google Fonts; try again")
    if not parts:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Google Fonts has no '{family}'")
    css = "\n".join(parts)
    # Fonts don't change: let the browser keep it for a week (private: the route needs a session).
    return Response(css, media_type="text/css", headers={"Cache-Control": "private, max-age=604800"})
