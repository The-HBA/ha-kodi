"""The simulated Kodi box: an HTTP JSON-RPC server (and an optional websocket) over recordings."""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
from pathlib import Path
import secrets
import struct
from typing import TYPE_CHECKING, Any, Self
import zlib

from aiohttp import WSMsgType, web

from .core import Call, RpcError, StartSequence, failed, invalid_params, is_write
from .info import InfoMixin
from .library import DETAILS, LISTS
from .schema import ParamError
from .store import FixtureStore, copy

if TYPE_CHECKING:
    from types import TracebackType

DEFAULT_FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "kodi21"


def _png(size: int = 8) -> bytes:
    """A small grey square, so `/image/` has something to send."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    rows = b"".join(b"\x00" + b"\x80" * size for _ in range(size))
    header = struct.pack(">IIBBBBB", size, size, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


PLACEHOLDER_IMAGE = _png()


class KodiSim(InfoMixin):
    """
    A Kodi box that answers from a recording.

        async with KodiSim() as sim:
            ...  # call sim.url + "/jsonrpc" with sim.username and sim.password
            sim.writes  # every call that changed something, in order

    Unrecorded writes are checked against Kodi's own parameter descriptions and answered "OK".
    """

    def __init__(
        self,
        fixtures: Path | str | None = None,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        websocket: bool = False,
        ws_port: int = 0,
        username: str = "user-1",
        password: str = "secret-removed",  # noqa: S107
        start_sequence: bool | StartSequence = False,
    ) -> None:
        super().__init__()
        self.store = FixtureStore(Path(fixtures) if fixtures else DEFAULT_FIXTURES)
        self.host, self.port, self.ws_port = host, port, ws_port
        self.websocket = websocket
        if start_sequence:
            self.start_sequence = (
                start_sequence if isinstance(start_sequence, StartSequence) else StartSequence()
            )
        self.username, self.password = username, password
        self.image_requests: list[str] = []
        self.sockets: set[web.WebSocketResponse] = set()
        self._runners: list[web.AppRunner] = []
        for name in dir(type(self)):
            for method in getattr(getattr(type(self), name, None), "rpc_names", ()):
                self.handlers[method] = getattr(self, name)

    # --- running -----------------------------------------------------------------------

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def ws_url(self) -> str:
        return f"ws://{self.host}:{self.ws_port}/jsonrpc"

    async def _serve(self, app: web.Application, port: int) -> int:
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, self.host, port).start()
        self._runners.append(runner)
        return int(runner.addresses[0][1])

    async def start(self) -> None:
        http = web.Application()
        http.router.add_route("*", "/jsonrpc", self._http_rpc)
        http.router.add_get("/image/{tail:.*}", self._image)
        self.port = await self._serve(http, self.port)
        if self.websocket:
            sockets = web.Application()
            sockets.router.add_get("/jsonrpc", self._ws)
            sockets.router.add_get("/", self._ws)
            self.ws_port = await self._serve(sockets, self.ws_port)

    async def stop(self) -> None:
        for socket in list(self.sockets):
            await socket.close()
        for runner in self._runners:
            await runner.cleanup()
        self._runners.clear()

    async def __aenter__(self) -> Self:
        await self.start()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.stop()

    # --- helpers for tests -------------------------------------------------------------

    @property
    def auth_header(self) -> dict[str, str]:
        token = base64.b64encode(f"{self.username}:{self.password}".encode()).decode()
        return {"Authorization": f"Basic {token}"}

    def writes_of(self, method: str) -> list[dict[str, Any]]:
        """The parameters of every recorded write of one method, in order."""
        return [w.params for w in self.writes if w.method == method]

    async def open_keyboard(
        self, title: str = "Search", kind: str = "keyboard", value: str = ""
    ) -> None:
        """Show an on-screen keyboard, as an add-on asking for text does."""
        self.show_keyboard(title, kind, value)
        await self.flush()

    async def dismiss_keyboard(self) -> None:
        self.close_keyboard()
        await self.flush()

    async def flush(self) -> None:
        """Send the notifications that are waiting to every websocket client."""
        pending, self.pending = self.pending, []
        for message in pending:
            for socket in list(self.sockets):
                if not socket.closed:
                    await socket.send_json(message)

    # --- answering ---------------------------------------------------------------------

    def _recorded(self, method: str, params: dict[str, Any]) -> Any:
        entry = self.store.exact(method, params, self.states())
        entry = entry or self.store.default(method, self.states())
        if entry is None:
            if is_write(method):
                return self._write_result(method)
            raise failed()
        return self.entry_result(entry)

    def _write_result(self, method: str) -> Any:
        schema = self.store.schema
        returns = (schema.methods.get(method, {}).get("returns") if schema else None) or {}
        return True if returns.get("type") == "boolean" else "OK"

    def _answer(self, method: str, params: dict[str, Any]) -> Any:
        if method in self.handlers:
            return self.handlers[method](params)
        if method in LISTS:
            return self.list_answer(method, params)
        if method in DETAILS:
            return self.detail_answer(method, params)
        if method == "Files.GetDirectory":
            return self.directory_answer(params)
        if method == "Files.GetFileDetails":
            return self.file_details(params)
        return self._recorded(method, params)

    def execute(self, method: str, params: Any) -> Any:
        """Answer one call, or raise `RpcError`."""
        schema = self.store.schema
        if schema:
            if not schema.has_method(method):
                raise RpcError(-32601, "Method not found.")
            try:
                params = schema.normalise(method, params)
            except ParamError as err:
                raise invalid_params(method, err.message, err.name) from err
        elif not isinstance(params, dict):
            params = {}
        params = copy(params)
        self.tick()
        recorded = self.store.exact(method, params, ["idle"])
        if recorded and recorded.error:
            self.calls.append(Call(method, params))
            raise RpcError(
                recorded.error.get("code", -32000),
                recorded.error["message"],
                recorded.error.get("data"),
            )
        self.calls.append(Call(method, params))
        if is_write(method):
            self.writes.append(Call(method, copy(params)))
        return self._answer(method, params)

    async def _hang(self, request: dict[str, Any]) -> None:
        """Stay silent for a call that the box was recorded not to answer (an add-on timeout)."""
        params = request.get("params")
        if request["method"] != "Files.GetDirectory" or not isinstance(params, dict):
            return
        entry = self.store.exact("Files.GetDirectory", params, ["idle"])
        if entry and entry.error and "code" not in entry.error:
            await asyncio.sleep(self.hang_seconds)

    async def _call(self, request: Any) -> dict[str, Any] | None:
        if not isinstance(request, dict) or not isinstance(request.get("method"), str):
            return {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid request."},
            }
        reply: dict[str, Any] = {"jsonrpc": "2.0", "id": request.get("id")}
        await self._hang(request)
        try:
            reply["result"] = self.execute(request["method"], request.get("params"))
        except RpcError as err:
            reply["error"] = err.body
        await self.flush()
        return None if "id" not in request else reply

    async def handle_text(self, text: str) -> str | None:
        """Answer one JSON-RPC request or batch; None when nothing is to be sent back."""
        try:
            payload = json.loads(text)
        except ValueError:
            return json.dumps(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error."}}
            )
        if isinstance(payload, list):
            if not payload:
                return json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32600, "message": "Invalid request."},
                    }
                )
            replies = [r for r in [await self._call(p) for p in payload] if r is not None]
            return json.dumps(replies) if replies else None
        reply = await self._call(payload)
        return None if reply is None else json.dumps(reply)

    # --- http and websocket ------------------------------------------------------------

    def _authorized(self, request: web.Request) -> bool:
        header = request.headers.get("Authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "basic":
            return False
        try:
            given = base64.b64decode(token, validate=True).decode()
        except binascii.Error, UnicodeDecodeError:
            return False
        return secrets.compare_digest(given, f"{self.username}:{self.password}")

    @staticmethod
    def _unauthorized() -> web.Response:
        return web.Response(status=401, headers={"WWW-Authenticate": 'Basic realm="XBMC"'})

    async def _http_rpc(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return self._unauthorized()
        if request.method == "POST":
            text = await request.text()
        elif request.method == "GET" and "request" in request.query:
            text = request.query["request"]
        else:
            return web.Response(status=405)
        reply = await self.handle_text(text)
        if reply is None:
            return web.Response(status=200)
        return web.Response(text=reply, content_type="application/json")

    async def _image(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return self._unauthorized()
        # aiohttp has taken off the one level of URL encoding Kodi takes off too.
        self.image_requests.append(request.match_info["tail"])
        # The real Kodi names no content type for pictures (aiohttp then says octet-stream).
        return web.Response(body=PLACEHOLDER_IMAGE)

    async def _ws(self, request: web.Request) -> web.WebSocketResponse:
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        self.sockets.add(socket)
        try:
            async for message in socket:
                if message.type == WSMsgType.TEXT:
                    reply = await self.handle_text(message.data)
                    if reply is not None:
                        await socket.send_str(reply)
        finally:
            self.sockets.discard(socket)
        return socket
