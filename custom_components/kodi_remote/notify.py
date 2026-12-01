"""The notify entity: a message on the TV through Kodi's own notification."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Final

from homeassistant.components.notify import NotifyEntity

from .const import DOMAIN
from .entity import KodiEntity, refusal

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from . import KodiConfigEntry
    from .coordinator import KodiCoordinator

PARALLEL_UPDATES = 1

DEFAULT_TITLE: Final = "Home Assistant"
DISPLAY_MS: Final = 5000
MAX_MESSAGE: Final = 500
MAX_TITLE: Final = 100
#: Everything below a space except a new line (and tab), and the delete character.
#: Also the C1 controls, line and paragraph separators, and the bidirectional and invisible marks.
CONTROL: Final = re.compile(
    "[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]"
)
#: Kodi expands `$INFO[...]`, `$LOCALIZE[...]`, `$VAR[...]` and the like in labels.
LABEL_FUNCTION: Final = re.compile(r"\$\s*[A-Za-z]+\s*\[")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KodiConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the notify entity of one box."""
    async_add_entities([KodiNotify(hass.data[DOMAIN][entry.entry_id], entry)])


def check_text(value: Any, what: str, limit: int, *, required: bool) -> str:
    """Return the text trimmed, or raise `invalid_format`; nothing is cut short."""
    if not isinstance(value, str):
        raise refusal("invalid_format", f"{what} is a text")
    text = value.strip()
    if required and not text:
        raise refusal("invalid_format", f"{what} must not be empty")
    if len(text) > limit:
        raise refusal("invalid_format", f"{what} is at most {limit} characters")
    if CONTROL.search(text):
        raise refusal("invalid_format", f"{what} holds control characters")
    if LABEL_FUNCTION.search(text):
        raise refusal("invalid_format", f"{what} must not hold Kodi label functions like $INFO[")
    return text


class KodiNotify(KodiEntity, NotifyEntity):
    """`notify.send_message` shows a message on the TV for 5 seconds."""

    def __init__(self, coordinator: KodiCoordinator, entry: ConfigEntry) -> None:
        """Create the entity."""
        super().__init__(coordinator, entry, "notify")

    @property
    def available(self) -> bool:
        """Whether Kodi answers."""
        return super().available and self.coordinator.data.available

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        """Show the message; the title is "Home Assistant" when none is given."""
        text = check_text(message, "message", MAX_MESSAGE, required=True)
        heading = (
            DEFAULT_TITLE
            if title is None
            else check_text(title, "title", MAX_TITLE, required=False) or DEFAULT_TITLE
        )
        async with self.guard(kick=False):
            await self.client.call(
                "GUI.ShowNotification",
                {"title": heading, "message": text, "displaytime": DISPLAY_MS},
            )
