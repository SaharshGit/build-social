"""GET /fonts/css: brand-font previews served from our server, so visitors' browsers never call Google."""

import pytest

from buildsocial.api.deps import get_store
from buildsocial.api.routes import fonts as fonts_route
from buildsocial.harness.storage import MemoryStorage
from buildsocial.render.fonts import FontNotFound
from tests.test_auth import browser  # noqa: F401  (fixture)


@pytest.fixture
def fetched(client, monkeypatch):
    """Stands in for Google: records what was asked for; weights listed in `missing` don't exist."""
    calls: list[tuple[str, int]] = []
    missing: set[int] = set()

    async def fake_fetch(store, family, weight, client=None):
        calls.append((family, weight))
        if weight in missing:
            raise FontNotFound(f"no {family} {weight}")
        return f"@font-face {{ font-family: '{family}'; font-weight: {weight}; }}"

    monkeypatch.setattr(fonts_route, "fetch_font_css", fake_fetch)
    client._transport.app.dependency_overrides[get_store] = MemoryStorage
    return calls, missing


async def test_serves_both_weights_as_css(client, fetched):
    calls, _ = fetched
    r = await client.get("/fonts/css", params={"family": "  DM   Sans "})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/css")
    assert "private" in r.headers["cache-control"]
    assert calls == [("DM Sans", 400), ("DM Sans", 700)]  # the name is tidied before it goes anywhere
    assert "font-weight: 400" in r.text and "font-weight: 700" in r.text


async def test_a_family_with_one_weight_still_previews(client, fetched):
    _, missing = fetched
    missing.add(700)
    r = await client.get("/fonts/css", params={"family": "Lobster"})
    assert r.status_code == 200 and "font-weight: 400" in r.text and "700" not in r.text


async def test_a_weight_with_no_usable_file_is_skipped(client, fetched, monkeypatch):
    async def empty(store, family, weight, client=None):
        return ""
    monkeypatch.setattr(fonts_route, "fetch_font_css", empty)
    assert (await client.get("/fonts/css", params={"family": "Odd Font"})).status_code == 404


async def test_unknown_family_is_404(client, fetched):
    _, missing = fetched
    missing.update({400, 700})
    assert (await client.get("/fonts/css", params={"family": "No Such Font"})).status_code == 404


@pytest.mark.parametrize("family", ["Inter;}body{x", "../secrets", "Roboto&family=Evil", "", "x" * 61])
async def test_only_plain_family_names_reach_google(client, fetched, family):
    calls, _ = fetched
    assert (await client.get("/fonts/css", params={"family": family})).status_code == 422
    assert calls == []


async def test_signed_out_visitors_cant_use_it(browser):  # noqa: F811
    async with browser() as c:
        assert (await c.get("/fonts/css", params={"family": "Inter"})).status_code == 401
