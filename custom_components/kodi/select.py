"""The audio track and subtitle selects: what plays now, and a switch by label."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from homeassistant.components.select import SelectEntity

from .const import DOMAIN
from .entity import KodiEntity, refusal
from .lib.labels import OFF, audio_label, label_map, subtitle_label

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from . import KodiConfigEntry
    from .coordinator import KodiCoordinator
    from .lib.models import PlayerState

PARALLEL_UPDATES = 0

#: Player states in which Kodi has streams to choose from.
ACTIVE: Final = frozenset({"playing", "paused", "buffering"})


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KodiConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the two selects of one box."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([KodiAudioTrack(coordinator, entry), KodiSubtitle(coordinator, entry)])


class KodiStreamSelect(KodiEntity, SelectEntity):
    """What the two selects share: options from the playing item, unavailable otherwise."""

    def __init__(self, coordinator: KodiCoordinator, entry: ConfigEntry, key: str) -> None:
        """Create the select."""
        super().__init__(coordinator, entry, key)

    @property
    def _player(self) -> PlayerState:
        return self.coordinator.data.player

    @property
    def available(self) -> bool:
        """Only while something plays and Kodi lists its streams."""
        data = self.coordinator.data
        return super().available and data.available and self._player.state in ACTIVE

    # `_labels` (label -> stream index) and `_switch` are made by the two selects below.
    _labels: Callable[[], dict[str, int]]
    _switch: Callable[[str, int], Awaitable[None]]

    @property
    def options(self) -> list[str]:
        """The labels of the current item's streams."""
        return list(self._labels())

    async def async_select_option(self, option: str) -> None:
        """Switch to the stream with this label, by its index, as the list is now."""
        if not isinstance(option, str):
            raise refusal("invalid_format", "an option is a text")
        labels = self._labels()
        if option not in labels:
            raise refusal("invalid_format", "this option is not among the current choices")
        await self._switch(option, labels[option])


class KodiAudioTrack(KodiStreamSelect):
    """The audio track of what plays."""

    def __init__(self, coordinator: KodiCoordinator, entry: ConfigEntry) -> None:
        """Create the select."""
        super().__init__(coordinator, entry, "audio_track")

    def _labels(self) -> dict[str, int]:
        return label_map(self._player.audio_streams, audio_label)

    @property
    def current_option(self) -> str | None:
        """The label of the track that plays."""
        current = self._player.current_audio
        return next((k for k, v in self._labels().items() if v == current), None)

    async def _switch(self, option: str, index: int) -> None:  # noqa: ARG002
        await self.control("audio_stream", index)


class KodiSubtitle(KodiStreamSelect):
    """The subtitle of what plays, or `Off`."""

    def __init__(self, coordinator: KodiCoordinator, entry: ConfigEntry) -> None:
        """Create the select."""
        super().__init__(coordinator, entry, "subtitle")

    def _labels(self) -> dict[str, int]:
        return label_map(self._player.subtitles, subtitle_label)

    @property
    def options(self) -> list[str]:
        """`Off` and the labels of the current item's subtitles."""
        return [OFF, *self._labels()]

    @property
    def current_option(self) -> str | None:
        """`Off`, or the label of the subtitle that shows."""
        player = self._player
        if not player.subtitles_on or player.current_subtitle is None:
            return OFF
        found = next((k for k, v in self._labels().items() if v == player.current_subtitle), None)
        return found or OFF

    async def async_select_option(self, option: str) -> None:
        """`Off` hides the subtitles; any other label shows that subtitle."""
        if option == OFF:
            await self._switch(option, -1)
            return
        await super().async_select_option(option)

    async def _switch(self, option: str, index: int) -> None:
        if option == OFF:
            await self.control("subtitles_on", value=False)
        else:
            await self.control("subtitle", index)
