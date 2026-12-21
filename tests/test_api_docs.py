"""/docs and /openapi.json are for admins only; the frontend's types still come from app.openapi() directly."""

from buildsocial.api.app import create_app
from tests.test_auth import browser, signed_in  # noqa: F401  (fixture)

DOCS = ["/docs", "/openapi.json"]


async def test_signed_out_visitors_get_no_route_map(browser):  # noqa: F811
    async with browser() as c:
        for url in DOCS + ["/redoc"]:
            assert (await c.get(url)).status_code in (401, 404), url


async def test_regular_users_cant_see_the_docs(browser):  # noqa: F811
    c = await signed_in(browser, "friend@example.com")
    for url in DOCS:
        assert (await c.get(url)).status_code == 403, url


async def test_admins_get_the_docs_with_relative_links(browser):  # noqa: F811
    c = await signed_in(browser, "admin@example.com")
    page = await c.get("/docs")
    assert page.status_code == 200 and "swagger" in page.text.lower()
    assert "url: 'openapi.json'" in page.text  # relative, so it also works at /api/docs
    spec = (await c.get("/openapi.json")).json()
    assert spec["servers"] == [{"url": "."}]
    assert "/brands" in spec["paths"] and "/docs" not in spec["paths"]


def test_frontend_types_still_build_without_signing_in():
    spec = create_app().openapi()  # what `npm run gen:api` uses
    assert "/posts" in spec["paths"] and "servers" not in spec
