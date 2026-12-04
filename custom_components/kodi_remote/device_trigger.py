"""Device triggers `turn_on` and `turn_off`, fired as `kodi_remote.turn_on` and `.turn_off`."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from homeassistant.components.device_automation import DEVICE_TRIGGER_BASE_SCHEMA
from homeassistant.components.media_player import DOMAIN as MEDIA_PLAYER_DOMAIN
from homeassistant.components.remote import DOMAIN as REMOTE_DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_DEVICE_ID,
    CONF_DOMAIN,
    CONF_ENTITY_ID,
    CONF_PLATFORM,
    CONF_TYPE,
)
from homeassistant.core import CALLBACK_TYPE, Event, HassJob, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, entity_registry as er
import voluptuous as vol

from .const import DOMAIN
from .entity import EVENT_TURN_OFF, EVENT_TURN_ON

if TYPE_CHECKING:
    from homeassistant.helpers.trigger import TriggerActionType, TriggerInfo
    from homeassistant.helpers.typing import ConfigType

TRIGGER_TYPES: Final = {"turn_on": EVENT_TURN_ON, "turn_off": EVENT_TURN_OFF}

TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend(
    {
        vol.Required(CONF_ENTITY_ID): cv.entity_id_or_uuid,
        vol.Required(CONF_TYPE): vol.In(TRIGGER_TYPES),
    }
)


async def async_get_triggers(hass: HomeAssistant, device_id: str) -> list[dict[str, str]]:
    """List the triggers of the media player and the remote of a box."""
    registry = er.async_get(hass)
    return [
        {
            CONF_PLATFORM: "device",
            CONF_DEVICE_ID: device_id,
            CONF_DOMAIN: DOMAIN,
            CONF_ENTITY_ID: entry.id,
            CONF_TYPE: trigger_type,
        }
        for entry in er.async_entries_for_device(registry, device_id)
        if entry.domain in (MEDIA_PLAYER_DOMAIN, REMOTE_DOMAIN) and entry.platform == DOMAIN
        for trigger_type in TRIGGER_TYPES
    ]


async def async_attach_trigger(
    hass: HomeAssistant,
    config: ConfigType,
    action: TriggerActionType,
    trigger_info: TriggerInfo,
) -> CALLBACK_TYPE:
    """Run the action when the entity is asked to turn on or off."""
    event_type = TRIGGER_TYPES[config[CONF_TYPE]]
    entity_id = er.async_resolve_entity_id(er.async_get(hass), config[ATTR_ENTITY_ID])
    trigger_data = trigger_info["trigger_data"]
    job = HassJob(action)

    @callback
    def handle(event: Event) -> None:
        if event.data.get(ATTR_ENTITY_ID) == entity_id:
            hass.async_run_hass_job(
                job,
                {
                    "trigger": {
                        **trigger_data,
                        **config,
                        "description": event_type,
                        "entity_id": entity_id,
                    }
                },
                event.context,
            )

    return hass.bus.async_listen(event_type, handle)
