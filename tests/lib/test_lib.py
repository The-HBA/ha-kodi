"""Kodi client layer.

Importing lib/ runs the package __init__, which needs Home Assistant; that lib/ itself
never imports it is proven statically by tests/test_boundary.py.
"""

from __future__ import annotations

import pytest

from custom_components.kodi_remote.lib import JSONRPC_PATH, image_path


def test_jsonrpc_path() -> None:
    assert JSONRPC_PATH == "/jsonrpc"


def test_image_path_encodes_the_whole_kodi_url() -> None:
    assert image_path("image://http%3a%2f%2fhost%2fa.jpg/") == (
        "/image/image%3A%2F%2Fhttp%253a%252f%252fhost%252fa.jpg%2F"
    )


def test_image_path_refuses_other_urls() -> None:
    with pytest.raises(ValueError, match="not a Kodi image URL"):
        image_path("http://192.0.2.10/secret")
