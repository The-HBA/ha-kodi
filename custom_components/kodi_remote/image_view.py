"""The signed picture proxy: Kodi's pictures for the browser, without Kodi's address or login."""

from __future__ import annotations

from datetime import timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import quote, unquote

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.components.http.auth import async_sign_path
from homeassistant.config_entries import ConfigEntryState
from yarl import URL

from .const import DOMAIN
from .lib import image_path
from .lib.client import KodiPayloadTooLarge
from .lib.exceptions import KodiAuthError, KodiError, KodiTimeoutError
from .lib.pictures import MAX_PICTURE_BYTES, Picture, sniff_image_type

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

IMAGE_URL: Final = "/api/kodi_remote/image/{entry_id}"
IMAGE_PATH: Final = "/api/kodi_remote/image/"
SIGN_FOR: Final = timedelta(hours=24)
MAX_URL_LENGTH: Final = 4096
HEADERS: Final = {
    "Cache-Control": "private, max-age=86400",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; sandbox",
}


def is_kodi_image(url: Any) -> bool:
    """Whether ``url`` is a Kodi ``image://`` URL and nothing else."""
    if not isinstance(url, str) or len(url) > MAX_URL_LENGTH:
        return False
    if not url.startswith("image://") or any(ord(c) < 32 or ord(c) == 127 for c in url):  # noqa: PLR2004
        return False
    return bool(unquote(url[len("image://") :]).strip(" /"))


def signed_picture_url(hass: HomeAssistant, entry_id: str, kodi_url: str | None) -> str | None:
    """Return the signed proxy path of a Kodi picture, or None when it is not one."""
    coordinator = hass.data.get(DOMAIN, {}).get(entry_id)
    if coordinator is None or not is_kodi_image(kodi_url):
        return None
    quoted = quote(str(kodi_url), safe="")

    def sign() -> str:
        # The link is cached and shared by every client, so it is signed with Home Assistant's
        # content user, never with the token of whoever happened to ask first.
        signed = async_sign_path(
            hass, f"{IMAGE_PATH}{entry_id}?u={quoted}", SIGN_FOR, use_content_user=True
        )
        # Home Assistant rebuilds the query with yarl, which leaves a "%3a" inside the Kodi URL
        # unescaped and so breaks the signature. Keep its signature, write the query ourselves.
        return f"{IMAGE_PATH}{entry_id}?u={quoted}&authSig={URL(signed).query['authSig']}"

    # Signing registers the URL: the proxy serves only URLs this integration handed out.
    return coordinator.signed_picture(str(kodi_url), sign)


def sign_state_art(hass: HomeAssistant, entry_id: str, state: dict[str, Any]) -> dict[str, Any]:
    """Replace the Kodi picture URLs in a `KodiState` dict by signed proxy paths (in place)."""
    item = (state.get("player") or {}).get("item")
    if item and isinstance(item.get("art"), dict):
        item["art"] = {
            key: signed_picture_url(hass, entry_id, url) for key, url in item["art"].items()
        }
    return state


async def _load(coordinator: Any, kodi_url: str) -> Picture | HTTPStatus:  # noqa: PLR0911
    """Return the picture from the cache or from Kodi, or the status to answer with."""
    if (picture := coordinator.pictures.get(kodi_url)) is not None:
        return picture
    try:
        fetched = await coordinator.client.get_bytes(
            image_path(kodi_url), max_bytes=MAX_PICTURE_BYTES
        )
    except KodiPayloadTooLarge:
        return HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    except KodiTimeoutError:
        return HTTPStatus.GATEWAY_TIMEOUT
    except KodiAuthError:
        coordinator.auth_failed = True
        return HTTPStatus.BAD_GATEWAY
    except KodiError:
        return HTTPStatus.BAD_GATEWAY
    if fetched is None:
        return HTTPStatus.NOT_FOUND
    body, content_type = fetched
    media_type = content_type.split(";")[0].strip().lower()
    if media_type in ("", "application/octet-stream"):
        media_type = sniff_image_type(body) or media_type  # Kodi names no type at all
    if not media_type.startswith("image/"):
        return HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    picture = Picture(body, media_type)
    coordinator.pictures.put(kodi_url, picture)
    return picture


class KodiImageView(HomeAssistantView):
    """The picture proxy; Home Assistant checks the signature (or the login)."""

    url = IMAGE_URL
    name = "api:kodi_remote:image"
    requires_auth = True

    async def get(self, request: web.Request, entry_id: str) -> web.Response:
        """Serve one picture from the entry's cache, or fetch it from Kodi."""
        hass: HomeAssistant = request.app["hass"]
        entry = hass.config_entries.async_get_entry(entry_id)
        coordinator = hass.data.get(DOMAIN, {}).get(entry_id)
        if entry is None or entry.state is not ConfigEntryState.LOADED or coordinator is None:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        kodi_url = request.query.get("u")
        if kodi_url is None or not is_kodi_image(kodi_url):
            return web.Response(status=HTTPStatus.BAD_REQUEST, text="not a Kodi image URL")
        if not coordinator.is_issued(kodi_url):  # Kodi's image:// wraps any address
            return web.Response(status=HTTPStatus.NOT_FOUND)
        picture = await _load(coordinator, kodi_url)
        if coordinator.auth_failed:
            coordinator.auth_failed = False
            entry.async_start_reauth(hass)
        if isinstance(picture, HTTPStatus):
            return web.Response(status=picture)
        return web.Response(body=picture.body, content_type=picture.content_type, headers=HEADERS)
