"""Websocket commands of docs/contracts.md (C1): one handler per command, in one registry.

To add a command: write ``async def handler(hass, connection, msg, entry)`` and put
``@command("kodi_remote/<name>", {<fields>}, access="user" | "admin" | "always_admin")`` above
it. The wrapper finds the box (``entry_id`` or ``device_id``), checks access, and turns Kodi
errors into the shared error codes; handlers just do the work and call ``connection.send_result``.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final
import weakref

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .const import CONF_OPEN_ADMIN, CONF_SUBTITLE_TIMEOUT, DEFAULT_SUBTITLE_TIMEOUT, DOMAIN
from .image_view import sign_state_art, signed_picture_url
from .lib.admin import ADDON_CONTENT, SYSTEM_CALLS, Admin
from .lib.control import ACTIONS, perform
from .lib.exceptions import KodiAuthError, KodiError
from .lib.home import clean_layout, system_targets
from .lib.library import (
    PLAY_MODES,
    SEARCH_KINDS,
    SORT_FIELDS,
    Library,
    LibraryError,
    is_system_path,
    ref_is_system,
)
from .lib.models import HomeLayout, MediaRef
from .lib.settings import LEVELS, Settings

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from .coordinator import KodiCoordinator

type Handler = Callable[
    [HomeAssistant, websocket_api.ActiveConnection, dict[str, Any], ConfigEntry], Awaitable[None]
]

USER: Final = "user"
ADMIN: Final = "admin"
ALWAYS_ADMIN: Final = "always_admin"
REGISTERED: Final = f"{DOMAIN}_websocket_registered"

TARGET: Final = {vol.Optional("entry_id"): str, vol.Optional("device_id"): str}


@dataclass(frozen=True, slots=True)
class Command:
    """One registered command."""

    type: str
    schema: dict[Any, Any]
    handler: Handler
    access: str = USER


COMMANDS: dict[str, Command] = {}


def command(
    type_: str, schema: dict[Any, Any] | None = None, *, access: str = USER
) -> Callable[[Handler], Handler]:
    """Register a handler under a command type."""

    def register(handler: Handler) -> Handler:
        COMMANDS[type_] = Command(type_, schema or {}, handler, access)
        return handler

    return register


# --- shared helpers --------------------------------------------------------------------


def coordinator_of(hass: HomeAssistant, entry: ConfigEntry) -> KodiCoordinator:
    """Return the coordinator of a loaded entry."""
    return hass.data[DOMAIN][entry.entry_id]


def find_entry(hass: HomeAssistant, msg: dict[str, Any]) -> ConfigEntry | None:
    """Return the loaded Kodi Remote entry that ``entry_id`` or ``device_id`` names."""
    entry_id = msg.get("entry_id")
    if entry_id is None and (device_id := msg.get("device_id")):
        device = dr.async_get(hass).async_get(device_id)
        entry_id = next(
            (
                e
                for e in (device.config_entries if device else ())
                if (c := hass.config_entries.async_get_entry(e)) and c.domain == DOMAIN
            ),
            None,
        )
    entry = hass.config_entries.async_get_entry(entry_id) if entry_id else None
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        return None
    return entry


def is_allowed(connection: websocket_api.ActiveConnection, entry: ConfigEntry, access: str) -> bool:
    """Whether the user of this connection may use a command of this access level."""
    if access == USER:
        return True
    user = connection.user
    if user is not None and user.is_admin:
        return True
    return access == ADMIN and bool(entry.options.get(CONF_OPEN_ADMIN, False))


def _wrap(spec: Command) -> websocket_api.WebSocketCommandHandler:
    @websocket_api.async_response
    async def handle(
        hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
    ) -> None:
        has_entry, has_device = "entry_id" in msg, "device_id" in msg
        if has_entry == has_device:
            connection.send_error(
                msg["id"],
                websocket_api.ERR_INVALID_FORMAT,
                "give exactly one of entry_id, device_id",
            )
            return
        entry = find_entry(hass, msg)
        if entry is None:
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "no such Kodi box")
            return
        if not is_allowed(connection, entry, spec.access):
            connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "administrators only")
            return
        try:
            await spec.handler(hass, connection, msg, entry)
        except KodiError as err:
            if isinstance(err, KodiAuthError):
                entry.async_start_reauth(hass)
            connection.send_error(msg["id"], err.code, err.message)

    return handle


def async_register_commands(hass: HomeAssistant) -> None:
    """Register every command once."""
    if hass.data.get(REGISTERED):
        return
    hass.data[REGISTERED] = True
    for spec in COMMANDS.values():
        schema = websocket_api.BASE_COMMAND_MESSAGE_SCHEMA.extend(
            {vol.Required("type"): spec.type, **TARGET, **spec.schema}
        )
        websocket_api.async_register_command(hass, spec.type, _wrap(spec), schema)


# --- commands --------------------------------------------------------------------------


@command("kodi_remote/subscribe")
async def subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Send the full `KodiState` now and after every change."""
    coordinator = coordinator_of(hass, entry)

    def send() -> None:
        state = sign_state_art(hass, entry.entry_id, coordinator.data.to_dict())
        connection.send_message(websocket_api.event_message(msg["id"], {"state": state}))

    remove_listener = coordinator.async_add_listener(send)
    release = coordinator.async_subscribe()

    def unsubscribe() -> None:
        remove_listener()
        release()

    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])
    send()


