"""The remote of a Kodi box: keys and Kodi actions sent one after the other."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, Final

from homeassistant.components.remote import (
    ATTR_DELAY_SECS,
    ATTR_NUM_REPEATS,
    DEFAULT_DELAY_SECS,
    RemoteEntity,
)

from .const import DOMAIN
from .entity import KodiEntity, refusal

if TYPE_CHECKING:
    from collections.abc import Iterable

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from . import KodiConfigEntry
    from .coordinator import KodiCoordinator

PARALLEL_UPDATES = 0  # a slow subtitle search must not hold back a pause

#: Key -> action of the fixed list (contracts C1, `control`).
KEYS: Final = {
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "select": "select",
    "back": "back",
    "home": "home",
    "info": "info",
    "menu": "context_menu",
    "osd": "osd",
    "play_pause": "play_pause",
    "stop": "stop",
    "next": "next",
    "previous": "previous",
    "volume_up": "volume_up",
    "volume_down": "volume_down",
    "mute": "mute",
    "fullscreen": "fullscreen",
}
MAX_REPEATS: Final = 100
MAX_DELAY: Final = 10.0
MAX_SENDS: Final = 200
MAX_TOTAL_DELAY: Final = 60.0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KodiConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the remote of one box."""
    async_add_entities([KodiRemote(hass.data[DOMAIN][entry.entry_id], entry)])


def check_send(commands: list[Any], repeats: Any, delay: Any) -> None:
    """Refuse commands, repeats or a delay that are of the wrong type or too large."""
    if not commands or not all(isinstance(c, str) for c in commands):
        raise refusal("invalid_format", "command is a list of texts")
    if not _is_number(repeats, int) or not 1 <= repeats <= MAX_REPEATS:
        raise refusal("invalid_format", f"num_repeats is a whole number, 1 to {MAX_REPEATS}")
    if not _is_number(delay, int | float) or not 0 <= delay <= MAX_DELAY:
        raise refusal("invalid_format", f"delay_secs is from 0 to {MAX_DELAY} seconds")
    if (len(commands) * repeats - 1) * delay > MAX_TOTAL_DELAY:
        raise refusal("invalid_format", f"the delays add up to more than {MAX_TOTAL_DELAY:g} s")
    if len(commands) * repeats > MAX_SENDS:
        raise refusal("invalid_format", f"at most {MAX_SENDS} keys in one call")


def _is_number(value: Any, kind: Any) -> bool:
    return isinstance(value, kind) and not isinstance(value, bool)


class KodiRemote(KodiEntity, RemoteEntity):
    """On while Kodi answers; `send_command` sends keys or Kodi action names."""

    def __init__(self, coordinator: KodiCoordinator, entry: ConfigEntry) -> None:
        """Create the remote."""
        super().__init__(coordinator, entry, "remote")

    @property
    def is_on(self) -> bool:
        """Whether Kodi answers."""
        return self.coordinator.data.available

    async def async_send_command(self, command: Iterable[str], **kwargs: Any) -> None:
        """Send each command, ``num_repeats`` times, ``delay_secs`` apart."""
        commands = [command] if isinstance(command, str) else list(command)
        repeats = kwargs.get(ATTR_NUM_REPEATS, 1)
        delay = kwargs.get(ATTR_DELAY_SECS, DEFAULT_DELAY_SECS)
        check_send(commands, repeats, delay)
        # Check every name before the first key goes out: a typo must not leave half a sequence.
        names = [c.strip().casefold() for c in commands]
        for name in names:
            if name not in KEYS:  # names, and who may send them, are checked before the first key
                await self.check_action(name)
        first = True
        for _ in range(repeats):
            for name in names:
                if not first and delay:
                    await asyncio.sleep(delay)
                first = False
                if name in KEYS:
                    await self.control(KEYS[name])
                else:
                    await self.execute_action(name)

    async def async_learn_command(self, **kwargs: Any) -> None:  # noqa: ARG002
        """Kodi learns nothing from the remote: refuse with a clear message."""
        raise refusal("not_supported", "learning commands is not possible with Kodi")

    async def async_delete_command(self, **kwargs: Any) -> None:  # noqa: ARG002
        """There is nothing to delete."""
        raise refusal("not_supported", "there are no learned commands to delete")
