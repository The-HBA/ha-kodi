"""Fixtures for tests that need a Kodi box. In a `conftest.py`:

from tools.kodi_sim.pytest_plugin import kodi_client, kodi_sim  # noqa: F401
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import aiohttp
import pytest

from .client import RpcClient
from .sim import KodiSim

if TYPE_CHECKING:
    from collections.abc import AsyncIterator


@pytest.fixture
async def kodi_sim(socket_enabled: None) -> AsyncIterator[KodiSim]:  # noqa: ARG001
    """A running simulator on 127.0.0.1 with a websocket, answering from the Kodi 21 recording."""
    async with KodiSim(websocket=True) as sim:
        yield sim


@pytest.fixture
async def kodi_client(kodi_sim: KodiSim) -> AsyncIterator[RpcClient]:
    """A client with the simulator's login."""
    async with aiohttp.ClientSession() as session:
        yield RpcClient(kodi_sim, session)