@command(
    "kodi_remote/control",
    {vol.Required("action"): vol.In(sorted(ACTIONS)), vol.Optional("value"): object},
)
async def control(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Run one action of the fixed list."""
    coordinator = coordinator_of(hass, entry)
    try:
        await perform(coordinator.client, msg["action"], msg.get("value"))
    finally:
        coordinator.async_kick()
    connection.send_result(msg["id"], {})


# --- search, browse, play (P2.S3) ------------------------------------------------------

_LIBRARIES: weakref.WeakKeyDictionary[Any, Library] = weakref.WeakKeyDictionary()
SORT: Final = vol.Schema(
    {
        vol.Required("by"): vol.In(SORT_FIELDS),
        vol.Optional("order", default="asc"): vol.In(("asc", "desc")),
    }
)
BROWSE_FILTER: Final = vol.Schema(
    {vol.Optional("text"): str, vol.Optional("watched"): bool}, extra=vol.PREVENT_EXTRA
)


def library_of(hass: HomeAssistant, entry: ConfigEntry) -> Library:
    """Return the library of one box (it holds the 60 s folder copies)."""
    coordinator = coordinator_of(hass, entry)
    if (library := _LIBRARIES.get(coordinator)) is None:
        library = _LIBRARIES[coordinator] = Library(coordinator.client)
    return library


def _admin_for_system(
    connection: websocket_api.ActiveConnection, entry: ConfigEntry, ref: MediaRef
) -> None:
    """Refuse a file-system `file` or `path` to a user who is not an administrator."""
    if ref_is_system(ref) and not is_allowed(connection, entry, ADMIN):
        raise LibraryError("unauthorized", "paths on the box's file system are for administrators")


def _ref(raw: dict[str, Any]) -> MediaRef:
    """Return the `MediaRef` of a message, or raise `invalid_format`."""
    try:
        return MediaRef.from_dict(raw)
    except ValueError as err:
        raise LibraryError("invalid_format", str(err)) from err


def _sign(hass: HomeAssistant, entry_id: str, items: list[dict[str, Any]]) -> None:
    """Replace the Kodi picture URLs of item dicts by signed proxy paths (in place).

    Signing also registers each URL with the coordinator, so the picture proxy serves it.
    """
    for item_dict in items:
        item_dict["art"] = {
            k: signed_picture_url(hass, entry_id, v) for k, v in item_dict["art"].items()
        }
        for cast in item_dict.get("cast") or ():
            cast["thumb"] = signed_picture_url(hass, entry_id, cast.get("thumb"))


def _listing(hass: HomeAssistant, entry: ConfigEntry, answer: dict[str, Any]) -> dict[str, Any]:
    """Turn the `MediaItem`s of a folder or queue answer into signed dicts."""
    answer["items"] = [i.to_dict() for i in answer["items"]]
    _sign(hass, entry.entry_id, answer["items"])
    return answer


def _one(hass: HomeAssistant, entry: ConfigEntry, found: Any) -> dict[str, Any]:
    payload = {"item": found.to_dict()}
    _sign(hass, entry.entry_id, [payload["item"]])
    return payload


@command(
    "kodi_remote/search",
    {
        vol.Required("query"): vol.All(str, vol.Strip, vol.Length(min=1, max=100)),
        vol.Optional("kinds"): [vol.In(SEARCH_KINDS)],
        vol.Optional("limit", default=20): vol.All(int, vol.Range(min=1, max=100)),
    },
)
async def search(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Search the library by title; every kind in one Kodi batch."""
    answer = await library_of(hass, entry).search(msg["query"], msg.get("kinds"), msg["limit"])
    results = {k: [i.to_dict() for i in v] for k, v in answer["results"].items()}
    for found in results.values():
        _sign(hass, entry.entry_id, found)
    connection.send_result(msg["id"], {**answer, "results": results})


@command(
    "kodi_remote/browse",
    {
        vol.Optional("path", default=None): vol.Any(None, str),
        vol.Optional("start", default=0): vol.All(int, vol.Range(min=0)),
        vol.Optional("limit", default=100): vol.All(int, vol.Range(min=1, max=500)),
        vol.Optional("sort"): SORT,
        vol.Optional("filter"): BROWSE_FILTER,
        vol.Optional("refresh", default=False): bool,
    },
)
async def browse(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """List one folder (library, add-on, source or our own list), paged."""
    path = msg["path"]
    if path is not None and is_system_path(path) and not is_allowed(connection, entry, ADMIN):
        raise LibraryError("unauthorized", "paths on the box's file system are for administrators")
    answer = await library_of(hass, entry).browse(
        path,
        start=msg["start"],
        limit=msg["limit"],
        sort=msg.get("sort"),
        filter_=msg.get("filter"),
        refresh=msg["refresh"],
    )
    connection.send_result(msg["id"], _listing(hass, entry, answer))


@command("kodi_remote/item", {vol.Required("item"): dict})
async def item(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Details of one item, for the detail sheet."""
    ref = _ref(msg["item"])
    _admin_for_system(connection, entry, ref)
    found = await library_of(hass, entry).item(ref)
    connection.send_result(msg["id"], _one(hass, entry, found))


@command(
    "kodi_remote/play",
    {
        vol.Required("item"): dict,
        vol.Optional("mode", default="now"): vol.In(PLAY_MODES),
        vol.Optional("resume", default=None): vol.Any(None, bool),
    },
)
async def play(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Play now, next or at the end of the queue."""
    ref = _ref(msg["item"])
    _admin_for_system(connection, entry, ref)
    try:
        answer = await library_of(hass, entry).play(ref, msg["mode"], msg["resume"])
    finally:
        coordinator_of(hass, entry).async_kick()
    connection.send_result(msg["id"], answer)


@command("kodi_remote/queue")
async def queue(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Return the current play queue."""
    answer = await library_of(hass, entry).queue()
    connection.send_result(msg["id"], _listing(hass, entry, answer))


@command("kodi_remote/watched", {vol.Required("item"): dict, vol.Required("watched"): bool})
async def watched(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Mark a library item watched or not watched."""
    ref = _ref(msg["item"])
    _admin_for_system(connection, entry, ref)
    try:
        found = await library_of(hass, entry).set_watched(ref, watched=msg["watched"])
    finally:
        coordinator_of(hass, entry).async_kick()
    connection.send_result(msg["id"], _one(hass, entry, found))


def _subtitle_timeout(asked: Any, option: Any) -> float:
    """Return the per-add-on timeout (5 to 60 s): the request's, the option's, or the default."""
    for value in (asked, option):
        if isinstance(value, int | float) and not isinstance(value, bool) and 5 <= value <= 60:  # noqa: PLR2004
            return float(value)
    return float(DEFAULT_SUBTITLE_TIMEOUT)


@command(
    "kodi_remote/subtitles/search",
    {
        vol.Optional("languages"): [vol.All(str, vol.Length(min=1, max=40))],
        vol.Optional("addons"): [str],
        vol.Optional("timeout"): vol.All(vol.Coerce(int), vol.Range(min=5, max=60)),
    },
)
async def subtitles_search(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Search every installed subtitle add-on for the playing video."""
    answer = await library_of(hass, entry).subtitles_search(
        msg.get("languages") or None,
        msg.get("addons"),
        _subtitle_timeout(msg.get("timeout"), entry.options.get(CONF_SUBTITLE_TIMEOUT)),
    )
    connection.send_result(msg["id"], answer)


@command(
    "kodi_remote/subtitles/load", {vol.Required("download"): vol.All(str, vol.Length(max=2048))}
)
async def subtitles_load(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Download one subtitle result and switch to it."""
    try:
        answer = await library_of(hass, entry).subtitles_load(msg["download"])
    finally:
        coordinator_of(hass, entry).async_kick()
    connection.send_result(msg["id"], answer)


# --- dashboard home layout (P2.S4) -----------------------------------------------------

HOME_STORE_VERSION: Final = 1
HOME_KEY: Final = f"{DOMAIN}_home"


def _revision(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise vol.Invalid("revision is a whole number from 0")
    return value


def _home_store(
    hass: HomeAssistant, entry: ConfigEntry
) -> tuple[Store[dict[str, Any]], asyncio.Lock]:
    """Return the storage file and the lock of one box (saves of one box never overlap)."""
    stores = hass.data.setdefault(HOME_KEY, {})
    if entry.entry_id not in stores:
        stores[entry.entry_id] = (
            Store(hass, HOME_STORE_VERSION, f"{DOMAIN}.home.{entry.entry_id}"),
            asyncio.Lock(),
        )
    return stores[entry.entry_id]


async def _home_load(store: Store[dict[str, Any]]) -> tuple[dict[str, Any], int]:
    """Return the stored layout and revision; the default at revision 0 when none is usable."""
    data = await store.async_load()
    if isinstance(data, dict) and isinstance(data.get("revision"), int) and data["revision"] > 0:
        try:
            return clean_layout(data.get("layout")), data["revision"]
        except LibraryError:
            # Never lower the revision: an old client must not overwrite with a stale one.
            return HomeLayout.default().to_dict(), data["revision"]
    return HomeLayout.default().to_dict(), 0


@command("kodi_remote/home/get")
async def home_get(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Return the dashboard layout of this box (the default at revision 0)."""
    store, _ = _home_store(hass, entry)
    layout, revision = await _home_load(store)
    connection.send_result(msg["id"], {"layout": layout, "revision": revision})


@command(
    "kodi_remote/home/set",
    {vol.Required("layout"): dict, vol.Required("revision"): _revision},
)
async def home_set(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Save the layout when `revision` is the stored one (else `conflict`)."""
    layout = clean_layout(msg["layout"])
    store, lock = _home_store(hass, entry)
    async with lock:
        stored, revision = await _home_load(store)
        if msg["revision"] != revision:
            raise LibraryError("conflict", "the layout was saved by someone else; reload it")
        try:
            added = system_targets(layout) - system_targets(stored)
        except (TypeError, ValueError, KeyError) as err:
            raise LibraryError("invalid_format", "the layout has an unusable path") from err
        if added and not is_allowed(connection, entry, ADMIN):
            raise LibraryError(
                "unauthorized", "paths on the box's file system are for administrators"
            )
        await store.async_save({"revision": revision + 1, "layout": layout})
    connection.send_result(msg["id"], {"layout": layout, "revision": revision + 1})


# --- settings, add-ons, system, backups, raw (P2.S4; admin) ----------------------------


def _name(max_length: int = 200) -> Any:
    return vol.All(str, vol.Length(min=1, max=max_length))


@command(
    "kodi_remote/settings/get",
    {
        vol.Optional("section"): _name(100),
        vol.Optional("category"): _name(100),
        vol.Optional("level", default="standard"): vol.In(LEVELS),
    },
    access=ADMIN,
)
async def settings_get(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Kodi's settings with labels and help, grouped by section and category."""
    client = coordinator_of(hass, entry).client
    answer = await Settings(client).get(
        section=msg.get("section"), category=msg.get("category"), level=msg["level"]
    )
    connection.send_result(msg["id"], answer)


@command(
    "kodi_remote/settings/set",
    {vol.Required("setting"): _name(), vol.Required("value"): object},
    access=ADMIN,
)
async def settings_set(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Set one setting and answer what Kodi kept.

    The contract names the field `id`, which is the websocket message id; it is `setting` here.
    """
    setting = await Settings(coordinator_of(hass, entry).client).set(msg["setting"], msg["value"])
    connection.send_result(msg["id"], {"setting": setting})


@command("kodi_remote/settings/reset", {vol.Required("setting"): _name()}, access=ADMIN)
async def settings_reset(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Reset one setting to its default and answer what Kodi kept."""
    setting = await Settings(coordinator_of(hass, entry).client).reset(msg["setting"])
    connection.send_result(msg["id"], {"setting": setting})


@command(
    "kodi_remote/addons/list",
    {vol.Optional("content", default="all"): vol.In(ADDON_CONTENT)},
    access=ADMIN,
)
async def addons_list(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """List the installed add-ons."""
    addons = await Admin(coordinator_of(hass, entry).client).addons(msg["content"])
    for addon in addons:
        addon["thumb"] = signed_picture_url(hass, entry.entry_id, addon["thumb"])
    connection.send_result(msg["id"], {"addons": addons})


@command(
    "kodi_remote/addons/execute",
    {
        vol.Required("addon"): _name(100),
        vol.Optional("params"): vol.Any(str, {str: object}),
    },
    access=ADMIN,
)
async def addons_execute(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Run an add-on with optional parameters."""
    try:
        await Admin(coordinator_of(hass, entry).client).execute(msg["addon"], msg.get("params"))
    finally:
        coordinator_of(hass, entry).async_kick()
    connection.send_result(msg["id"], {})


@command(
    "kodi_remote/addons/enable",
    {vol.Required("addon"): _name(100), vol.Required("enabled"): bool},
    access=ADMIN,
)
async def addons_enable(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Enable or disable an add-on; answer what Kodi reports."""
    enabled = await Admin(coordinator_of(hass, entry).client).set_enabled(
        msg["addon"], msg["enabled"]
    )
    connection.send_result(msg["id"], {"enabled": enabled})


@command("kodi_remote/system", {vol.Required("action"): vol.In(tuple(SYSTEM_CALLS))}, access=ADMIN)
async def system(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Power and library maintenance."""
    try:
        await Admin(coordinator_of(hass, entry).client).system(msg["action"])
    finally:
        coordinator_of(hass, entry).async_kick()
    connection.send_result(msg["id"], {})


@command("kodi_remote/backup/list", access=ADMIN)
async def backup_list(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """List the backup files in /storage/backup/ and the Backup add-on, when installed."""
    admin = Admin(coordinator_of(hass, entry).client)
    connection.send_result(msg["id"], await admin.backups(dt_util.get_default_time_zone()))


@command("kodi_remote/backup/run", access=ADMIN)
async def backup_run(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Start a backup with the Backup add-on."""
    await Admin(coordinator_of(hass, entry).client).run_backup()
    connection.send_result(msg["id"], {})


@command(
    "kodi_remote/raw",
    {vol.Required("method"): _name(100), vol.Optional("params"): vol.Any(dict, list)},
    access=ALWAYS_ADMIN,
)
async def raw(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Call any JSON-RPC method (administrators only, whatever `open_admin` says)."""
    try:
        result = await Admin(coordinator_of(hass, entry).client).raw(
            msg["method"], msg.get("params")
        )
    finally:
        coordinator_of(hass, entry).async_kick()
    connection.send_result(msg["id"], {"result": result})
