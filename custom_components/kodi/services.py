"""The actions (services) of docs/contracts.md (C5): one function per action, run per entity.

They are entity services of the media player: Home Assistant resolves `entity_id`, device, area
or label to entities, and every function below runs on one entity, so a check made there holds
however the target was named. Actions with a response return `{entity_id: response}`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final

from homeassistant.components.media_player import DOMAIN as MEDIA_PLAYER_DOMAIN
from homeassistant.core import SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_platform_entity_service
import voluptuous as vol

from .const import CONF_SUBTITLE_TIMEOUT, DOMAIN, EVENT_CALL_METHOD_RESULT
from .entity import refusal
from .lib.admin import Admin
from .lib.exceptions import KodiRpcError
from .lib.library import SEARCH_KINDS
from .lib.models import MAX_REF_TEXT, MEDIA_REF_KINDS, MediaRef
from .websocket import _sign, _subtitle_timeout

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, ServiceCall

    from .media_player import KodiMediaPlayer

#: Fields that name the target of an entity service; they are not Kodi parameters.
TARGET_FIELDS: Final = frozenset({"entity_id", "device_id", "area_id", "floor_id", "label_id"})
MAX_TEXT: Final = 4096


def _whole(value: Any) -> int:
    """Accept a whole number: an int, or a text of digits (templates sometimes give those)."""
    if isinstance(value, bool):
        raise vol.Invalid("expected a whole number")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    raise vol.Invalid("expected a whole number")


def _text(low: int = 1, high: int = MAX_REF_TEXT) -> Any:
    """Accept a text of ``low`` to ``high`` characters; numbers and other types are refused."""
    return vol.All(str, vol.Length(min=low, max=high))


REF_FIELDS: Final = {
    vol.Optional("kind"): vol.In(sorted(MEDIA_REF_KINDS)),
    vol.Optional("id"): vol.All(_whole, vol.Range(min=0)),
    vol.Optional("file"): _text(),
    vol.Optional("path"): _text(),
}


def _ref(data: dict[str, Any]) -> MediaRef:
    try:
        return MediaRef(
            kind=data.get("kind"), id=data.get("id"), file=data.get("file"), path=data.get("path")
        )
    except ValueError as err:
        raise refusal("invalid_format", str(err)) from err


# --- call_method -----------------------------------------------------------------------


async def call_method(entity: KodiMediaPlayer, call: ServiceCall) -> dict[str, Any]:
    """Run any Kodi method (administrators only); answer, and fire the old event as well."""
    await entity.require_admin()
    data = {k: v for k, v in call.data.items() if k not in TARGET_FIELDS}
    method = data.pop("method")
    params = {**data.pop("params", {}), **data}  # as `kodi.call_method`: other fields are params
    event = {
        "entity_id": entity.entity_id,
        "input": {"method": method, "params": params},
    }
    try:
        async with entity.guard():
            result = await Admin(entity.client).raw(method, params or None)
    except HomeAssistantError as err:
        if isinstance(err.__cause__, KodiRpcError):
            entity.hass.bus.async_fire(
                EVENT_CALL_METHOD_RESULT,
                {
                    **event,
                    "result": {"code": err.__cause__.rpc_code, "message": err.__cause__.message},
                    "result_ok": False,
                },
                context=call.context,
            )
        raise
    entity.hass.bus.async_fire(
        EVENT_CALL_METHOD_RESULT,
        {**event, "result": result, "result_ok": True},
        context=call.context,
    )
    return {"result": result}


# --- play ------------------------------------------------------------------------------


async def play_item(entity: KodiMediaPlayer, call: ServiceCall) -> None:
    """Play a library item, a file or a folder."""
    ref = _ref(call.data)
    await entity.check_ref(ref)
    async with entity.guard():
        await entity.library.play(ref, call.data["mode"], call.data.get("resume"))


async def _core_ref(entity: KodiMediaPlayer, data: dict[str, Any]) -> MediaRef:
    """Resolve the built-in integration's fields (type, and an id or a name) to one item."""
    kind = str(data["media_type"]).lower()
    if kind not in MEDIA_REF_KINDS or kind not in SEARCH_KINDS:
        raise refusal("invalid_format", f"media_type {data['media_type']}")
    if (media_id := data.get("media_id")) is not None and str(media_id).isdigit():
        return MediaRef(kind=kind, id=int(media_id))
    name = data.get("media_name")
    if not name:
        raise refusal("invalid_format", "media_id or media_name")
    async with entity.guard():
        found = (await entity.library.search(name, [kind], 20))["results"][kind]
    artist = str(data.get("artist_name") or "").casefold()
    matches = [i for i in found if not artist or artist in (i.artist or "").casefold()]
    exact = [i for i in matches if i.title.casefold() == str(name).casefold()]
    if not (pick := (exact or matches)[:1]) or pick[0].id is None:
        raise refusal("not_found", str(name))
    return MediaRef(kind=kind, id=pick[0].id)


async def add_to_playlist(entity: KodiMediaPlayer, call: ServiceCall) -> None:
    """Put an item after the playing one, or at the end of the queue."""
    ref = await _core_ref(entity, call.data) if "media_type" in call.data else _ref(call.data)
    await entity.check_ref(ref)
    mode = "next" if call.data["position"] == "next" else "queue"
    async with entity.guard():
        await entity.library.play(ref, mode, None)


