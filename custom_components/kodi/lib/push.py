"""Optional push from Kodi's websocket (port 9090, no password); no Home Assistant imports."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import TYPE_CHECKING, Any, Final

import aiohttp

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

_LOGGER = logging.getLogger(__name__)

#: Notification families that change what the cards show.
WATCHED_PREFIXES: Final = ("Player.On", "Input.On", "System.On", "GUI.On", "Application.On")
BACKOFF: Final = (1.0, 2.0, 5.0, 10.0, 30.0, 60.0)

type MessageCallback = Callable[[str, Any], None]
type ConnectionCallback = Callable[[bool], None]


class KodiPush:
    """Keeps one websocket to Kodi open and passes its notifications on.

    ``on_message(method, data)`` gets every watched notification; ``on_connection(up)`` is
    called when the socket opens (True) and when it closes or cannot be opened (False, once
    per outage). Reconnects with growing waits (``backoff`` seconds) until `stop`.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int,
        *,
        on_message: MessageCallback,
        on_connection: ConnectionCallback,
        backoff: Sequence[float] = BACKOFF,
    ) -> None:
        """Prepare the listener; `start` opens the socket."""
        self._session = session
        self.host = host
        self.port = port
        self._on_message = on_message
        self._on_connection = on_connection
        self._backoff = tuple(backoff) or BACKOFF
        self._task: asyncio.Task[None] | None = None
        self._connected = False
        self.attempts = 0

    @property
    def connected(self) -> bool:
        """Whether the socket is open now."""
        return self._connected

    @property
    def url(self) -> str:
        """Address of Kodi's websocket."""
        host = f"[{self.host}]" if ":" in self.host and not self.host.startswith("[") else self.host
        return f"ws://{host}:{self.port}/jsonrpc"

    def start(self) -> None:
        """Start listening in the background; calling it twice does nothing."""
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._run(), name="kodi push")

    async def stop(self) -> None:
        """Stop listening and close the socket."""
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        self._set(up=False)

    def _set(self, *, up: bool) -> None:
        if up == self._connected:
            return
        self._connected = up
        try:
            self._on_connection(up)
        except Exception:
            _LOGGER.exception("Kodi push connection callback failed")

    def _handle(self, text: str) -> None:
        try:
            message = json.loads(text)
        except ValueError:
            return
        for entry in message if isinstance(message, list) else [message]:
            if not isinstance(entry, dict):
                continue
            method = entry.get("method")
            if not isinstance(method, str) or not method.startswith(WATCHED_PREFIXES):
                continue
            params = entry.get("params")
            data = params.get("data") if isinstance(params, dict) else None
            try:
                self._on_message(method, data)
            except Exception:
                _LOGGER.exception("Kodi push message callback failed")

    async def _run(self) -> None:
        failures = 0
        while True:
            self.attempts += 1
            try:
                async with self._session.ws_connect(
                    self.url, heartbeat=30, timeout=aiohttp.ClientWSTimeout(ws_close=10.0)
                ) as socket:
                    failures = 0
                    self._set(up=True)
                    async for message in socket:
                        if message.type == aiohttp.WSMsgType.TEXT:
                            self._handle(message.data)
                        elif message.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            break
            except (aiohttp.ClientError, TimeoutError, OSError) as err:
                _LOGGER.debug("Kodi websocket: %s", err)
            self._set(up=False)
            await asyncio.sleep(self._backoff[min(failures, len(self._backoff) - 1)])
            failures += 1
