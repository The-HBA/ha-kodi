"""A small JSON-RPC client for talking to the simulator in tests."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import aiohttp

    from .sim import KodiSim


class KodiRpcError(Exception):
    """Kodi answered with a JSON-RPC error."""

    def __init__(self, error: dict[str, Any]) -> None:
        super().__init__(f"{error.get('code')}: {error.get('message')}")
        self.error = error
        self.code = error.get("code")


class RpcClient:
    """Posts JSON-RPC calls to a `KodiSim` with its login."""

    def __init__(self, sim: KodiSim, session: aiohttp.ClientSession) -> None:
        self.sim = sim
        self.session = session
        self._id = 0

    async def raw(
        self, payload: Any, *, headers: dict[str, str] | None = None
    ) -> aiohttp.ClientResponse:
        """Post any payload; the caller reads the response."""
        return await self.session.post(
            f"{self.sim.url}/jsonrpc",
            json=payload,
            headers=self.sim.auth_header if headers is None else headers,
        )

    async def reply(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """The whole JSON-RPC answer, error or not."""
        self._id += 1
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            body["params"] = params
        async with await self.raw(body) as response:
            return await response.json()

    async def call(self, method: str, **params: Any) -> Any:
        """The result; raises `KodiRpcError` for an error answer."""
        answer = await self.reply(method, params or None)
        if "error" in answer:
            raise KodiRpcError(answer["error"])
        return answer["result"]
