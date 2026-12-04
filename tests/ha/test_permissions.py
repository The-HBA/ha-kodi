"""Who may use which command: user, administrator, `open_admin`, and `raw` (contract C1, Access).

Every admin command is tried by a plain user, by an administrator, and by a plain user on a
box with the option `open_admin`; both ways of naming the box (`entry_id`, `device_id`) are
used. A refused command must not reach Kodi at all.
"""

from __future__ import annotations

from homeassistant.helpers import device_registry as dr
import pytest

from custom_components.kodi_remote.const import DOMAIN
from custom_components.kodi_remote.websocket import ADMIN, ALWAYS_ADMIN, COMMANDS, USER

from .conftest import setup_kodi
from .helpers import call

# Every admin command with a payload that works on the simulator.
PAYLOADS = {
    "kodi_remote/settings/get": {"section": "player", "category": "subtitles"},
    "kodi_remote/settings/set": {"setting": "subtitles.languages", "value": ["English"]},
    "kodi_remote/settings/reset": {"setting": "subtitles.languages"},
    "kodi_remote/addons/list": {},
    "kodi_remote/addons/execute": {"addon": "plugin.video.jellyfin"},
    "kodi_remote/addons/enable": {"addon": "service.subtitles.opensubtitles", "enabled": True},
    "kodi_remote/system": {"action": "scan_video"},
    "kodi_remote/backup/list": {},
    "kodi_remote/backup/run": {},
    "kodi_remote/raw": {"method": "Application.Quit"},
}
RAW = "kodi_remote/raw"
OPENABLE = [t for t in PAYLOADS if t != RAW]
#: Kodi calls that only an administrator's command makes (the box's own polling makes none).
ADMIN_CALLS = ("Settings.", "Addons.", "Files.", "System.", "Application.Quit", "VideoLibrary.")


def admin_calls(sim):
    return [c.method for c in sim.calls if c.method.startswith(ADMIN_CALLS)]


def test_the_table_covers_every_admin_command():
    registered = {t for t, c in COMMANDS.items() if c.access in (ADMIN, ALWAYS_ADMIN)}
    assert set(PAYLOADS) == registered
    assert COMMANDS[RAW].access == ALWAYS_ADMIN
    assert {COMMANDS[t].access for t in OPENABLE} == {ADMIN}
    assert COMMANDS["kodi_remote/home/get"].access == USER
    assert COMMANDS["kodi_remote/home/set"].access == USER


@pytest.fixture
async def user(hass, hass_ws_client, hass_read_only_access_token, kodi_entry):
    return await hass_ws_client(hass, hass_read_only_access_token)


@pytest.fixture
async def admin(hass, hass_ws_client, kodi_entry):
    return await hass_ws_client(hass)


@pytest.mark.parametrize("type_", PAYLOADS)
async def test_a_plain_user_is_refused_and_kodi_is_not_called(user, kodi_entry, kodi_sim, type_):
    answer = await call(user, kodi_entry, type_, **PAYLOADS[type_])
    assert answer["success"] is False
    assert answer["error"]["code"] == "unauthorized"
    assert kodi_sim.writes == []
    assert admin_calls(kodi_sim) == []


@pytest.mark.parametrize("type_", PAYLOADS)
async def test_a_plain_user_is_refused_by_device_id_too(hass, user, kodi_entry, kodi_sim, type_):
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=kodi_entry.entry_id, identifiers={(DOMAIN, "box-1")}
    )
    await user.send_json_auto_id({"type": type_, "device_id": device.id, **PAYLOADS[type_]})
    answer = await user.receive_json()
    assert answer["error"]["code"] == "unauthorized"
    assert kodi_sim.writes == []
    assert admin_calls(kodi_sim) == []


