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


async def settle(test, timeout=4.0):  # noqa: ASYNC109
    """Wait until ``test()`` is true (the box's state follows a command a moment later)."""
    async with asyncio.timeout(timeout):
        while not test():  # noqa: ASYNC110
            await asyncio.sleep(0.05)


def entity_id(hass, entry, domain, key):
    """The entity id of one entity of a box, found by its unique id (`<uuid>_<key>`)."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

    found = er.async_get(hass).async_get_entity_id(
        domain, "kodi_remote", entry.unique_id if key == "player" else f"{entry.unique_id}_{key}"
    )
    assert found, f"no {domain} entity {key}"
    return found


async def plain_user(hass, name="plain"):
    """A user who is not an administrator but may control every entity."""
    from homeassistant.auth import const  # noqa: PLC0415

    if await hass.auth.async_get_owner() is None:  # the first user created becomes the owner
        await hass.auth.async_create_user("owner", group_ids=[const.GROUP_ID_ADMIN])
    return await hass.auth.async_create_user(name, group_ids=[const.GROUP_ID_USER])


async def enable(hass, entry, domain, *keys):
    """Switch on entities that are off by default, and reload the box so they are added."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

    registry = er.async_get(hass)
    for key in keys:
        found = registry.async_get_entity_id(domain, "kodi_remote", f"{entry.unique_id}_{key}")
        assert found, f"no {domain} entity {key}"
        registry.async_update_entity(found, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    return [entity_id(hass, entry, domain, key) for key in keys]
