"""Kodi settings, read with labels and help, set with a read-back, reset (contracts C1, C2); no HA.

Kodi's JSON-RPC lists settings per section and category (`Settings.GetSections`,
`Settings.GetCategories`, `Settings.GetSettings` with a filter) but does not say in which
category a setting sits, so the walk asks for every category and remembers where each setting
came from. Kodi does not report the groups inside a category either, so `group` stays null.

The module changes only the one setting a caller names: `set` writes it, reads it back and
reports what Kodi kept; `reset` resets it and reads it back.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Final

from .exceptions import KodiRpcError
from .library import INVALID_PARAMS, LibraryError, clean

if TYPE_CHECKING:
    from .client import KodiClient

LEVELS: Final = ("basic", "standard", "advanced", "expert")
WALK_TIMEOUT: Final = 30.0
MAX_TEXT: Final = 4096
MAX_LIST: Final = 200
_NUMBERS = (int, float)


def _text(value: Any) -> str | None:
    cleaned = clean(value)
    return cleaned or None


def _dicts(answer: Any, key: str, method: str) -> list[dict[str, Any]]:
    """Return the list under ``key`` of an answer (absent when empty), or raise a Kodi error."""
    if not isinstance(answer, dict):
        raise KodiRpcError(f"{method} gave no usable answer")
    found = answer.get(key, [])
    if not isinstance(found, list):
        raise KodiRpcError(f"{method} gave no usable answer")
    return [f for f in found if isinstance(f, dict) and isinstance(f.get("id"), str)]


def _options(raw: dict[str, Any]) -> list[dict[str, Any]] | None:
    source = raw
    if raw.get("type") == "list" and isinstance(raw.get("definition"), dict):
        source = raw["definition"]
    options = source.get("options")
    if not isinstance(options, list):
        return None
    return [
        {"label": clean(o.get("label")) or str(o.get("value")), "value": o.get("value")}
        for o in options
        if isinstance(o, dict) and "value" in o
    ]


def setting_info(
    raw: dict[str, Any], section: str | None, category: str | None, value: Any = ...
) -> dict[str, Any]:
    """Turn one Kodi setting into a `SettingInfo` (``value`` replaces Kodi's, e.g. a read-back)."""
    control = raw.get("control") if isinstance(raw.get("control"), dict) else {}
    kind = str(raw.get("type"))
    settable = kind != "action" and bool(raw.get("enabled", True))
    return {
        "id": raw["id"],
        "label": clean(raw.get("label")) or raw["id"],
        "help": _text(raw.get("help")),
        "section": section,
        "category": category,
        "group": None,
        "type": kind,
        "value": raw.get("value") if value is ... else value,
        "default": raw.get("default"),
        "enabled": bool(raw.get("enabled", True)),
        "settable": settable,
        "level": raw.get("level"),
        "parent": raw.get("parent") or None,
        "control": {
            "type": control.get("type"),
            "format": control.get("format"),
            "multiselect": bool(control.get("multiselect", False)),
        },
        "options": _options(raw),
        "minimum": raw.get("minimum"),
        "maximum": raw.get("maximum"),
        "step": raw.get("step"),
    }


def _bad(message: str) -> LibraryError:
    return LibraryError("invalid_format", message)


def _in_range(raw: dict[str, Any], value: float) -> None:
    low, high = raw.get("minimum"), raw.get("maximum")
    if (isinstance(low, _NUMBERS) and value < low) or (isinstance(high, _NUMBERS) and value > high):
        raise _bad(f"{value} is outside {low} to {high}")


def _scalar(kind: str, raw: dict[str, Any], value: Any) -> Any:
    """Check one value of a (non-list) kind against its definition; return it."""
    if kind == "boolean":
        if not isinstance(value, bool):
            raise _bad("a boolean is needed")
        return value
    if kind == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            raise _bad("an integer is needed")
        _in_range(raw, value)
        return value
    if kind == "number":
        if not isinstance(value, _NUMBERS) or isinstance(value, bool) or not math.isfinite(value):
            raise _bad("a number is needed")
        _in_range(raw, value)
        return float(value)
    if kind in ("string", "path", "addon"):
        if not isinstance(value, str) or len(value) > MAX_TEXT:
            raise _bad("a text is needed")
        return value
    raise _bad(f"cannot set a {kind} setting")


def check_value(raw: dict[str, Any], value: Any) -> Any:
    """Return ``value`` if it fits the setting's type, range and options, else `invalid_format`."""
    kind = str(raw.get("type"))
    if kind == "list":
        if not isinstance(value, list) or len(value) > MAX_LIST:
            raise _bad("a list is needed")
        definition = raw.get("definition") if isinstance(raw.get("definition"), dict) else {}
        element = definition.get("type", "string")
        checked = [_scalar(str(element), definition, v) for v in value]
        smallest = raw.get("minimumItems")
        largest = raw.get("maximumItems")
        if isinstance(smallest, int) and len(checked) < smallest:
            raise _bad(f"at least {smallest} entries are needed")
        if isinstance(largest, int) and largest > 0 and len(checked) > largest:
            raise _bad(f"at most {largest} entries are allowed")
        _in_options(definition, checked)
        return checked
    checked_one = _scalar(kind, raw, value)
    _in_options(raw, [checked_one])
    return checked_one


def _in_options(raw: dict[str, Any], values: list[Any]) -> None:
    options = raw.get("options")
    if not isinstance(options, list) or raw.get("allownewoption"):
        return
    allowed = [o.get("value") for o in options if isinstance(o, dict)]
    for item in values:
        if item not in allowed:
            raise _bad(f"{item!r} is not one of the choices")


def same_value(kind: str, kept: Any, wanted: Any) -> bool:
    """Whether Kodi's read-back is the value we set (numbers compared as numbers)."""
    if kind == "number" and isinstance(kept, _NUMBERS) and isinstance(wanted, _NUMBERS):
        return math.isclose(kept, wanted, rel_tol=1e-6, abs_tol=1e-9)
    if kind == "list" and isinstance(kept, list) and isinstance(wanted, list):
        return len(kept) == len(wanted) and all(a == b for a, b in zip(kept, wanted, strict=True))
    return bool(kept == wanted and type(kept) is type(wanted))


class Settings:
    """Read, set and reset the settings of one box."""

    def __init__(self, client: KodiClient) -> None:
        """Keep the client; nothing is cached."""
        self.client = client

    async def _structure(
        self, section: str | None, category: str | None
    ) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
        """Return ``(section, its categories)`` for what was asked, always at level expert.

        Expert lists every category; which ones hold settings at a lower level shows after
        `GetSettings`.
        """
        answer = await self.client.call("Settings.GetSections", {"level": "expert"})
        sections = _dicts(answer, "sections", "Settings.GetSections")
        if section is not None:
            sections = [s for s in sections if s["id"] == section]
            if not sections:
                raise LibraryError("not_found", f"no settings section {section}")
        answers = await self.client.batch(
            [("Settings.GetCategories", {"level": "expert", "section": s["id"]}) for s in sections],
            timeout=WALK_TIMEOUT,
        )
        found = [
            (s, _dicts(a, "categories", "Settings.GetCategories"))
            for s, a in zip(sections, answers, strict=True)
        ]
        if category is not None:
            found = [(s, [c for c in cats if c["id"] == category]) for s, cats in found]
            found = [(s, cats) for s, cats in found if cats]
            if not found:
                raise LibraryError("not_found", f"no settings category {category}")
        return found

    async def _walk(
        self, level: str, section: str | None = None, category: str | None = None
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Return ``(sections, settings)``; a setting appears once, under the first category."""
        structure = await self._structure(section, category)
        pairs = [(s, c) for s, cats in structure for c in cats]
        answers = await self.client.batch(
            [
                (
                    "Settings.GetSettings",
                    {"level": level, "filter": {"section": s["id"], "category": c["id"]}},
                )
                for s, c in pairs
            ],
            timeout=WALK_TIMEOUT,
        )
        seen: set[str] = set()
        settings: list[dict[str, Any]] = []
        shown: dict[tuple[str, str], bool] = {}
        for (s, c), answer in zip(pairs, answers, strict=True):
            fresh = [
                r for r in _dicts(answer, "settings", "Settings.GetSettings") if r["id"] not in seen
            ]
            seen.update(r["id"] for r in fresh)
            shown[s["id"], c["id"]] = bool(fresh)
            settings.extend({"raw": r, "section": s["id"], "category": c["id"]} for r in fresh)
        sections = []
        for s, cats in structure:
            kept = [
                {
                    "id": c["id"],
                    "label": clean(c.get("label")) or c["id"],
                    "help": _text(c.get("help")),
                }
                for c in cats
                if category is not None or shown[s["id"], c["id"]]
            ]
            if kept:
                sections.append(
                    {
                        "id": s["id"],
                        "label": clean(s.get("label")) or s["id"],
                        "help": _text(s.get("help")),
                        "categories": kept,
                    }
                )
        return sections, settings

    async def get(self, *, section: str | None, category: str | None, level: str) -> dict[str, Any]:
        """Return ``{"sections": [...], "settings": [SettingInfo, ...]}``."""
        if level not in LEVELS:
            raise _bad(f"level is one of {', '.join(LEVELS)}")
        sections, found = await self._walk(level, section, category)
        return {
            "sections": sections,
            "settings": [setting_info(f["raw"], f["section"], f["category"]) for f in found],
        }

    async def _find(self, setting_id: str) -> tuple[dict[str, Any], str | None, str | None]:
        """Kodi's definition of one setting, with the section and category it sits in."""
        _, found = await self._walk("expert")
        for f in found:
            if f["raw"]["id"] == setting_id:
                return f["raw"], f["section"], f["category"]
        # Not in any category: Kodi may still list it; then it has no section.
        answer = await self.client.call("Settings.GetSettings", {"level": "expert"})
        for raw in _dicts(answer, "settings", "Settings.GetSettings"):
            if raw["id"] == setting_id:
                return raw, None, None
        raise LibraryError("not_found", f"no setting {setting_id}")

    async def _read(self, setting_id: str) -> Any:
        try:
            answer = await self.client.call("Settings.GetSettingValue", {"setting": setting_id})
        except KodiRpcError as err:
            if err.rpc_code == INVALID_PARAMS:
                raise LibraryError("not_found", f"no setting {setting_id}") from err
            raise
        if not isinstance(answer, dict) or "value" not in answer:
            raise KodiRpcError("Settings.GetSettingValue gave no usable answer")
        return answer["value"]

    @staticmethod
    def _writable(raw: dict[str, Any]) -> None:
        if raw.get("type") == "action":
            raise LibraryError("not_supported", "an action setting cannot be run over JSON-RPC")
        if not raw.get("enabled", True):
            raise LibraryError("not_supported", "this setting is disabled in Kodi")

    async def set(self, setting_id: str, value: Any) -> dict[str, Any]:
        """Set one setting, read it back and return its `SettingInfo` with the kept value."""
        raw, section, category = await self._find(setting_id)
        self._writable(raw)
        wanted = check_value(raw, value)
        try:
            accepted = await self.client.call(
                "Settings.SetSettingValue", {"setting": setting_id, "value": wanted}
            )
        except KodiRpcError as err:
            if err.rpc_code == INVALID_PARAMS:
                raise _bad(f"Kodi did not accept this value for {setting_id}") from err
            raise
        kept = await self._read(setting_id)
        if accepted is False or not same_value(str(raw["type"]), kept, wanted):
            raise LibraryError("setting_rejected", f"Kodi kept {kept!r} for {setting_id}")
        return setting_info(raw, section, category, kept)

    async def reset(self, setting_id: str) -> dict[str, Any]:
        """Reset one setting to its default and return its `SettingInfo`, read back."""
        raw, section, category = await self._find(setting_id)
        self._writable(raw)
        try:
            await self.client.call("Settings.ResetSettingValue", {"setting": setting_id})
        except KodiRpcError as err:
            if err.rpc_code == INVALID_PARAMS:
                raise LibraryError("not_found", f"no setting {setting_id}") from err
            raise
        kept = await self._read(setting_id)
        if "default" in raw and not same_value(str(raw["type"]), kept, raw["default"]):
            raise LibraryError("setting_rejected", f"Kodi kept {kept!r} for {setting_id}")
        return setting_info(raw, section, category, kept)
