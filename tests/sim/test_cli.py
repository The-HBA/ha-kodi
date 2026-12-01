"""The command line start."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys

import aiohttp

ROOT = Path(__file__).resolve().parents[2]


async def test_the_command_line_serves_the_recording(socket_enabled: None) -> None:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "tools.kodi_sim",
        "--fixtures",
        str(ROOT / "tests" / "fixtures" / "kodi21"),
        "--port",
        "0",
        "--ws-port",
        "0",
        "--user",
        "tester",
        "--password",
        "pw",
        cwd=ROOT,
        stdout=asyncio.subprocess.PIPE,
    )
    try:
        assert process.stdout is not None
        line = (await asyncio.wait_for(process.stdout.readline(), 20)).decode()
        url = line.split()[2]
        assert url.startswith("http://127.0.0.1:")
        async with aiohttp.ClientSession(
            headers={"Authorization": aiohttp.encode_basic_auth("tester", "pw")}
        ) as session:
            body = {"jsonrpc": "2.0", "id": 1, "method": "JSONRPC.Version"}
            async with session.post(url, json=body) as response:
                assert (await response.json())["result"]["version"]["major"] == 13
        async with aiohttp.ClientSession() as session, session.post(url, json=body) as response:
            assert response.status == 401
    finally:
        process.terminate()
        await process.wait()
