"""The recorded answers (tests/fixtures/kodi21) and the searching Kodi does over them."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import random
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

from .schema import Schema

# Fields Kodi always sends with an item, whatever properties were asked for.
ALWAYS = {
    "id",
    "label",
    "type",
    "movieid",
    "episodeid",
    "musicvideoid",
    "setid",
    "artistid",
    "albumid",
    "songid",
}


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def copy(value: Any) -> Any:
    """A deep copy, so a test or a handler can change an answer without changing the store."""
    return json.loads(json.dumps(value))


@dataclass(frozen=True)
class Entry:
    """One recorded call."""

    method: str
    params: dict[str, Any]
    result: Any
    error: dict[str, Any] | None
    state: str
    key: str


class FixtureStore:
    """Recorded calls by method, found by parameters and by the box's state."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.entries: dict[str, list[Entry]] = {}
        for path in sorted(self.folder.glob("*__*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            entry = Entry(
                data["method"],
                data["params"],
                data["result"],
                data["error"],
                data["state"],
                canonical(data["params"]),
            )
            self.entries.setdefault(entry.method, []).append(entry)
        introspect = self.folder / "introspect.json"
        self.introspect: dict[str, Any] | None = (
            json.loads(introspect.read_text(encoding="utf-8")) if introspect.is_file() else None
        )
        self.schema = Schema(self.introspect) if self.introspect else None

    @staticmethod
    def _pick(candidates: Sequence[Entry], states: Sequence[str]) -> Entry | None:
        for state in states:
            for entry in candidates:
                if entry.state == state:
                    return entry
        return candidates[0] if candidates else None

    def exact(self, method: str, params: dict[str, Any], states: Sequence[str]) -> Entry | None:
        key = canonical(params)
        found = [e for e in self.entries.get(method, []) if e.key == key]
        return self._pick(found, states)

    def default(self, method: str, states: Sequence[str]) -> Entry | None:
        return self._pick(self.entries.get(method, []), states)

    def with_param(self, method: str, name: str, value: Any, states: Sequence[str]) -> Entry | None:
        found = [e for e in self.entries.get(method, []) if e.params.get(name) == value]
        return self._pick(found, states)

    def error_of(self, method: str) -> dict[str, Any] | None:
        return next((e.error for e in self.entries.get(method, []) if e.error), None)

    def results(self, method: str, state: str | None = None) -> list[Any]:
        return [
            e.result
            for e in self.entries.get(method, [])
            if e.result is not None and (state is None or e.state == state)
        ]

    def pool(self, methods: Iterable[str], key: str) -> list[dict[str, Any]]:
        """Every item of every recorded answer under `key` (a list, or one detail dict)."""
        seen: dict[str, dict[str, Any]] = {}
        for method in methods:
            for result in self.results(method):
                value = result.get(key) if isinstance(result, dict) else None
                for item in value if isinstance(value, list) else [value]:
                    if isinstance(item, dict):
                        seen.setdefault(canonical(item), item)
        return list(seen.values())


# --- Searching ---------------------------------------------------------------------------


def _field(item: dict[str, Any], field: str) -> Any:
    if field == "title":
        return item.get("title") or item.get("label")
    if field == "tvshow":
        return item.get("showtitle")
    if field == "album" and "albumid" in item:
        return item.get("title") or item.get("label")
    if field == "inprogress":
        return (item.get("resume") or {}).get("position", 0) > 0
    return item.get(field)


def _text(value: Any) -> str:
    if isinstance(value, list):
        return " / ".join(str(v) for v in value)
    return "" if value is None else str(value)


def _compare(operator: str, have: Any, want: Any) -> bool:
    if operator in ("true", "false"):
        return bool(have) is (operator == "true")
    a, b = _text(have).casefold(), _text(want).casefold()
    tests = {
        "contains": lambda: b in a,
        "doesnotcontain": lambda: b not in a,
        "startswith": lambda: a.startswith(b),
        "endswith": lambda: a.endswith(b),
        "is": lambda: a == b,
        "isnot": lambda: a != b,
        "greaterthan": lambda: float(a or 0) > float(b),
        "lessthan": lambda: float(a or 0) < float(b),
    }
    return tests.get(operator, lambda: True)()


def matches(item: dict[str, Any], rule: dict[str, Any]) -> bool:
    """Whether an item passes a Kodi filter rule (`field`/`operator`/`value`, `and`, `or`)."""
    if "and" in rule:
        return all(matches(item, r) for r in rule["and"])
    if "or" in rule:
        return any(matches(item, r) for r in rule["or"])
    return _compare(
        rule.get("operator", ""), _field(item, rule.get("field", "")), rule.get("value")
    )


def _sort_key(item: dict[str, Any], method: str) -> Any:
    value = _field(item, "title") if method in ("title", "label", "sorttitle") else item.get(method)
    return _text(value).casefold() if isinstance(value, str | list) or value is None else value


def search(
    items: list[dict[str, Any]], params: dict[str, Any], properties: Iterable[str] = ()
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Filter, sort and page items as a Kodi list method does; return (items, limits)."""
    found = [i for i in items if matches(i, params["filter"])] if params.get("filter") else items
    for name, value in params.items():
        if name in ("tvshowid", "season") and value not in (-1, None):
            found = [i for i in found if i.get(name) == value]
    order = params.get("sort") or {}
    if order.get("method") == "random":
        found = random.sample(found, len(found))
    elif order.get("method"):
        found = sorted(
            found,
            key=lambda i: _sort_key(i, order["method"]),
            reverse=order.get("order") == "descending",
        )
    total = len(found)
    limits = params.get("limits") or {}
    start, end = limits.get("start", 0), min(limits.get("end", total), total)
    page = [project(i, properties) for i in found[start:end]]
    return page, {"start": start, "end": max(end, start), "total": total}


def project(item: dict[str, Any], properties: Iterable[str]) -> dict[str, Any]:
    """The item with only the requested properties (and the ones Kodi always sends)."""
    wanted = set(properties) | ALWAYS | {f"{item.get('type')}id"}
    return {k: copy(v) for k, v in item.items() if k in wanted}
