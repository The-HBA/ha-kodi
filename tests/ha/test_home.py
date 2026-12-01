"""`kodi_remote/home/get` and `set`: the dashboard layout, kept per box with a revision (C1, C2)."""

from __future__ import annotations

import copy

import pytest

from custom_components.kodi_remote.lib.exceptions import KodiError
from custom_components.kodi_remote.lib.home import clean_layout
from custom_components.kodi_remote.lib.models import HomeLayout

from .conftest import setup_kodi
from .helpers import call

GET, SET = "kodi_remote/home/get", "kodi_remote/home/set"
ROW = {
    "id": "r1",
    "title": "Mine",
    "path": "videodb://movies/titles/",
    "style": "poster",
    "limit": 5,
}
SHORTCUT = {"id": "s1", "title": "Films", "path": "videodb://movies/", "icon": "mdi:movie"}
PIN = {"id": "p1", "title": "A film", "ref": {"kind": "movie", "id": 268}}
LAYOUT = {"version": 1, "rows": [ROW], "shortcuts": [SHORTCUT], "pinned": [PIN]}


@pytest.fixture
async def ws(hass, hass_ws_client, kodi_entry):
    return await hass_ws_client(hass)


def storage_key(entry):
    return f"kodi_remote.home.{entry.entry_id}"


def layout(**changes):
    return {**copy.deepcopy(LAYOUT), **changes}


async def test_a_box_without_a_saved_layout_gets_the_default(ws, kodi_entry):
    answer = await call(ws, kodi_entry, GET)
    assert answer["result"] == {"layout": HomeLayout.default().to_dict(), "revision": 0}
    assert [r["id"] for r in answer["result"]["layout"]["rows"]][:2] == [
        "continue",
        "next-episodes",
    ]


async def test_set_stores_the_layout_and_counts_the_revision(ws, kodi_entry, hass_storage):
    first = await call(ws, kodi_entry, SET, layout=LAYOUT, revision=0)
    assert first["result"] == {"layout": LAYOUT, "revision": 1}
    assert (await call(ws, kodi_entry, GET))["result"] == {"layout": LAYOUT, "revision": 1}
    again = await call(ws, kodi_entry, SET, layout=layout(rows=[]), revision=1)
    assert again["result"]["revision"] == 2
    stored = hass_storage[storage_key(kodi_entry)]["data"]
    assert stored == {"revision": 2, "layout": layout(rows=[])}


async def test_an_old_revision_is_a_conflict_and_changes_nothing(ws, kodi_entry):
    await call(ws, kodi_entry, SET, layout=LAYOUT, revision=0)
    stale = await call(ws, kodi_entry, SET, layout=layout(rows=[]), revision=0)
    assert stale["error"]["code"] == "conflict"
    ahead = await call(ws, kodi_entry, SET, layout=layout(rows=[]), revision=5)
    assert ahead["error"]["code"] == "conflict"
    assert (await call(ws, kodi_entry, GET))["result"]["layout"] == LAYOUT


async def test_two_saves_with_the_same_revision_let_one_win(ws, kodi_entry):
    messages = [
        {"type": SET, "entry_id": kodi_entry.entry_id, "layout": layout(rows=[]), "revision": 0},
        {"type": SET, "entry_id": kodi_entry.entry_id, "layout": layout(pinned=[]), "revision": 0},
    ]
    for message in messages:
        await ws.send_json_auto_id(message)
    answers = [await ws.receive_json() for _ in messages]
    assert sorted(a["success"] for a in answers) == [False, True]
    assert [a["error"]["code"] for a in answers if not a["success"]] == ["conflict"]
    assert (await call(ws, kodi_entry, GET))["result"]["revision"] == 1


async def test_a_missing_or_odd_revision_is_invalid_format(ws, kodi_entry):
    for fields in (
        {"layout": LAYOUT},
        {"layout": LAYOUT, "revision": -1},
        {"layout": LAYOUT, "revision": True},
        {"layout": LAYOUT, "revision": "0"},
        {"revision": 0},
    ):
        answer = await call(ws, kodi_entry, SET, **fields)
        assert answer["error"]["code"] == "invalid_format"


async def test_defaults_are_filled_and_the_stored_shape_is_clean(ws, kodi_entry):
    sparse = {"rows": [{"id": "a", "path": "videodb://"}]}
    answer = await call(ws, kodi_entry, SET, layout=sparse, revision=0)
    assert answer["result"]["layout"] == {
        "version": 1,
        "rows": [{"id": "a", "title": None, "path": "videodb://", "style": "poster", "limit": 20}],
        "shortcuts": [],
        "pinned": [],
    }


