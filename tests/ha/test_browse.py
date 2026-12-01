"""`kodi_remote/browse`: root, folders, paging, sorting, filtering, access, our own lists."""

from __future__ import annotations

import pytest

from .conftest import setup_kodi
from .helpers import call, library_calls

JELLYFIN = "plugin://plugin.video.jellyfin/"
FAMILY = (
    "plugin://plugin.video.jellyfin/?id=item-0699&mode=browse&type=homevideos"
    "&folder=item-0699&server=None"
)


@pytest.fixture
async def ws(hass, hass_ws_client, kodi_entry):
    return await hass_ws_client(hass)


def asked(sim):
    return [c.params["directory"] for c in sim.calls if c.method == "Files.GetDirectory"]


async def test_the_root_lists_the_fixed_folders(ws, kodi_entry):
    answer = await call(ws, kodi_entry, "kodi_remote/browse")
    assert answer["success"] is True
    result = answer["result"]
    assert result["path"] is None
    assert result["parent"] is None
    assert (result["start"], result["total"]) == (0, 12)
    paths = [i["path"] for i in result["items"]]
    assert paths[0] == "kodi_remote://continue"
    assert "videodb://movies/titles/" in paths
    assert "musicdb://" in paths
    assert "library://video/" in paths
    assert "kodi_remote://sources/music" in paths
    assert all(i["kind"] == "folder" and i["browsable"] for i in result["items"])
    assert set(result["items"][0]) >= {"kind", "id", "title", "art", "path", "file", "source"}


async def test_an_addon_folder_gives_libraries_actions_and_signed_pictures(
    hass, hass_client_no_auth, ws, kodi_entry, kodi_sim
):
    answer = await call(ws, kodi_entry, "kodi_remote/browse", path=JELLYFIN, limit=500)
    result = answer["result"]
    assert (result["title"], result["parent"], result["total"]) == ("Jellyfin", None, 25)
    kinds = [i["kind"] for i in result["items"]]
    assert kinds.count("action") == 6
    assert kinds.count("folder") == 19
    action = next(i for i in result["items"] if i["title"] == "Add server")
    assert (action["browsable"], action["playable"]) == (False, False)
    library = next(i for i in result["items"] if i["title"] == "Library 1")
    poster = library["art"]["thumb"]
    assert poster.startswith(f"/api/kodi_remote/image/{kodi_entry.entry_id}?u=")
    client = await hass_client_no_auth()
    assert (await client.get(poster)).status == 200  # the proxy serves what browse handed out
    nested = await call(ws, kodi_entry, "kodi_remote/browse", path=library["path"])
    assert nested["result"]["parent"] == JELLYFIN


async def test_playable_entries_carry_their_file(ws, kodi_entry):
    answer = await call(ws, kodi_entry, "kodi_remote/browse", path=FAMILY)
    video = next(i for i in answer["result"]["items"] if i["title"] == "Family video 1")
    assert video["playable"] is True
    assert video["id"] is None
    assert video["file"] == "plugin://plugin.video.jellyfin/?id=item-0628&mode=play&server=None"


async def test_paging_sorting_and_filtering_use_one_copy(ws, kodi_entry, kodi_sim):
    path = "videodb://tvshows/titles/"
    page = await call(ws, kodi_entry, "kodi_remote/browse", path=path, start=4, limit=3)
    assert page["success"] is True
    assert (page["result"]["start"], page["result"]["total"], len(page["result"]["items"])) == (
        4,
        12,
        3,
    )
    everything = await call(ws, kodi_entry, "kodi_remote/browse", path=path, limit=500)
    titles = [i["title"] for i in everything["result"]["items"]]
    assert page["result"]["items"][0]["title"] == titles[4]
    desc = await call(
        ws,
        kodi_entry,
        "kodi_remote/browse",
        path=path,
        limit=500,
        sort={"by": "title", "order": "desc"},
    )
    assert [i["title"] for i in desc["result"]["items"]] == sorted(
        titles, key=str.casefold, reverse=True
    )
    default_order = await call(
        ws, kodi_entry, "kodi_remote/browse", path=path, limit=500, sort={"by": "title"}
    )
    assert [i["title"] for i in default_order["result"]["items"]] == sorted(
        titles, key=str.casefold
    )
    found = await call(
        ws, kodi_entry, "kodi_remote/browse", path=path, filter={"text": titles[0][:4].lower()}
    )
    assert titles[0] in [i["title"] for i in found["result"]["items"]]
    unseen = await call(
        ws, kodi_entry, "kodi_remote/browse", path=path, filter={"watched": False}, limit=500
    )
    assert all(i["watched"] is False for i in unseen["result"]["items"])
    assert asked(kodi_sim) == [path]  # five commands, one request to Kodi
    again = await call(ws, kodi_entry, "kodi_remote/browse", path=path, refresh=True)
    assert again["success"]
    assert asked(kodi_sim) == [path, path]


