"""Check a dashboard `HomeLayout` against the rules of contracts C2; no Home Assistant.

`clean_layout` returns a new dict that holds only the contract's fields, so what is stored has
a known shape and size (at most 30 rows, 30 shortcuts, 100 pinned items). It never trims a
layout silently: anything over a limit or unknown is `invalid_format`.
"""

from __future__ import annotations

import re
from typing import Any, Final

from .library import LibraryError, is_system_path, ref_is_system
from .models import MediaRef

ID: Final = re.compile(r"[a-z0-9_-]{1,64}")
ICON: Final = re.compile(r"mdi:[a-z0-9-]{1,60}")
STYLES: Final = ("poster", "landscape", "square", "list")
MAX_ROWS: Final = 30
MAX_SHORTCUTS: Final = 30
MAX_PINNED: Final = 100
MAX_PATH: Final = 2048
MAX_TITLE: Final = 200
LAYOUT_VERSION: Final = 1
DEFAULT_LIMIT: Final = 20
MAX_LIMIT: Final = 100


def _bad(message: str) -> LibraryError:
    return LibraryError("invalid_format", message)


def _fields(raw: Any, where: str, allowed: set[str]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise _bad(f"{where} is an object")
    if extra := set(raw) - allowed:
        raise _bad(f"{where} has unknown fields: {', '.join(sorted(map(str, extra)))}")
    return raw


def _id(raw: dict[str, Any], where: str, seen: set[str]) -> str:
    value = raw.get("id")
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise _bad(f"{where}: id is 1 to 64 characters of a-z, 0-9, _ and -")
    if value in seen:
        raise _bad(f"{where}: id {value} is used twice")
    seen.add(value)
    return value


def _text(value: Any, where: str, *, limit: int, required: bool) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise _bad(f"{where} is a text of 1 to {limit} characters")
    return value


def _list(raw: Any, where: str, most: int) -> list[Any]:
    if not isinstance(raw, list):
        raise _bad(f"{where} is a list")
    if len(raw) > most:
        raise _bad(f"{where} holds at most {most} entries")
    return raw


def clean_layout(raw: Any) -> dict[str, Any]:
    """Return the layout with only contract fields and defaults filled, or raise."""
    layout = _fields(raw, "layout", {"version", "rows", "shortcuts", "pinned"})
    if layout.get("version", LAYOUT_VERSION) != LAYOUT_VERSION or isinstance(
        layout.get("version"), bool
    ):
        raise _bad(f"layout version is {LAYOUT_VERSION}")
    rows, seen = [], set[str]()
    for r in _list(layout.get("rows", []), "rows", MAX_ROWS):
        r = _fields(r, "a row", {"id", "title", "path", "style", "limit"})  # noqa: PLW2901
        limit = r.get("limit", DEFAULT_LIMIT)
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_LIMIT:
            raise _bad(f"a row limit is 1 to {MAX_LIMIT}")
        if (style := r.get("style", "poster")) not in STYLES:
            raise _bad(f"a row style is one of {', '.join(STYLES)}")
        rows.append(
            {
                "id": _id(r, "a row", seen),
                "title": _text(r.get("title"), "a row title", limit=MAX_TITLE, required=False),
                "path": _text(r.get("path"), "a row path", limit=MAX_PATH, required=True),
                "style": style,
                "limit": limit,
            }
        )
    shortcuts, seen = [], set[str]()
    for s in _list(layout.get("shortcuts", []), "shortcuts", MAX_SHORTCUTS):
        s = _fields(s, "a shortcut", {"id", "title", "path", "icon"})  # noqa: PLW2901
        icon = s.get("icon")
        if icon is not None and (not isinstance(icon, str) or not ICON.fullmatch(icon)):
            raise _bad("a shortcut icon is an mdi: name or null")
        shortcuts.append(
            {
                "id": _id(s, "a shortcut", seen),
                "title": _text(s.get("title"), "a shortcut title", limit=MAX_TITLE, required=True),
                "path": _text(s.get("path"), "a shortcut path", limit=MAX_PATH, required=True),
                "icon": icon,
            }
        )
    pinned, seen = [], set[str]()
    for p in _list(layout.get("pinned", []), "pinned", MAX_PINNED):
        p = _fields(p, "a pinned item", {"id", "title", "ref"})  # noqa: PLW2901
        try:
            ref = MediaRef.from_dict(p["ref"] if isinstance(p.get("ref"), dict) else {})
        except (ValueError, TypeError) as err:
            raise _bad(f"a pinned item: {err}") from err
        pinned.append(
            {
                "id": _id(p, "a pinned item", seen),
                "title": _text(p.get("title"), "a pinned title", limit=MAX_TITLE, required=True),
                "ref": ref.to_dict(),
            }
        )
    return {"version": LAYOUT_VERSION, "rows": rows, "shortcuts": shortcuts, "pinned": pinned}


def system_targets(layout: dict[str, Any]) -> set[str]:
    """Every file-system path a (clean) layout points at; only administrators may add these."""
    found = {r["path"] for r in layout["rows"] if is_system_path(r["path"])}
    found |= {s["path"] for s in layout["shortcuts"] if is_system_path(s["path"])}
    for pin in layout["pinned"]:
        ref = MediaRef.from_dict(pin["ref"])
        if ref_is_system(ref):
            found.add(ref.file or ref.path or "")
    return found