# --- keyboard, actions, windows --------------------------------------------------------


async def send_text(entity: KodiMediaPlayer, call: ServiceCall) -> None:
    """Type into Kodi's on-screen keyboard."""
    await entity.control("send_text", {"text": call.data["text"], "done": call.data["done"]})


async def execute_action(entity: KodiMediaPlayer, call: ServiceCall) -> None:
    """Send a Kodi action name (`Input.ExecuteAction`)."""
    await entity.execute_action(call.data["action"])


async def activate_window(entity: KodiMediaPlayer, call: ServiceCall) -> None:
    """Open a window of Kodi's own interface."""
    value: dict[str, Any] = {"window": call.data["window"]}
    if "parameters" in call.data:
        value["parameters"] = call.data["parameters"]
    await entity.control("activate_window", value)


# --- search and subtitles --------------------------------------------------------------


async def search(entity: KodiMediaPlayer, call: ServiceCall) -> dict[str, Any]:
    """Search the library by title (the answer of `kodi/search`)."""
    async with entity.guard(kick=False):
        answer = await entity.library.search(
            call.data["query"], call.data.get("kinds"), call.data["limit"]
        )
    results = {k: [i.to_dict() for i in v] for k, v in answer["results"].items()}
    for found in results.values():
        _sign(entity.hass, entity.entry.entry_id, found)
    return {**answer, "results": results}


async def search_subtitles(entity: KodiMediaPlayer, call: ServiceCall) -> dict[str, Any]:
    """Search every subtitle add-on for the playing video."""
    async with entity.guard(kick=False):
        return await entity.library.subtitles_search(
            call.data.get("languages") or None,
            call.data.get("addons"),
            _subtitle_timeout(
                call.data.get("timeout"), entity.entry.options.get(CONF_SUBTITLE_TIMEOUT)
            ),
        )


async def load_subtitle(entity: KodiMediaPlayer, call: ServiceCall) -> dict[str, Any]:
    """Load one result of `search_subtitles` into the player."""
    async with entity.guard():
        return await entity.library.subtitles_load(call.data["download"])


# --- registration ----------------------------------------------------------------------

PLAY_MODE: Final = vol.In(("now", "next", "queue"))
SERVICES: Final = {
    "call_method": (
        call_method,
        cv.make_entity_service_schema(
            {
                vol.Required("method"): _text(1, 100),
                vol.Optional("params"): dict,
            },
            extra=vol.ALLOW_EXTRA,
        ),
        SupportsResponse.OPTIONAL,
        True,
    ),
    "play_item": (
        play_item,
        {
            **REF_FIELDS,
            vol.Optional("mode", default="now"): PLAY_MODE,
            vol.Optional("resume"): vol.Any(None, bool),
        },
        SupportsResponse.NONE,
        False,
    ),
    "add_to_playlist": (
        add_to_playlist,
        {
            **REF_FIELDS,
            vol.Optional("position", default="end"): vol.In(("next", "end")),
            # The built-in integration's fields, so its calls keep working.
            vol.Optional("media_type"): _text(),
            vol.Optional("media_id"): vol.Any(_whole, _text()),
            vol.Optional("media_name"): _text(),
            vol.Optional("artist_name"): _text(),
        },
        SupportsResponse.NONE,
        False,
    ),
    "send_text": (
        send_text,
        {
            vol.Required("text"): _text(0, MAX_TEXT),
            vol.Optional("done", default=True): bool,
        },
        SupportsResponse.NONE,
        False,
    ),
    "execute_action": (
        execute_action,
        {vol.Required("action"): _text(1, 60)},
        SupportsResponse.NONE,
        False,
    ),
    "activate_window": (
        activate_window,
        {vol.Required("window"): _text(1, 100), vol.Optional("parameters"): [_text(0, 500)]},
        SupportsResponse.NONE,
        False,
    ),
    "search": (
        search,
        {
            vol.Required("query"): vol.All(str, vol.Strip, vol.Length(min=1, max=100)),
            vol.Optional("kinds"): [vol.In(SEARCH_KINDS)],
            vol.Optional("limit", default=20): vol.All(_whole, vol.Range(min=1, max=100)),
        },
        SupportsResponse.ONLY,
        False,
    ),
    "search_subtitles": (
        search_subtitles,
        {
            vol.Optional("languages"): [_text(1, 40)],
            vol.Optional("addons"): [_text(1, 100)],
            vol.Optional("timeout"): vol.All(_whole, vol.Range(min=5, max=60)),
        },
        SupportsResponse.ONLY,
        False,
    ),
    "load_subtitle": (
        load_subtitle,
        {vol.Required("download"): _text(1, 2048)},
        SupportsResponse.OPTIONAL,
        False,
    ),
}


@callback
def async_register_services(hass: HomeAssistant) -> None:
    """Register the actions once (entity services of the media player)."""
    for name, (func, schema, response, admin_only) in SERVICES.items():
        async_register_platform_entity_service(
            hass,
            DOMAIN,
            name,
            entity_domain=MEDIA_PLAYER_DOMAIN,
            schema=schema,
            func=func,
            supports_response=response,
            admin_only=admin_only,
        )