async def test_library_folders_and_our_own_lists(ws, kodi_entry):
    seasons = await call(ws, kodi_entry, "kodi_remote/browse", path="videodb://tvshows/titles/1/")
    assert seasons["result"]["items"][0]["kind"] == "season"
    assert seasons["result"]["items"][0]["path"] == "videodb://tvshows/titles/1/0/"
    assert seasons["result"]["parent"] == "videodb://tvshows/titles/"
    recent = await call(
        ws, kodi_entry, "kodi_remote/browse", path="kodi_remote://recent/movie", limit=3
    )
    assert [i["id"] for i in recent["result"]["items"]] == [317, 318, 319]
    assert recent["result"]["title"] == "Recently added movies"
    cont = await call(ws, kodi_entry, "kodi_remote/browse", path="kodi_remote://continue")
    assert cont["result"]["items"]
    addons = await call(ws, kodi_entry, "kodi_remote/browse", path="kodi_remote://addons/video")
    assert addons["result"]["items"][0]["path"] == JELLYFIN
    assert addons["result"]["items"][0]["kind"] == "addon"
    sources = await call(ws, kodi_entry, "kodi_remote/browse", path="kodi_remote://sources/video")
    assert [i["title"] for i in sources["result"]["items"]] == ["Videos", "TV Shows"]


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("kodi_remote://nothing", "not_found"),
        ("videodb://movies/no-such-folder/", "not_found"),
    ],
)
async def test_unknown_folders_are_not_found(ws, kodi_entry, path, code):
    answer = await call(ws, kodi_entry, "kodi_remote/browse", path=path)
    assert answer["success"] is False
    assert answer["error"]["code"] == code


@pytest.mark.parametrize(
    "fields",
    [
        {"start": -1},
        {"limit": 0},
        {"limit": 501},
        {"sort": {"by": "colour"}},
        {"sort": {"by": "title", "order": "up"}},
        {"filter": {"watched": "yes"}},
        {"filter": {"text": "a", "other": 1}},
        {"refresh": "now"},
        {"path": 5},
    ],
)
async def test_browse_input_is_checked(ws, kodi_entry, kodi_sim, fields):
    answer = await call(ws, kodi_entry, "kodi_remote/browse", **fields)
    assert answer["error"]["code"] == "invalid_format"
    assert library_calls(kodi_sim) == []


@pytest.mark.parametrize(
    "path",
    [
        "special://home/",
        "Special://home/",
        " special://home/",
        "special:/x",
        "/storage/source-2/",
        "/storage/backup/",
        "./a",
        "../x",
        "zip://%2fetc/",
        "rar://%2fstorage%2fa.rar/",
        "multipath://special%3a%2f%2fhome%2f/",
        "stack:///storage/a.mkv , /storage/b.mkv",
        "udf://%2fstorage%2fa.iso/",
        "bluray://%2fstorage%2fa.iso/",
        "image://%2fstorage%2fa.png/",
        "file:///etc/",
    ],
)
async def test_file_system_paths_are_for_administrators(  # noqa: PLR0917
    hass, hass_ws_client, hass_read_only_access_token, kodi_entry, kodi_sim, path
):
    user = await hass_ws_client(hass, hass_read_only_access_token)
    answer = await call(user, kodi_entry, "kodi_remote/browse", path=path)
    assert answer["error"]["code"] == "unauthorized"
    assert asked(kodi_sim) == []
    # Everything else is open to every user.
    assert (await call(user, kodi_entry, "kodi_remote/browse", path=JELLYFIN))["success"]
    admin = await hass_ws_client(hass)
    answer = await call(admin, kodi_entry, "kodi_remote/browse", path=path)
    assert answer["success"] or answer["error"]["code"] == "not_found"  # asked Kodi, not refused
    assert asked(kodi_sim)[-1] == path


async def test_the_open_admin_option_opens_file_system_paths(
    hass, hass_ws_client, hass_read_only_access_token, kodi_sim
):
    entry = await setup_kodi(hass, kodi_sim, open_admin=True)
    user = await hass_ws_client(hass, hass_read_only_access_token)
    answer = await call(user, entry, "kodi_remote/browse", path="/storage/backup/")
    assert answer["success"] is True
    assert answer["result"]["items"][0]["title"] == "20260918002130.tar"
    await hass.config_entries.async_unload(entry.entry_id)
