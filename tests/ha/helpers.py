"""Small helpers for the websocket tests."""

from __future__ import annotations

import asyncio

FILM = {"movieid": 268}
ADDON = {"file": "plugin://plugin.video.jellyfin/?id=item-0628&mode=play&server=None"}


async def subscribe(ws, entry, **extra):
    """Subscribe to one box; returns ``(message id, first state)``."""
    await ws.send_json_auto_id(
        {"type": "kodi_remote/subscribe", "entry_id": entry.entry_id, **extra}
    )
    result = await ws.receive_json()
    assert result["success"], result
    message_id = result["id"]
    return message_id, (await ws.receive_json())["event"]["state"]


async def next_state(ws, timeout=3.0):  # noqa: ASYNC109
    """The state of the next event."""
    async with asyncio.timeout(timeout):
        return (await ws.receive_json())["event"]["state"]


async def state_where(ws, test, timeout=4.0):  # noqa: ASYNC109
    """Read events until ``test(state)`` is true; returns that state."""
    async with asyncio.timeout(timeout):
        while True:
            state = await next_state(ws, timeout)
            if test(state):
                return state


async def no_event(ws, wait=0.4):
    """Assert that nothing arrives within ``wait`` seconds."""
    try:
        async with asyncio.timeout(wait):
            message = await ws.receive_json()
    except TimeoutError:
        return
    raise AssertionError(f"unexpected message: {message}")


async def call(ws, entry, type_, **fields):
    """Send one command and return the whole answer."""
    await ws.send_json_auto_id({"type": type_, "entry_id": entry.entry_id, **fields})
    return await ws.receive_json()


async def control(ws, entry, action, **fields):
    """Send a `control` command and return the whole answer."""
    return await call(ws, entry, "kodi_remote/control", action=action, **fields)


LIBRARY_PREFIXES = ("VideoLibrary.", "AudioLibrary.", "Files.", "Addons.", "Playlist.")


def library_calls(sim):
    """The Kodi calls a library command made (the box's own polling is left out)."""
    return [c for c in sim.calls if c.method.startswith(LIBRARY_PREFIXES)]
