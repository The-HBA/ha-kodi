"""Front-end registration: serve the cards and load them in every Home Assistant page.

The integration's `__init__.py` calls `async_register_frontend(hass)` once from
`async_setup` (it needs no config entry). The files live in `www/` and are
served under `/kodi_remote_static/` (docs/contracts.md, C4).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Final

from aiohttp import web
from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, add_extra_js_url
from homeassistant.components.http import HomeAssistantView

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

STATIC_URL: Final = "/kodi_remote_static"
WWW_DIR: Final = Path(__file__).parent / "www"
#: Modules loaded on every page; each defines its card (and editor) element.
CARD_MODULES: Final = ("kodi-media-card.js", "kodi-remote-card.js", "kodi-card.js")

_LOGGER = logging.getLogger(__name__)
_FLAG: Final = f"{DOMAIN}_frontend_registered"


def _version() -> str:
    """Return the integration version, used to bust the browser cache."""
    manifest = Path(__file__).parent / "manifest.json"
    return str(json.loads(manifest.read_text(encoding="utf-8")).get("version", "0"))


def card_urls(version: str) -> list[str]:
    """Return the card module URLs with the cache-busting version."""
    return [f"{STATIC_URL}/{name}?v={version}" for name in CARD_MODULES]


class _WwwView(HomeAssistantView):
    """Serve `www/`; every answer says `no-cache`, so a browser revalidates each file.

    The cards import submodules and CSS by relative URL, which a `?v=` query on the
    entry file cannot version; revalidation (ETag, 304) covers all of them.
    """

    url = STATIC_URL + "/{path:.+}"
    name = "kodi_remote:static"
    requires_auth = False

    async def get(self, request: web.Request, path: str) -> web.StreamResponse:  # noqa: ARG002
        """Return one file below `www/`, or 404."""
        root = WWW_DIR.resolve()
        file = (root / path).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            raise web.HTTPNotFound
        return web.FileResponse(file, headers={"Cache-Control": "no-cache"})


async def async_register_frontend(hass: HomeAssistant) -> bool:
    """Serve `www/` and load the card modules. Safe to call more than once.

    The manifest lists `frontend` and `http` in `after_dependencies`, so both are
    loaded before `async_setup` runs when they are in use; returns False (and logs a
    warning) when either is missing.
    """
    if hass.data.get(_FLAG):
        return True
    if getattr(hass, "http", None) is None or DATA_EXTRA_MODULE_URL not in hass.data:
        _LOGGER.warning(
            "The cards are not registered: the frontend or http component is not loaded"
        )
        return False
    hass.http.register_view(_WwwView())
    version = await hass.async_add_executor_job(_version)
    for url in card_urls(version):
        add_extra_js_url(hass, url)
    hass.data[_FLAG] = True
    return True
