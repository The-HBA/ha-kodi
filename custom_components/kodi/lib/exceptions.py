"""Errors of the Kodi client; ``code`` is one of the shared error codes of docs/contracts.md."""

from __future__ import annotations

from typing import Any


class KodiError(Exception):
    """Base class of every client error."""

    code = "kodi_error"

    def __init__(self, message: str = "", *, rpc_code: int | None = None, data: Any = None) -> None:
        """Keep Kodi's own code and data next to the message."""
        super().__init__(message or self.code)
        self.message = message or self.code
        self.rpc_code = rpc_code
        self.data = data


class KodiConnectionError(KodiError):
    """Kodi does not answer (box off, asleep, wrong address)."""

    code = "kodi_unreachable"


class KodiAuthError(KodiError):
    """Kodi answered 401 (wrong or changed user name or password)."""

    code = "kodi_auth"


class KodiTimeoutError(KodiError):
    """Kodi did not answer within the limit."""

    code = "timeout"


class KodiRpcError(KodiError):
    """Kodi answered a JSON-RPC error; the message carries Kodi's code and message."""

    code = "kodi_error"