def too_many(key, template, n):
    return {key: [{**template, "id": f"i{i}"} for i in range(n)]}


@pytest.mark.parametrize(
    "bad",
    [
        {"version": 2},
        {"version": True},
        {"extra": 1},
        {"rows": {}},
        {"rows": [{**ROW, "extra": 1}]},
        {"rows": [{**ROW, "id": "UPPER"}]},
        {"rows": [{**ROW, "id": ""}]},
        {"rows": [{**ROW, "id": "x" * 65}]},
        {"rows": [{**ROW, "id": "a b"}]},
        {"rows": [ROW, ROW]},
        {"rows": [{**ROW, "style": "huge"}]},
        {"rows": [{**ROW, "limit": 0}]},
        {"rows": [{**ROW, "limit": 101}]},
        {"rows": [{**ROW, "limit": True}]},
        {"rows": [{**ROW, "limit": 5.5}]},
        {"rows": [{**ROW, "path": ""}]},
        {"rows": [{**ROW, "path": None}]},
        {"rows": [{**ROW, "path": "x" * 2049}]},
        {"rows": [{**ROW, "title": "x" * 201}]},
        {"rows": [{**ROW, "title": ""}]},
        {"rows": [{**ROW, "title": 4}]},
        {"shortcuts": [{**SHORTCUT, "icon": "movie"}]},
        {"shortcuts": [{**SHORTCUT, "icon": "mdi:Bad Name"}]},
        {"shortcuts": [{**SHORTCUT, "title": None}]},
        {"shortcuts": [SHORTCUT, SHORTCUT]},
        {"pinned": [{**PIN, "ref": {"kind": "movie", "id": 1, "file": "x"}}]},
        {"pinned": [{**PIN, "ref": {"kind": "nope", "id": 1}}]},
        {"pinned": [{**PIN, "ref": {}}]},
        {"pinned": [{**PIN, "ref": "x"}]},
        {"pinned": [{k: v for k, v in PIN.items() if k != "ref"}]},
        {"pinned": [PIN, PIN]},
        {"pinned": [{**PIN, "ref": {"file": 123}}]},
        {"pinned": [{**PIN, "ref": {"file": ["a"]}}]},
        {"pinned": [{**PIN, "ref": {"path": 123}}]},
        {"pinned": [{**PIN, "ref": {"path": ["a"]}}]},
        {"pinned": [{**PIN, "ref": {"file": ""}}]},
        {"pinned": [{**PIN, "ref": {"path": "x" * 2049}}]},
        {"pinned": [{**PIN, "ref": {"kind": "movie", "id": True}}]},
        {"pinned": [{**PIN, "ref": {"kind": "movie", "id": -1}}]},
        {"pinned": [{**PIN, "ref": {"kind": ["movie"], "id": 1}}]},
        {"rows": [{**ROW, "id": "a\n"}]},
        {"shortcuts": [{**SHORTCUT, "icon": "mdi:movie\n"}]},
        too_many("rows", ROW, 31),
        too_many("shortcuts", SHORTCUT, 31),
        too_many("pinned", PIN, 101),
    ],
)
async def test_a_layout_that_breaks_the_rules_is_invalid_format(ws, kodi_entry, bad):
    answer = await call(ws, kodi_entry, SET, layout=layout(**bad), revision=0)
    assert answer["error"]["code"] == "invalid_format"
    assert (await call(ws, kodi_entry, GET))["result"]["revision"] == 0


@pytest.mark.parametrize(
    "limit_case",
    [too_many("rows", ROW, 30), too_many("shortcuts", SHORTCUT, 30), too_many("pinned", PIN, 100)],
)
async def test_the_limits_themselves_are_allowed(ws, kodi_entry, limit_case):
    answer = await call(ws, kodi_entry, SET, layout=layout(**limit_case), revision=0)
    assert answer["success"] is True, answer


# --- file-system paths: only administrators may add them ---------------------------------

SYSTEM_PATHS = [
    "special://home/",
    "/storage/backup/",
    "  /storage",
    "SPECIAL://home",
    "archive://%2fstorage%2f/",
]


@pytest.fixture
async def user(hass, hass_ws_client, hass_read_only_access_token, kodi_entry):
    return await hass_ws_client(hass, hass_read_only_access_token)


