"""Front-end registration: serve the cards and load them in every Home Assistant page.

The integration's `__init__.py` calls `async_register_frontend(hass)` once from
`async_setup` (it needs no config entry). The files live in `www/` and are
served under `/kodi_remote_static/` (docs/contracts.md, C4).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Final

from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, add_extra_js_url
from homeassistant.components.http import StaticPathConfig

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

STATIC_URL: Final = "/kodi_remote_static"
WWW_DIR: Final = Path(__file__).parent / "www"
#: Modules loaded on every page; each defines its card (and editor) element.
CARD_MODULES: Final = ("kodi-media-card.js",)

_FLAG: Final = f"{DOMAIN}_frontend_registered"


def _version() -> str:
    """Return the integration version, used to bust the browser cache."""
    manifest = Path(__file__).parent / "manifest.json"
    return str(json.loads(manifest.read_text(encoding="utf-8")).get("version", "0"))


def card_urls(version: str) -> list[str]:
    """Return the card module URLs with the cache-busting version."""
    return [f"{STATIC_URL}/{name}?v={version}" for name in CARD_MODULES]


async def async_register_frontend(hass: HomeAssistant) -> bool:
    """Serve `www/` and load the card modules. Safe to call more than once.

    The manifest must list `frontend` and `http` as dependencies, so both are
    loaded before this runs; returns False when they are not.
    """
    if hass.data.get(_FLAG):
        return True
    if getattr(hass, "http", None) is None or DATA_EXTRA_MODULE_URL not in hass.data:
        return False
    hass.data[_FLAG] = True
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL, str(WWW_DIR), cache_headers=False)]
    )
    version = await hass.async_add_executor_job(_version)
    for url in card_urls(version):
        add_extra_js_url(hass, url)
    return True
