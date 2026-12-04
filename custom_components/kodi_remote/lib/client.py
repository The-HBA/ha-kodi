# ruff: noqa: ASYNC109
"""Async JSON-RPC client for Kodi's web server (HTTP only; the websocket is a later step)."""

from __future__ import annotations

import asyncio
import base64
from typing import TYPE_CHECKING, Any, Final

import aiohttp

from . import JSONRPC_PATH
from .exceptions import (
    KodiAuthError,
    KodiConnectionError,
    KodiError,
    KodiRpcError,
    KodiTimeoutError,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

DEFAULT_TIMEOUT: Final = 10.0
HTTP_UNAUTHORIZED: Final = 401
HTTP_NOT_FOUND: Final = 404

type Call = tuple[str, dict[str, Any] | None]


def _rpc_error(error: Any) -> KodiRpcError:
    if not isinstance(error, dict):
        return KodiRpcError(f"invalid error: {error!r}")
    return KodiRpcError(
        f"{error.get('code')}: {error.get('message')}",
        rpc_code=error.get("code"),
        data=error.get("data"),
    )


class KodiPayloadTooLarge(KodiError):  # noqa: N818
    """A file from Kodi is larger than the limit."""

    code = "invalid_format"


class KodiClient:
    """Talks to one Kodi box over HTTP with basic auth."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int = 8080,
        *,
        ssl: bool = False,
        username: str | None = None,
        password: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """Prepare a client; nothing is sent until the first call."""
        self._session = session
        self.host = host
        self.port = port
        self.ssl = ssl
        self.timeout = timeout
        self._headers = (
            {
                "Authorization": "Basic "
                + base64.b64encode(f"{username}:{password or ''}".encode()).decode()
            }
            if username
            else {}
        )
        self._id = 0

    @property
    def url(self) -> str:
        """Base address of the web server."""
        host = f"[{self.host}]" if ":" in self.host and not self.host.startswith("[") else self.host
        return f"{'https' if self.ssl else 'http'}://{host}:{self.port}"

    async def _post(self, payload: Any, timeout: float | None) -> Any:
        try:
            async with asyncio.timeout(self.timeout if timeout is None else timeout):
                response = await self._session.post(
                    self.url + JSONRPC_PATH, json=payload, headers=self._headers
                )
                async with response:
                    if response.status == HTTP_UNAUTHORIZED:
                        raise KodiAuthError("Kodi refused the user name or password")
                    if response.status >= 400:  # noqa: PLR2004
                        raise KodiConnectionError(f"HTTP {response.status}")
                    return await response.json(content_type=None)
        except TimeoutError as err:
            raise KodiTimeoutError("Kodi did not answer in time") from err
        except aiohttp.ClientError as err:
            raise KodiConnectionError(str(err) or type(err).__name__) from err
        except ValueError as err:
            raise KodiConnectionError("Kodi answered something that is not JSON") from err

    def _request(self, method: str, params: dict[str, Any] | None) -> dict[str, Any]:
        self._id += 1
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params:
            body["params"] = params
        return body

    async def call(
        self, method: str, params: dict[str, Any] | None = None, *, timeout: float | None = None
    ) -> Any:
        """Call one method and return its result."""
        answer = await self._post(self._request(method, params), timeout)
        if not isinstance(answer, dict):
            raise KodiConnectionError("unexpected answer from Kodi")
        if "error" in answer:
            raise _rpc_error(answer["error"])
        return answer.get("result")

    async def batch(
        self,
        calls: Sequence[Call],
        *,
        return_exceptions: bool = False,
        timeout: float | None = None,
    ) -> list[Any]:
        """Send several calls in one request; results come back in call order.

        A failed call raises its `KodiRpcError`, or sits in the list when ``return_exceptions``.
        """
        if not calls:
            return []
        requests = [self._request(method, params) for method, params in calls]
        answers = await self._post(requests, timeout)
        if isinstance(answers, dict) and "error" in answers:
            raise _rpc_error(answers["error"])
        if not isinstance(answers, list):
            raise KodiConnectionError("unexpected answer from Kodi")
        by_id = {a.get("id"): a for a in answers if isinstance(a, dict)}
        results: list[Any] = []
        for request in requests:
            answer = by_id.get(request["id"])
            if answer is None:
                outcome: Any = KodiRpcError("no answer for " + request["method"])
            elif "error" in answer:
                outcome = _rpc_error(answer["error"])
            else:
                outcome = answer.get("result")
            if isinstance(outcome, KodiError) and not return_exceptions:
                raise outcome
            results.append(outcome)
        return results

    async def get_bytes(
        self, path: str, *, max_bytes: int, timeout: float | None = None
    ) -> tuple[bytes, str] | None:
        """Fetch a file from the web server (a picture): ``(body, content type)``.

        Returns None when Kodi answers 404. Raises `KodiPayloadTooLarge` when the body passes
        ``max_bytes`` (the body is not read past that).
        """
        try:
            async with asyncio.timeout(self.timeout if timeout is None else timeout):
                response = await self._session.get(
                    self.url + path, headers=self._headers, allow_redirects=False
                )
                async with response:
                    if response.status == HTTP_UNAUTHORIZED:
                        raise KodiAuthError("Kodi refused the user name or password")
                    if response.status == HTTP_NOT_FOUND:
                        return None
                    if response.status >= 300:  # noqa: PLR2004
                        raise KodiConnectionError(f"HTTP {response.status}")
                    declared = response.content_length
                    if declared is not None and declared > max_bytes:
                        raise KodiPayloadTooLarge("picture too large")
                    body = bytearray()
                    async for chunk in response.content.iter_chunked(65536):
                        body += chunk
                        if len(body) > max_bytes:
                            raise KodiPayloadTooLarge("picture too large")
                    return bytes(body), response.headers.get("Content-Type", "")
        except TimeoutError as err:
            raise KodiTimeoutError("Kodi did not answer in time") from err
        except aiohttp.ClientError as err:
            raise KodiConnectionError(str(err) or type(err).__name__) from err

    # --- calls the config flow and diagnostics need ------------------------------------

    async def _dict(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        result = await self.call(method, params)
        if not isinstance(result, dict):
            raise KodiRpcError(f"{method} gave no usable answer")
        return result

    async def version(self) -> tuple[int, int, int]:
        """Return the JSON-RPC API version as (major, minor, patch)."""
        v = (await self._dict("JSONRPC.Version")).get("version")
        try:
            return int(v["major"]), int(v["minor"]), int(v.get("patch", 0))
        except (KeyError, TypeError, ValueError, AttributeError) as err:
            raise KodiRpcError("JSONRPC.Version gave no usable answer") from err

    async def permissions(self) -> dict[str, bool]:
        """Return what the login may do (`JSONRPC.Permission`)."""
        return {k: bool(v) for k, v in (await self._dict("JSONRPC.Permission")).items()}

    async def _label(self, label: str) -> str:
        labels = await self._dict("XBMC.GetInfoLabels", {"labels": [label]})
        return str(labels.get(label) or "")

    async def mac_address(self) -> str | None:
        """Return the lower-case MAC address without separators, or None when Kodi has none."""
        mac = "".join(
            c for c in (await self._label("Network.MacAddress")).lower() if c in "0123456789abcdef"
        )
        return mac if len(mac) == 12 else None  # noqa: PLR2004

    async def friendly_name(self) -> str | None:
        """Return the name the box gives itself (`System.FriendlyName`)."""
        return await self._label("System.FriendlyName") or None

    async def app_version(self) -> str | None:
        """Return the Kodi version such as ``21.2``."""
        props = await self._dict("Application.GetProperties", {"properties": ["version"]})
        v = props.get("version")
        if not isinstance(v, dict) or "major" not in v:
            return None
        return f"{v['major']}.{v.get('minor', 0)}"