@pytest.mark.parametrize("path", SYSTEM_PATHS)
@pytest.mark.parametrize("where", ["row", "shortcut", "pin-file", "pin-path"])
async def test_a_plain_user_cannot_add_a_file_system_path(user, ws, kodi_entry, path, where):
    bad = {
        "row": {"rows": [{**ROW, "path": path}]},
        "shortcut": {"shortcuts": [{**SHORTCUT, "path": path}]},
        "pin-file": {"pinned": [{**PIN, "ref": {"file": path}}]},
        "pin-path": {"pinned": [{**PIN, "ref": {"path": path}}]},
    }[where]
    refused = await call(user, kodi_entry, SET, layout=layout(**bad), revision=0)
    assert refused["error"]["code"] == "unauthorized"
    assert (await call(ws, kodi_entry, GET))["result"]["revision"] == 0
    saved = await call(ws, kodi_entry, SET, layout=layout(**bad), revision=0)
    assert saved["success"] is True


async def test_a_user_may_save_around_a_path_an_administrator_added(user, ws, kodi_entry):
    system = {"rows": [{**ROW, "path": "special://home/"}]}
    await call(ws, kodi_entry, SET, layout=layout(**system), revision=0)
    kept = await call(user, kodi_entry, SET, layout=layout(**system, pinned=[]), revision=1)
    assert kept["success"] is True
    removed = await call(user, kodi_entry, SET, layout=layout(rows=[]), revision=2)
    assert removed["success"] is True
    readded = await call(user, kodi_entry, SET, layout=layout(**system), revision=3)
    assert readded["error"]["code"] == "unauthorized"


async def test_open_admin_lets_a_user_add_a_file_system_path(
    hass, hass_ws_client, hass_read_only_access_token, kodi_sim
):
    entry = await setup_kodi(hass, kodi_sim, open_admin=True)
    user = await hass_ws_client(hass, hass_read_only_access_token)
    answer = await call(
        user, entry, SET, layout=layout(rows=[{**ROW, "path": "/storage/"}]), revision=0
    )
    assert answer["success"] is True


async def test_every_user_sees_the_saved_layout(user, ws, kodi_entry):
    await call(ws, kodi_entry, SET, layout=LAYOUT, revision=0)
    assert (await call(user, kodi_entry, GET))["result"] == {"layout": LAYOUT, "revision": 1}
    saved = await call(user, kodi_entry, SET, layout=layout(rows=[]), revision=1)
    assert saved["success"] is True


async def test_an_unusable_stored_file_falls_back_to_the_default(
    hass, hass_ws_client, hass_storage, kodi_sim
):
    entry = await setup_kodi(hass, kodi_sim)
    hass_storage[storage_key(entry)] = {
        "version": 1,
        "minor_version": 1,
        "key": storage_key(entry),
        "data": {"revision": 4, "layout": {"rows": "not a list"}},
    }
    ws = await hass_ws_client(hass)
    answer = await call(ws, entry, GET)
    assert answer["result"] == {"layout": HomeLayout.default().to_dict(), "revision": 4}
    saved = await call(ws, entry, SET, layout=LAYOUT, revision=4)
    assert saved["result"]["revision"] == 5


async def test_a_stored_layout_that_fails_validation_keeps_its_revision(
    hass, hass_ws_client, hass_storage, kodi_sim
):
    entry = await setup_kodi(hass, kodi_sim)
    hass_storage[storage_key(entry)] = {
        "version": 1,
        "minor_version": 1,
        "key": storage_key(entry),
        "data": {"revision": 4, "layout": {"rows": "not a list"}},
    }
    ws = await hass_ws_client(hass)
    answer = await call(ws, entry, GET)
    assert answer["result"] == {"layout": HomeLayout.default().to_dict(), "revision": 4}
    stale = await call(ws, entry, SET, layout=LAYOUT, revision=0)
    assert stale["error"]["code"] == "conflict"
    saved = await call(ws, entry, SET, layout=LAYOUT, revision=4)
    assert saved["result"]["revision"] == 5


async def test_removing_the_entry_deletes_its_saved_layout(
    hass, hass_ws_client, hass_storage, kodi_sim
):
    entry = await setup_kodi(hass, kodi_sim)
    ws = await hass_ws_client(hass)
    await call(ws, entry, SET, layout=LAYOUT, revision=0)
    assert storage_key(entry) in hass_storage
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert storage_key(entry) not in hass_storage


@pytest.mark.parametrize(
    "ref", [{"file": "x" * 5_000_000}, {"file": 123}, {"path": ["a"]}, {"kind": ["m"], "id": 1}]
)
def test_clean_layout_refuses_a_bad_ref_without_any_other_error(ref):
    with pytest.raises(KodiError) as caught:
        clean_layout(layout(pinned=[{**PIN, "ref": ref}]))
    assert caught.value.code == "invalid_format"
