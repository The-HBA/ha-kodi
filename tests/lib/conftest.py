"""Simulator fixtures for the client tests."""

from __future__ import annotations

import aiohttp
import pytest

from custom_components.kodi_remote.lib.client import KodiClient
from tools.kodi_sim.pytest_plugin import kodi_client, kodi_sim  # noqa: F401


@pytest.fixture
async def client(kodi_sim):  # noqa: F811
    async with aiohttp.ClientSession() as session:
        yield KodiClient(
            session,
            kodi_sim.host,
            kodi_sim.port,
            username=kodi_sim.username,
            password=kodi_sim.password,
        )
