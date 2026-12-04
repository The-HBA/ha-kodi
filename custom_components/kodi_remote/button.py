"""The buttons: scan and clean the library, reboot the box. Administrators only."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory

from .const import DOMAIN
from .entity import KodiEntity, refusal
from .lib.admin import Admin
from .sensor import counts_of

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from . import KodiConfigEntry
    from .coordinator import KodiCoordinator

PARALLEL_UPDATES = 1  # one power or library action at a time

#: Buttons whose action changes the library: the counts follow.
LIBRARY_BUTTONS: Final = ("scan_video", "scan_music", "clean_video", "clean_music")
BUTTONS: Final = (*LIBRARY_BUTTONS, "reboot")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KodiConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the buttons of one box."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([KodiButton(coordinator, entry, key) for key in BUTTONS])


class KodiButton(KodiEntity, ButtonEntity):
    """One system action of the fixed list (the same list `kodi_remote/system` uses)."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: KodiCoordinator, entry: ConfigEntry, key: str) -> None:
        """Create the button; the key is also the system action."""
        super().__init__(coordinator, entry, key)
        self._action = key
        if key == "reboot":
            self._attr_device_class = ButtonDeviceClass.RESTART

    @property
    def available(self) -> bool:
        """Whether Kodi answers."""
        return super().available and self.coordinator.data.available

    async def async_press(self) -> None:
        """Run the action when the caller may (administrators, or the option `open_admin`)."""
        if not await self.may_admin():
            raise refusal("unauthorized", f"{self._action} is for administrators")
        async with self.guard():
            await Admin(self.client).system(self._action)
        if self._action in LIBRARY_BUTTONS:
            counts_of(self.hass, self.entry).after_maintenance()
