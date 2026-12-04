from __future__ import annotations

import ipaddress
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import voluptuous as vol

from custom_components.kodi_remote.const import DOMAIN

MAC_ID = "mac-00005e005301"


def login(sim, **extra):
    return {
        "host": sim.host,
        "port": sim.port,
        "ssl": False,
        "username": sim.username,
        "password": sim.password,
        "ws_port": 9090,
        **extra,
    }


async def start(hass, source=config_entries.SOURCE_USER, data=None):
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": source}, data=data)


@pytest.fixture(autouse=True)
def no_setup():
    with patch("custom_components.kodi_remote.async_setup_entry", return_value=True):
        yield


async def test_manual_flow(hass: HomeAssistant, kodi_sim):
    result = await start(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], login(kodi_sim))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Kodi (kodi-box)"
    assert result["data"]["host"] == kodi_sim.host
    assert result["result"].unique_id == MAC_ID


@pytest.mark.parametrize(
    ("change", "error"),
    [({"password": "wrong"}, "invalid_auth"), ({"port": 1}, "cannot_connect")],
)
async def test_manual_errors_then_recovers(hass, kodi_sim, change, error):
    result = await start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], login(kodi_sim, **change)
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], login(kodi_sim))
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_old_version(hass, kodi_sim):
    with patch(
        "custom_components.kodi_remote.lib.client.KodiClient.version",
        return_value=(12, 0, 0),
    ):
        result = await start(hass)
        result = await hass.config_entries.flow.async_configure(result["flow_id"], login(kodi_sim))
    assert result["errors"] == {"base": "unsupported_version"}


async def test_missing_permission(hass, kodi_sim):
    with patch(
        "custom_components.kodi_remote.lib.client.KodiClient.permissions",
        return_value={"ReadData": True, "ControlPlayback": False},
    ):
        result = await start(hass)
        result = await hass.config_entries.flow.async_configure(result["flow_id"], login(kodi_sim))
    assert result["errors"] == {"base": "no_permission"}


async def test_no_mac_cannot_identify(hass, kodi_sim):
    with patch(
        "custom_components.kodi_remote.lib.client.KodiClient.mac_address", return_value=None
    ):
        result = await start(hass)
        result = await hass.config_entries.flow.async_configure(result["flow_id"], login(kodi_sim))
    assert result["errors"] == {"base": "cannot_identify"}


async def test_manual_twice_aborts(hass, kodi_sim):
    MockConfigEntry(domain=DOMAIN, unique_id=MAC_ID, data=login(kodi_sim)).add_to_hass(hass)
    result = await start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], login(kodi_sim))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert (entry.data["host"], entry.data["port"]) == (kodi_sim.host, kodi_sim.port)


def zc(sim, uuid="6fd1c1e0-0000-4000-8000-000000000001"):
    return ZeroconfServiceInfo(
        ip_address=ipaddress.ip_address(sim.host),
        ip_addresses=[ipaddress.ip_address(sim.host)],
        hostname="kodi-box.local.",
        name="Kodi (kodi-box)._xbmc-jsonrpc-h._tcp.local.",
        port=sim.port,
        properties={"uuid": uuid},
        type="_xbmc-jsonrpc-h._tcp.local.",
    )


async def test_zeroconf_flow(hass, kodi_sim):
    result = await start(hass, config_entries.SOURCE_ZEROCONF, zc(kodi_sim))
    assert result["step_id"] == "zeroconf_confirm"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "username": kodi_sim.username,
            "password": kodi_sim.password,
            "ssl": False,
            "ws_port": 9090,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "6fd1c1e0-0000-4000-8000-000000000001"
    assert result["data"]["port"] == kodi_sim.port


async def test_zeroconf_bad_login_then_ok(hass, kodi_sim):
    result = await start(hass, config_entries.SOURCE_ZEROCONF, zc(kodi_sim))
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"username": "x", "password": "y", "ssl": False, "ws_port": 9090}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "username": kodi_sim.username,
            "password": kodi_sim.password,
            "ssl": False,
            "ws_port": 9090,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_zeroconf_matching_manual_entry_is_updated(hass, kodi_sim):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=MAC_ID, data=login(kodi_sim))
    entry.add_to_hass(hass)
    result = await start(hass, config_entries.SOURCE_ZEROCONF, zc(kodi_sim))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.unique_id == "6fd1c1e0-0000-4000-8000-000000000001"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_zeroconf_without_uuid_aborts(hass, kodi_sim):
    info = zc(kodi_sim)
    info.properties.clear()
    result = await start(hass, config_entries.SOURCE_ZEROCONF, info)
    assert result["reason"] == "no_uuid"


async def test_reauth(hass, kodi_sim):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=MAC_ID, data=login(kodi_sim, password="old"))
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"username": kodi_sim.username, "password": "still-wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"username": kodi_sim.username, "password": kodi_sim.password}
    )
    assert result["reason"] == "reauth_successful"
    assert entry.data["password"] == kodi_sim.password


async def test_reconfigure(hass, kodi_sim):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=MAC_ID, data=login(kodi_sim, host="127.0.0.2"))
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": kodi_sim.host, "port": kodi_sim.port}
    )
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["host"] == kodi_sim.host


