"""Config flow: zeroconf and manual setup; entries of the built-in Kodi integration load as is."""

from __future__ import annotations

import ipaddress
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
)
from homeassistant.core import callback
import voluptuous as vol

from . import client_from_data
from .const import (
    CONF_OPEN_ADMIN,
    CONF_SCAN_INTERVAL_ACTIVE,
    CONF_SCAN_INTERVAL_IDLE,
    CONF_SHOW_PANEL,
    CONF_SUBTITLE_TIMEOUT,
    CONF_TURN_OFF_ACTION,
    CONF_USE_WEBSOCKET,
    CONF_WAKE_BROADCAST,
    CONF_WAKE_MAC,
    CONF_WS_PORT,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL_ACTIVE,
    DEFAULT_SCAN_INTERVAL_IDLE,
    DEFAULT_SUBTITLE_TIMEOUT,
    DEFAULT_WS_PORT,
    DOMAIN,
    MIN_JSONRPC_MAJOR,
)
from .lib.exceptions import KodiAuthError, KodiConnectionError, KodiError, KodiTimeoutError
from .lib.wol import parse_mac

if TYPE_CHECKING:
    from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

REQUIRED_PERMISSIONS = ("ReadData", "ControlPlayback")
TURN_OFF_ACTIONS = ["none", "quit", "shutdown", "suspend", "hibernate", "reboot"]


def _same_address(entry: ConfigEntry, host: str, port: int) -> bool:
    return entry.data.get(CONF_HOST) == host and entry.data.get(CONF_PORT) == port


class FlowError(Exception):
    """A check of the flow failed; ``key`` is the translated error."""

    def __init__(self, key: str) -> None:
        """Remember the error key."""
        super().__init__(key)
        self.key = key


async def validate(hass: Any, data: dict[str, Any]) -> dict[str, Any]:
    """Check version and permissions; return ``mac`` (or None) and ``name``."""
    client = client_from_data(hass, data)
    try:
        major, _, _ = await client.version()
        if major < MIN_JSONRPC_MAJOR:
            raise FlowError("unsupported_version")
        permissions = await client.permissions()
        if not all(permissions.get(p) for p in REQUIRED_PERMISSIONS):
            raise FlowError("no_permission")
        mac = await client.mac_address()
        name = await client.friendly_name()
    except KodiAuthError as err:
        raise FlowError("invalid_auth") from err
    except (KodiConnectionError, KodiTimeoutError) as err:
        raise FlowError("cannot_connect") from err
    except KodiError as err:
        raise FlowError("unknown") from err
    return {"mac": mac, "name": name}


def _credentials(default: dict[str, Any]) -> dict[Any, Any]:
    return {
        vol.Optional(CONF_USERNAME, default=default.get(CONF_USERNAME, "")): str,
        vol.Optional(CONF_PASSWORD, default=default.get(CONF_PASSWORD, "")): str,
    }


def _manual_schema(default: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=default.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=default.get(CONF_PORT, DEFAULT_PORT)): vol.Coerce(int),
            vol.Required(CONF_SSL, default=default.get(CONF_SSL, False)): bool,
            **_credentials(default),
            vol.Required(CONF_WS_PORT, default=default.get(CONF_WS_PORT, DEFAULT_WS_PORT)): (
                vol.Coerce(int)
            ),
        }
    )


class KodiRemoteConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up one Kodi box."""

    VERSION = 1

    def __init__(self) -> None:
        """Start without a discovered box."""
        self._discovered: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:  # noqa: ARG004
        """Return the options flow."""
        return KodiRemoteOptionsFlow()

    # --- manual ------------------------------------------------------------------------

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manual setup: address and login."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                return await self._create(user_input)
            except FlowError as err:
                errors["base"] = err.key
        return self.async_show_form(
            step_id="user", data_schema=_manual_schema(user_input or {}), errors=errors
        )

    async def _create(self, data: dict[str, Any], *, uuid: str | None = None) -> ConfigFlowResult:
        data = {CONF_WS_PORT: DEFAULT_WS_PORT, CONF_SSL: False, **data}
        info = await validate(self.hass, data)
        if uuid is None:
            if not info["mac"]:
                raise FlowError("cannot_identify")
            uuid = f"mac-{info['mac']}"
        for entry in self._async_current_entries(include_ignore=False):
            if _same_address(entry, data[CONF_HOST], data[CONF_PORT]):
                return self.async_abort(reason="already_configured")
        await self.async_set_unique_id(uuid)
        self._abort_if_unique_id_configured(
            updates={k: data[k] for k in (CONF_HOST, CONF_PORT) if k in data}
        )
        if info["mac"]:
            data["mac"] = info["mac"]  # lets reconfigure tell the box when the id is a uuid
        title = info["name"] or data[CONF_HOST]
        return self.async_create_entry(title=title, data=data)

    # --- zeroconf ----------------------------------------------------------------------

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """Kodi's web server announced itself."""
        host, port = discovery_info.host, discovery_info.port or DEFAULT_PORT
        uuid = discovery_info.properties.get("uuid")
        if not uuid:
            return self.async_abort(reason="no_uuid")
        for entry in self._async_current_entries(include_ignore=False):
            if _same_address(entry, host, port):
                # A manual entry for the same box: adopt the announced id, add nothing. An entry
                # of the built-in integration (it has a `name`) keeps its ids: its device and
                # entity unique ids hang on them.
                if (
                    "name" not in entry.data
                    and entry.unique_id != uuid
                    and not any(other.unique_id == uuid for other in self._async_current_entries())
                ):
                    self.hass.config_entries.async_update_entry(entry, unique_id=uuid)
                return self.async_abort(reason="already_configured")
        await self.async_set_unique_id(uuid)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PORT: port})
        self._discovered = {CONF_HOST: host, CONF_PORT: port, "uuid": uuid}
        name = discovery_info.name.split(".")[0] or host
        self.context["title_placeholders"] = {"name": name}
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the login of a discovered box."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {
                CONF_HOST: self._discovered[CONF_HOST],
                CONF_PORT: self._discovered[CONF_PORT],
                **user_input,
            }
            try:
                return await self._create(data, uuid=self._discovered["uuid"])
            except FlowError as err:
                errors["base"] = err.key
        schema = vol.Schema(
            {
                **_credentials(user_input or {}),
                vol.Required(CONF_SSL, default=False): bool,
                vol.Required(CONF_WS_PORT, default=DEFAULT_WS_PORT): vol.Coerce(int),
            }
        )
        return self.async_show_form(
            step_id="zeroconf_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={"host": self._discovered[CONF_HOST]},
        )

    # --- reauthentication and reconfiguration ------------------------------------------

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:  # noqa: ARG002
        """Kodi refused the stored login."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new login."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await validate(self.hass, {**entry.data, **user_input})
            except FlowError as err:
                errors["base"] = err.key
            else:
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                _credentials({CONF_USERNAME: (user_input or entry.data).get(CONF_USERNAME, "")})
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change host and port of a box."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                info = await validate(self.hass, {**entry.data, **user_input})
            except FlowError as err:
                errors["base"] = err.key
            else:
                own = entry.unique_id or ""
                expected = (
                    own.removeprefix("mac-") if own.startswith("mac-") else entry.data.get("mac")
                )
                if expected and info["mac"] != expected:
                    errors["base"] = "wrong_box"
                else:
                    return self.async_update_reload_and_abort(entry, data_updates=user_input)
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str,
                vol.Required(CONF_PORT, default=entry.data[CONF_PORT]): vol.Coerce(int),
            }
        )
        return self.async_show_form(step_id="reconfigure", data_schema=schema, errors=errors)


def _is_ipv4(text: str) -> bool:
    try:
        ipaddress.IPv4Address(text)
    except ValueError:
        return False
    return True


class KodiRemoteOptionsFlow(OptionsFlow):
    """Polling, sidebar, admin and turn-off behaviour."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show and store the options."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = dict(user_input)
            mac = (data.get(CONF_WAKE_MAC) or "").strip()
            broadcast = (data.get(CONF_WAKE_BROADCAST) or "").strip()
            if mac and (raw := parse_mac(mac)) is None:
                errors[CONF_WAKE_MAC] = "invalid_mac"
            elif broadcast and not _is_ipv4(broadcast):
                errors[CONF_WAKE_BROADCAST] = "invalid_broadcast"
            if not errors:
                data[CONF_WAKE_MAC] = ":".join(f"{b:02x}" for b in raw) if mac else ""
                data[CONF_WAKE_BROADCAST] = broadcast
                return self.async_create_entry(data=data)
        o = user_input or self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL_ACTIVE,
                    default=o.get(CONF_SCAN_INTERVAL_ACTIVE, DEFAULT_SCAN_INTERVAL_ACTIVE),
                ): vol.All(vol.Coerce(float), vol.Range(min=0.5, max=5)),
                vol.Required(
                    CONF_SCAN_INTERVAL_IDLE,
                    default=o.get(CONF_SCAN_INTERVAL_IDLE, DEFAULT_SCAN_INTERVAL_IDLE),
                ): vol.All(vol.Coerce(float), vol.Range(min=5, max=60)),
                vol.Required(CONF_USE_WEBSOCKET, default=o.get(CONF_USE_WEBSOCKET, True)): bool,
                vol.Required(CONF_SHOW_PANEL, default=o.get(CONF_SHOW_PANEL, True)): bool,
                vol.Required(CONF_OPEN_ADMIN, default=o.get(CONF_OPEN_ADMIN, False)): bool,
                vol.Required(
                    CONF_TURN_OFF_ACTION, default=o.get(CONF_TURN_OFF_ACTION, "none")
                ): vol.In(TURN_OFF_ACTIONS),
                vol.Required(
                    CONF_SUBTITLE_TIMEOUT,
                    default=o.get(CONF_SUBTITLE_TIMEOUT, DEFAULT_SUBTITLE_TIMEOUT),
                ): vol.All(vol.Coerce(int), vol.Range(min=5, max=60)),
                vol.Optional(CONF_WAKE_MAC, default=o.get(CONF_WAKE_MAC, "")): str,
                vol.Optional(CONF_WAKE_BROADCAST, default=o.get(CONF_WAKE_BROADCAST, "")): str,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