@pytest.mark.parametrize("type_", PAYLOADS)
async def test_an_administrator_is_let_in(admin, kodi_entry, kodi_sim, type_):
    answer = await call(admin, kodi_entry, type_, **PAYLOADS[type_])
    # backup/run answers not_supported (no Backup add-on on the box): allowed, then refused
    assert answer.get("error", {}).get("code") != "unauthorized"
    assert admin_calls(kodi_sim) or type_ == "kodi_remote/addons/list" or answer["success"]


@pytest.mark.parametrize("type_", OPENABLE)
async def test_open_admin_lets_a_plain_user_in(
    hass, hass_ws_client, hass_read_only_access_token, kodi_sim, type_
):
    entry = await setup_kodi(hass, kodi_sim, open_admin=True)
    user = await hass_ws_client(hass, hass_read_only_access_token)
    answer = await call(user, entry, type_, **PAYLOADS[type_])
    assert answer.get("error", {}).get("code") != "unauthorized"
    assert admin_calls(kodi_sim)


async def test_raw_stays_admin_only_even_with_open_admin(
    hass, hass_ws_client, hass_read_only_access_token, kodi_sim
):
    entry = await setup_kodi(hass, kodi_sim, open_admin=True)
    user = await hass_ws_client(hass, hass_read_only_access_token)
    versions = len([c for c in kodi_sim.calls if c.method == "JSONRPC.Version"])
    answer = await call(user, entry, RAW, method="JSONRPC.Version")
    assert answer["error"]["code"] == "unauthorized"
    assert admin_calls(kodi_sim) == []
    assert len([c for c in kodi_sim.calls if c.method == "JSONRPC.Version"]) == versions
    admin = await hass_ws_client(hass)
    allowed = await call(admin, entry, RAW, method="JSONRPC.Version")
    assert allowed["success"] is True


async def test_open_admin_off_is_the_default_and_home_stays_open(user, kodi_entry):
    assert kodi_entry.options.get("open_admin", False) is False
    layout = await call(user, kodi_entry, "kodi_remote/home/get")
    assert layout["success"] is True
    assert layout["result"]["revision"] == 0


# --- raw -------------------------------------------------------------------------------


async def test_raw_returns_kodis_result(admin, kodi_entry):
    answer = await call(admin, kodi_entry, RAW, method="JSONRPC.Version")
    assert answer["result"]["result"]["version"]["major"] == 13
    ping = await call(admin, kodi_entry, RAW, method="JSONRPC.Ping")
    assert ping["result"] == {"result": "pong"}


async def test_raw_passes_params_and_a_write_is_recorded(admin, kodi_entry, kodi_sim):
    answer = await call(admin, kodi_entry, RAW, method="Input.SendText", params={"text": "abc"})
    assert answer["success"] is True
    assert kodi_sim.writes_of("Input.SendText") == [{"text": "abc"}]


async def test_a_kodi_error_in_raw_is_kodi_error(admin, kodi_entry):
    answer = await call(admin, kodi_entry, RAW, method="No.Such")
    assert answer["error"]["code"] == "kodi_error"
    bad = await call(admin, kodi_entry, RAW, method="Settings.GetSettingValue", params={"x": 1})
    assert bad["error"]["code"] == "kodi_error"


@pytest.mark.parametrize(
    "fields",
    [
        {"method": "nodot"},
        {"method": "A.b.c"},
        {"method": "A.b; drop"},
        {"method": "../x"},
        {"method": "JSONRPC.Version\n"},
        {"method": ""},
        {"method": "JSONRPC.Version", "params": "x"},
        {"method": "JSONRPC.Version", "params": 5},
        {},
    ],
)
async def test_raw_refuses_a_malformed_call_before_kodi(admin, kodi_entry, kodi_sim, fields):
    versions = len([c for c in kodi_sim.calls if c.method == "JSONRPC.Version"])
    answer = await call(admin, kodi_entry, RAW, **fields)
    assert answer["error"]["code"] == "invalid_format"
    assert len([c for c in kodi_sim.calls if c.method == "JSONRPC.Version"]) == versions
    assert kodi_sim.writes == []
    assert admin_calls(kodi_sim) == []
