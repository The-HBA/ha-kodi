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


async def test_needs_frontend(hass: HomeAssistant) -> None:
    del hass.data[DATA_EXTRA_MODULE_URL]
    assert not await async_register_frontend(hass)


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
