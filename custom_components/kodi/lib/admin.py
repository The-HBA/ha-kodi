"""Add-ons, power and library maintenance, backups and raw calls (contracts C1); no HA.

These are the commands that the websocket layer keeps for administrators. Nothing here checks
who is asking; the registry in `websocket.py` does that before a handler runs.
"""

from __future__ import annotations

from datetime import datetime
import re
from typing import TYPE_CHECKING, Any, Final

from .exceptions import KodiRpcError
from .library import INVALID_PARAMS, LibraryError, clean

if TYPE_CHECKING:
    from datetime import tzinfo

    from .client import KodiClient

BACKUP_ADDON: Final = "script.xbmcbackup"
BACKUP_FOLDER: Final = "/storage/backup/"
ADDON_FIELDS: Final = (
    "name",
    "version",
    "enabled",
    "summary",
    "thumbnail",
    "extrainfo",
    "broken",
    "installed",
)
ADDON_CONTENT: Final = ("video", "audio", "image", "executable", "subtitle", "service", "all")
#: `content` values that are an add-on type, not a Kodi content kind.
CONTENT_TYPES: Final = {"subtitle": "xbmc.subtitle.module", "service": "xbmc.service"}
BROWSABLE: Final = frozenset({"video", "audio", "image"})
PLUGIN_TYPE: Final = "xbmc.python.pluginsource"

#: system action -> Kodi call (`suspend` and `hibernate` also need the box to say it can).
SYSTEM_CALLS: Final = {
    "reboot": ("System.Reboot", {}),
    "shutdown": ("System.Shutdown", {}),
    "suspend": ("System.Suspend", {}),
    "hibernate": ("System.Hibernate", {}),
    "quit": ("Application.Quit", {}),
    "scan_video": ("VideoLibrary.Scan", {}),
    "scan_music": ("AudioLibrary.Scan", {}),
    "clean_video": ("VideoLibrary.Clean", {}),
    "clean_music": ("AudioLibrary.Clean", {}),
}
NEEDS_CAPABILITY: Final = {"suspend": "cansuspend", "hibernate": "canhibernate"}

ADDON_ID: Final = re.compile(r"[A-Za-z0-9_.\-]{1,100}")
METHOD: Final = re.compile(r"[A-Za-z]{1,40}\.[A-Za-z]{1,60}")
MAX_PARAMS: Final = 50
MAX_PARAM_TEXT: Final = 2000
_STAMP = re.compile(r"^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})(?:\D|$)")


# --- add-ons ----------------------------------------------------------------------------


def addon_item(raw: dict[str, Any]) -> dict[str, Any]:
    """Turn one Kodi add-on into the contract shape (the picture is still a Kodi URL)."""
    provides: list[str] = []
    for info in raw.get("extrainfo") or ():
        if isinstance(info, dict) and info.get("key") == "provides":
            provides = [p for p in str(info.get("value", "")).split() if p]
    kind = raw.get("type")
    enabled = bool(raw.get("enabled", False))
    browsable = kind == PLUGIN_TYPE and enabled and any(p in BROWSABLE for p in provides)
    return {
        "id": raw["addonid"],
        "name": clean(raw.get("name")) or raw["addonid"],
        "type": kind,
        "content": provides,
        "version": raw.get("version") or None,
        "enabled": enabled,
        "broken": bool(raw.get("broken")),
        "installed": bool(raw.get("installed", True)),
        "summary": clean(raw.get("summary")) or None,
        "thumb": raw.get("thumbnail") or None,
        "path": f"plugin://{raw['addonid']}/" if browsable else None,
    }


def _params(params: Any) -> dict[str, str] | list[str] | str:
    """Check the parameters for `Addons.ExecuteAddon`: an object of texts, or one text."""
    if params is None:
        return ""
    if isinstance(params, str):
        if len(params) > MAX_PARAM_TEXT:
            raise LibraryError("invalid_format", "params are too long")
        return params
    if isinstance(params, dict) and len(params) <= MAX_PARAMS:
        out: dict[str, str] = {}
        for key, value in params.items():
            if isinstance(value, bool) or not isinstance(value, str | int | float):
                raise LibraryError("invalid_format", "a parameter value is a text or a number")
            text = str(value)
            if not isinstance(key, str) or not key or len(key) > MAX_PARAM_TEXT:
                raise LibraryError("invalid_format", "a parameter name is a text")
            if len(text) > MAX_PARAM_TEXT:
                raise LibraryError("invalid_format", "a parameter value is too long")
            out[key] = text
        return out
    raise LibraryError("invalid_format", "params is an object of texts, or one text")


