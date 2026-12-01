"""The card files are served and registered for every page."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, UrlManager
from homeassistant.setup import async_setup_component
import pytest

from custom_components.kodi_remote.frontend import (
    CARD_MODULES,
    STATIC_URL,
    WWW_DIR,
    async_register_frontend,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


@pytest.fixture(autouse=True)
async def _frontend_stub(hass: HomeAssistant) -> None:
    """Real http; a url manager in place of the frontend package (not installed in tests)."""
    assert await async_setup_component(hass, "http", {})
    hass.data[DATA_EXTRA_MODULE_URL] = UrlManager(lambda *_: None, [])


async def test_needs_frontend(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    del hass.data[DATA_EXTRA_MODULE_URL]
    assert not await async_register_frontend(hass)
    assert "not registered" in caplog.text
    # the failed call left no flag, so a later call (frontend loaded now) still registers
    hass.data[DATA_EXTRA_MODULE_URL] = UrlManager(lambda *_: None, [])
    assert await async_register_frontend(hass)


async def test_registers_modules_once(hass: HomeAssistant) -> None:
    assert await async_register_frontend(hass)
    assert await async_register_frontend(hass)
    urls = [u for u in hass.data[DATA_EXTRA_MODULE_URL].urls if STATIC_URL in u]
    assert len(urls) == len(CARD_MODULES)
    assert all("?v=" in u for u in urls)


async def test_card_files_exist() -> None:
    for name in CARD_MODULES:
        assert (WWW_DIR / name).is_file()


async def test_static_path_serves_card(hass: HomeAssistant, hass_client_no_auth) -> None:
    assert await async_register_frontend(hass)
    client = await hass_client_no_auth()
    response = await client.get(f"{STATIC_URL}/{CARD_MODULES[0]}")
    assert response.status == 200
    assert "kodi-media-card" in await response.text()


async def test_submodules_and_css_are_served_with_revalidation(
    hass: HomeAssistant, hass_client_no_auth
) -> None:
    assert await async_register_frontend(hass)
    client = await hass_client_no_auth()
    for path in ("card/now.js", "shared/tokens.css", "shared/components.css"):
        response = await client.get(f"{STATIC_URL}/{path}")
        assert response.status == 200, path
        assert response.headers["Cache-Control"] == "no-cache"


async def test_no_path_traversal(hass: HomeAssistant, hass_client_no_auth) -> None:
    assert await async_register_frontend(hass)
    client = await hass_client_no_auth()
    for path in ("..%2Fmanifest.json", "%2e%2e/manifest.json", "card", "missing.js"):
        assert (await client.get(f"{STATIC_URL}/{path}")).status in (400, 404), path
