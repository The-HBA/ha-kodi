"""Kodi JSON-RPC client used by the integration.

Never imports Home Assistant (tests/test_boundary.py), so it can be tested and
published on its own.
"""

from __future__ import annotations

from typing import Final
from urllib.parse import quote

__all__ = ["JSONRPC_PATH", "image_path"]

#: Path of Kodi's JSON-RPC endpoint on its web server.
JSONRPC_PATH: Final = "/jsonrpc"


def image_path(kodi_image_url: str) -> str:
    """Return the web server path that serves a Kodi ``image://`` URL.

    Kodi serves its pictures at ``/image/<url-encoded image:// URL>``.
    """
    if not kodi_image_url.startswith("image://"):
        raise ValueError("not a Kodi image URL")
    return "/image/" + quote(kodi_image_url, safe="")