class Admin:
    """The administrator commands of one box."""

    def __init__(self, client: KodiClient) -> None:
        """Keep the client."""
        self.client = client

    # --- add-ons -------------------------------------------------------------------------

    async def addons(self, content: str = "all") -> list[dict[str, Any]]:
        """Installed add-ons (enabled or not), sorted by name."""
        if content not in ADDON_CONTENT:
            raise LibraryError("invalid_format", f"content is one of {', '.join(ADDON_CONTENT)}")
        params: dict[str, Any] = {"properties": list(ADDON_FIELDS)}
        if content in CONTENT_TYPES:
            params["type"] = CONTENT_TYPES[content]
        elif content != "all":
            params["content"] = content
        answer = await self.client.call("Addons.GetAddons", params)
        found = answer.get("addons", []) if isinstance(answer, dict) else None
        if not isinstance(found, list):
            raise KodiRpcError("Addons.GetAddons gave no usable answer")
        items = [addon_item(a) for a in found if isinstance(a, dict) and a.get("addonid")]
        return sorted(items, key=lambda a: (a["name"].casefold(), a["id"]))

    async def addon(self, addon_id: str) -> dict[str, Any] | None:
        """One installed add-on, or None when Kodi does not know it."""
        if not ADDON_ID.fullmatch(addon_id):
            raise LibraryError("invalid_format", "not an add-on id")
        try:
            answer = await self.client.call(
                "Addons.GetAddonDetails", {"addonid": addon_id, "properties": list(ADDON_FIELDS)}
            )
        except KodiRpcError as err:
            if err.rpc_code == INVALID_PARAMS:
                return None
            raise
        raw = answer.get("addon") if isinstance(answer, dict) else None
        if not isinstance(raw, dict) or not raw.get("addonid"):
            return None
        return addon_item(raw)

    async def _need(self, addon_id: str) -> dict[str, Any]:
        found = await self.addon(addon_id)
        if found is None or not found["installed"]:
            raise LibraryError("not_found", f"add-on {addon_id} is not installed")
        return found

    async def execute(self, addon_id: str, params: Any) -> None:
        """Run an add-on (a script, or a plugin action)."""
        checked = _params(params)
        await self._need(addon_id)
        call: dict[str, Any] = {"addonid": addon_id}
        if checked:
            call["params"] = checked
        try:
            await self.client.call("Addons.ExecuteAddon", call)
        except KodiRpcError as err:
            if err.rpc_code == INVALID_PARAMS:
                raise LibraryError("invalid_format", "Kodi refused these parameters") from err
            raise

    async def set_enabled(self, addon_id: str, enabled: bool) -> bool:
        """Enable or disable an add-on; return what Kodi reports afterwards."""
        await self._need(addon_id)
        await self.client.call("Addons.SetAddonEnabled", {"addonid": addon_id, "enabled": enabled})
        found = await self.addon(addon_id)
        if found is None:
            raise LibraryError("not_found", f"add-on {addon_id} is not installed")
        return found["enabled"]

    # --- power and library ---------------------------------------------------------------

    async def system(self, action: str) -> None:
        """Run one power or library action of the fixed list."""
        if action not in SYSTEM_CALLS:
            raise LibraryError("invalid_format", f"action is one of {', '.join(SYSTEM_CALLS)}")
        if (needed := NEEDS_CAPABILITY.get(action)) is not None:
            answer = await self.client.call(
                "System.GetProperties",
                {"properties": ["canshutdown", "cansuspend", "canhibernate", "canreboot"]},
            )
            if not isinstance(answer, dict) or answer.get(needed) is not True:
                raise LibraryError("not_supported", f"this box cannot {action}")
        method, params = SYSTEM_CALLS[action]
        await self.client.call(method, params or None)

    # --- backups -------------------------------------------------------------------------

    async def backup_addon(self) -> str | None:
        """Return the Backup add-on's id when it is installed and enabled, else None."""
        found = await self.addon(BACKUP_ADDON)
        return BACKUP_ADDON if found and found["installed"] and found["enabled"] else None

    async def backups(self, zone: tzinfo) -> dict[str, Any]:
        """Files in the backup folder, newest first, and the Backup add-on."""
        try:
            answer = await self.client.call(
                "Files.GetDirectory",
                {
                    "directory": BACKUP_FOLDER,
                    "media": "files",
                    "properties": ["size", "lastmodified"],
                },
            )
        except KodiRpcError as err:
            if err.rpc_code != INVALID_PARAMS:  # a folder that does not exist
                raise
            answer = None
        files = answer.get("files", []) if isinstance(answer, dict) else []
        backups = [b for f in files if isinstance(f, dict) and (b := _backup(f, zone))]
        backups.sort(key=lambda b: (b["date"] or "", b["name"]), reverse=True)
        return {"backups": backups, "backup_addon": await self.backup_addon()}

    async def run_backup(self) -> None:
        """Start a backup with the Backup add-on; `not_supported` when it is not there."""
        if await self.backup_addon() is None:
            raise LibraryError("not_supported", f"the add-on {BACKUP_ADDON} is not installed")
        await self.client.call(
            "Addons.ExecuteAddon", {"addonid": BACKUP_ADDON, "params": {"mode": "backup"}}
        )

    # --- raw -----------------------------------------------------------------------------

    async def raw(self, method: str, params: Any) -> Any:
        """Call any JSON-RPC method; a Kodi error comes back as `kodi_error`."""
        if not METHOD.fullmatch(method):
            raise LibraryError("invalid_format", "a method looks like Namespace.Method")
        if params is not None and not isinstance(params, dict | list):
            raise LibraryError("invalid_format", "params is an object or a list")
        return await self.client.call(method, params or None)


def _backup(raw: dict[str, Any], zone: tzinfo) -> dict[str, Any] | None:
    """One backup file of a listing; None for entries that are not plain names."""
    name = raw.get("label")
    if not isinstance(name, str) or not name or "/" in name or name in {".", ".."}:
        return None
    size = raw.get("size")
    return {
        "name": name,
        "path": BACKUP_FOLDER + name,
        "date": _when(name, raw.get("lastmodified"), zone),
        "size": size if isinstance(size, int) and not isinstance(size, bool) and size > 0 else None,
    }


def _when(name: str, modified: Any, zone: tzinfo) -> str | None:
    """Return the backup time: the name CoreELEC gave it (YYYYMMDDhhmmss), else Kodi's file time."""
    try:
        if match := _STAMP.match(name):
            return datetime(*(int(g) for g in match.groups()), tzinfo=zone).isoformat()
        if isinstance(modified, str) and modified:
            return datetime.fromisoformat(modified).replace(tzinfo=zone).isoformat()
    except ValueError:
        return None
    return None