async def test_reconfigure_other_box_refused(hass, kodi_sim):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="mac-aaaaaaaaaaaa", data=login(kodi_sim))
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": kodi_sim.host, "port": kodi_sim.port}
    )
    assert result["errors"] == {"base": "wrong_box"}


async def test_options_flow(hass, kodi_sim):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=MAC_ID, data=login(kodi_sim))
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    options = {
        "scan_interval_active": 2,
        "scan_interval_idle": 20,
        "use_websocket": False,
        "show_panel": False,
        "open_admin": True,
        "turn_off_action": "quit",
        "subtitle_timeout": 30,
    }
    result = await hass.config_entries.options.async_configure(result["flow_id"], options)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["turn_off_action"] == "quit"
    assert entry.options["show_panel"] is False


async def test_options_rejects_out_of_range(hass, kodi_sim):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=MAC_ID, data=login(kodi_sim))
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(vol.Invalid):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                "scan_interval_active": 9,
                "scan_interval_idle": 20,
                "use_websocket": True,
                "show_panel": True,
                "open_admin": False,
                "turn_off_action": "none",
                "subtitle_timeout": 15,
            },
        )


async def test_reauth_form_does_not_prefill_password(hass, kodi_sim):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=MAC_ID, data=login(kodi_sim))
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)
    defaults = {str(k): k.default() for k in result["data_schema"].schema if hasattr(k, "default")}
    assert defaults["username"] == kodi_sim.username
    assert defaults.get("password", "") == ""
    assert kodi_sim.password not in str(defaults)


async def test_zeroconf_then_manual_same_address_aborts(hass, kodi_sim):
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="6fd1c1e0-0000-4000-8000-000000000001", data=login(kodi_sim)
    )
    entry.add_to_hass(hass)
    result = await start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], login(kodi_sim))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_zeroconf_leaves_ignored_entry_alone(hass, kodi_sim):
    ignored = MockConfigEntry(
        domain=DOMAIN, unique_id="old-id", source=config_entries.SOURCE_IGNORE, data=login(kodi_sim)
    )
    ignored.add_to_hass(hass)
    result = await start(hass, config_entries.SOURCE_ZEROCONF, zc(kodi_sim))
    assert ignored.unique_id == "old-id"
    assert result["step_id"] == "zeroconf_confirm"


async def test_zeroconf_does_not_steal_a_held_uuid(hass, kodi_sim):
    uuid = "6fd1c1e0-0000-4000-8000-000000000001"
    MockConfigEntry(
        domain=DOMAIN, unique_id=uuid, data=login(kodi_sim, host="127.0.0.9")
    ).add_to_hass(hass)
    manual = MockConfigEntry(domain=DOMAIN, unique_id=MAC_ID, data=login(kodi_sim))
    manual.add_to_hass(hass)
    result = await start(hass, config_entries.SOURCE_ZEROCONF, zc(kodi_sim))
    assert result["type"] is FlowResultType.ABORT
    assert manual.unique_id == MAC_ID


async def test_zeroconf_rediscovery_on_new_address_updates_entry(hass, kodi_sim):
    uuid = "6fd1c1e0-0000-4000-8000-000000000001"
    entry = MockConfigEntry(domain=DOMAIN, unique_id=uuid, data=login(kodi_sim, host="127.0.0.9"))
    entry.add_to_hass(hass)
    result = await start(hass, config_entries.SOURCE_ZEROCONF, zc(kodi_sim))
    assert result["reason"] == "already_configured"
    assert entry.data["host"] == kodi_sim.host
    assert entry.data["port"] == kodi_sim.port


async def test_reconfigure_checks_stored_mac_for_uuid_entries(hass, kodi_sim):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="6fd1c1e0-0000-4000-8000-000000000001",
        data=login(kodi_sim, mac="aaaaaaaaaaaa"),
    )
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": kodi_sim.host, "port": kodi_sim.port}
    )
    assert result["errors"] == {"base": "wrong_box"}


async def _options_flow(hass, kodi_sim, **extra):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=MAC_ID, data=login(kodi_sim))
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    base = {
        "scan_interval_active": 2,
        "scan_interval_idle": 20,
        "use_websocket": True,
        "show_panel": True,
        "open_admin": False,
        "turn_off_action": "none",
        "subtitle_timeout": 15,
    }
    result = await hass.config_entries.options.async_configure(result["flow_id"], {**base, **extra})
    return entry, result


async def test_options_store_the_wake_address_normalised(hass, kodi_sim):
    entry, result = await _options_flow(
        hass, kodi_sim, wake_mac="02-00-00-00-00-01", wake_broadcast="192.0.2.255"
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["wake_mac"] == "02:00:00:00:00:01"
    assert entry.options["wake_broadcast"] == "192.0.2.255"


async def test_the_wake_address_is_optional(hass, kodi_sim):
    entry, result = await _options_flow(hass, kodi_sim)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert not entry.options.get("wake_mac")


async def test_a_bad_wake_address_is_refused(hass, kodi_sim):
    _entry, result = await _options_flow(hass, kodi_sim, wake_mac="not a mac")
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"wake_mac": "invalid_mac"}
    _entry, result = await _options_flow(
        hass, kodi_sim, wake_mac="020000000001", wake_broadcast="nope"
    )
    assert result["errors"] == {"wake_broadcast": "invalid_broadcast"}
