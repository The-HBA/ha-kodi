"""The Kodi client in lib/ must not depend on Home Assistant.

This keeps lib/ testable on its own and publishable as a separate library.
"""

from __future__ import annotations

import ast
from pathlib import Path

LIB_DIR = Path(__file__).resolve().parent.parent / "custom_components" / "kodi_remote" / "lib"
FORBIDDEN_PREFIXES = ("homeassistant", "custom_components", "voluptuous")


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module)
    return names


def test_lib_has_no_home_assistant_imports() -> None:
    offenders = {
        path.name: bad
        for path in LIB_DIR.rglob("*.py")
        if (bad := {n for n in _imports(path) if n.startswith(FORBIDDEN_PREFIXES)})
    }
    assert not offenders, f"lib imports forbidden packages: {offenders}"


def test_lib_ships_py_typed() -> None:
    assert (LIB_DIR / "py.typed").exists()
