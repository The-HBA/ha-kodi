"""`kodi_remote/backup/list` and `run` against the simulator.

The owner's box has one CoreELEC backup in `/storage/backup/` (recorded as a folder entry
`archive://...20260918002130.tar/`, without size or date) and no Backup add-on (recorded:
`script.xbmcbackup` is unknown to Kodi). Tests that need the add-on install it in the
simulator. Whether CoreELEC's own backup can be started over JSON-RPC is unknown, so only the
Backup add-on is run (contract C1).
"""

from __future__ import annotations

import pytest

from tools.kodi_sim.core import invalid_params

from .helpers import call

LIST, RUN = "kodi_remote/backup/list", "kodi_remote/backup/run"
ADDON = {
    "addonid": "script.xbmcbackup",
    "name": "Backup",
    "type": "xbmc.python.script",
    "version": "1.0.0",
    "enabled": True,
    "summary": "Backup",
    "thumbnail": "",
    "extrainfo": [],
}


@pytest.fixture
async def ws(hass, hass_ws_client, kodi_entry):
    return await hass_ws_client(hass)


async def test_list_the_coreelec_backups(ws, kodi_entry, kodi_sim):
    answer = await call(ws, kodi_entry, LIST)
    assert answer["success"] is True, answer
    assert answer["result"]["backup_addon"] is None
    (backup,) = answer["result"]["backups"]
    assert backup["name"] == "20260918002130.tar"
    assert backup["path"] == "/storage/backup/20260918002130.tar"
    assert backup["date"].startswith("2026-09-18T00:21:30")
    assert backup["size"] is None
    assert kodi_sim.writes == []
    listing = [c for c in kodi_sim.calls if c.method == "Files.GetDirectory"]
    assert listing[-1].params["directory"] == "/storage/backup/"


async def test_backups_are_newest_first_and_odd_entries_are_left_out(ws, kodi_entry, kodi_sim):
    kodi_sim.handlers["Files.GetDirectory"] = lambda _params: {
        "files": [
            {"label": "20260101000000.tar", "file": "x", "filetype": "file", "size": 5},
            {"label": "20260301120000.tar", "file": "x", "filetype": "file", "size": 0},
            {"label": "..", "file": "x", "filetype": "directory"},
            {"label": "a/b.tar", "file": "x", "filetype": "file"},
            {
                "label": "manual.tar",
                "file": "x",
                "filetype": "file",
                "lastmodified": "2026-02-01 08:00:00",
                "size": 1024,
            },
        ],
        "limits": {"start": 0, "end": 5, "total": 5},
    }
    answer = await call(ws, kodi_entry, LIST)
    backups = answer["result"]["backups"]
    assert [b["name"] for b in backups] == [
        "20260301120000.tar",
        "manual.tar",
        "20260101000000.tar",
    ]
    assert [b["size"] for b in backups] == [None, 1024, 5]
    assert backups[1]["date"].startswith("2026-02-01T08:00:00")


async def test_no_backup_folder_is_an_empty_list(ws, kodi_entry, kodi_sim):
    def missing(_params):
        raise invalid_params()

    kodi_sim.handlers["Files.GetDirectory"] = missing
    answer = await call(ws, kodi_entry, LIST)
    assert answer["result"] == {"backups": [], "backup_addon": None}


async def test_list_names_the_backup_addon_when_installed_and_enabled(ws, kodi_entry, kodi_sim):
    kodi_sim.extra_addons.append(ADDON)
    answer = await call(ws, kodi_entry, LIST)
    assert answer["result"]["backup_addon"] == "script.xbmcbackup"
    kodi_sim.addon_enabled["script.xbmcbackup"] = False
    answer = await call(ws, kodi_entry, LIST)
    assert answer["result"]["backup_addon"] is None


async def test_run_starts_the_backup_addon(ws, kodi_entry, kodi_sim):
    kodi_sim.extra_addons.append(ADDON)
    answer = await call(ws, kodi_entry, RUN)
    assert answer["success"] is True, answer
    assert answer["result"] == {}
    assert [(w.method, w.params) for w in kodi_sim.writes] == [
        ("Addons.ExecuteAddon", {"addonid": "script.xbmcbackup", "params": {"mode": "backup"}})
    ]


@pytest.mark.parametrize("enabled", [None, False])
async def test_run_without_a_usable_backup_addon_is_not_supported(
    ws, kodi_entry, kodi_sim, enabled
):
    if enabled is False:
        kodi_sim.extra_addons.append(ADDON)
        kodi_sim.addon_enabled["script.xbmcbackup"] = False
    answer = await call(ws, kodi_entry, RUN)
    assert answer["error"]["code"] == "not_supported"
    assert kodi_sim.writes == []
