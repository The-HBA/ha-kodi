"""`kodi_remote/search`: one batch over the library, signed pictures, input checks."""

from __future__ import annotations

import pytest

from .helpers import call, library_calls

KINDS = {"movie", "tvshow", "episode", "musicvideo", "artist", "album", "song"}


@pytest.fixture
async def ws(hass, hass_ws_client, kodi_entry):
    return await hass_ws_client(hass)


async def test_search_answers_every_kind_with_totals(ws, kodi_entry, kodi_sim):
    answer = await call(ws, kodi_entry, "kodi_remote/search", query="odyssey")
    assert answer["success"] is True
    result = answer["result"]
    assert set(result) == {"query", "results", "totals"}
    assert result["query"] == "odyssey"
    assert set(result["results"]) == set(result["totals"]) == KINDS
    movies = result["results"]["movie"]
    assert {m["title"] for m in movies} == {"2001: A Space Odyssey", "The Odyssey"}
    assert result["totals"]["movie"] == 2
    assert result["results"]["tvshow"] == []
    odyssey = next(m for m in movies if m["id"] == 327)
    assert odyssey["kind"] == "movie"
    assert odyssey["subtitle"] == "2026"
    assert odyssey["file"].startswith("plugin://plugin.video.jellyfin/")
    assert odyssey["playable"] is True
    assert set(odyssey["art"]) == {"poster", "fanart", "thumb", "clearlogo"}
    # one batch of seven Kodi calls, then nothing else
    assert len(library_calls(kodi_sim)) == 7


async def test_search_trims_the_query_and_limits_each_kind(ws, kodi_entry):
    answer = await call(
        ws, kodi_entry, "kodi_remote/search", query="  the  ", kinds=["tvshow"], limit=3
    )
    assert answer["success"] is True
    assert answer["result"]["query"] == "the"
    assert set(answer["result"]["results"]) == {"tvshow"}
    assert len(answer["result"]["results"]["tvshow"]) == 3
    assert answer["result"]["totals"] == {"tvshow": 7}


async def test_search_art_is_signed_and_loads_through_the_proxy(
    hass, hass_client_no_auth, ws, kodi_entry, kodi_sim
):
    answer = await call(ws, kodi_entry, "kodi_remote/search", query="odyssey", kinds=["movie"])
    poster = answer["result"]["results"]["movie"][0]["art"]["poster"]
    assert poster.startswith(f"/api/kodi_remote/image/{kodi_entry.entry_id}?u=")
    assert "authSig=" in poster
    client = await hass_client_no_auth()
    response = await client.get(poster)
    assert response.status == 200
    assert response.content_type == "image/png"
    assert len(kodi_sim.image_requests) == 1
    # Items without a picture have null, never a Kodi address.
    for item in answer["result"]["results"]["movie"]:
        assert all(
            v is None or v.startswith("/api/kodi_remote/image/") for v in item["art"].values()
        )


@pytest.mark.parametrize(
    "fields",
    [
        {"query": ""},
        {"query": "   "},
        {"query": "x" * 101},
        {"query": "a", "limit": 0},
        {"query": "a", "limit": 101},
        {"query": "a", "kinds": ["nonsense"]},
        {"query": 5},
    ],
)
async def test_search_input_is_checked(ws, kodi_entry, kodi_sim, fields):
    answer = await call(ws, kodi_entry, "kodi_remote/search", **fields)
    assert answer["success"] is False
    assert answer["error"]["code"] == "invalid_format"
    assert library_calls(kodi_sim) == []


async def test_search_when_kodi_is_off(ws, kodi_entry, kodi_sim):
    await kodi_sim.stop()
    answer = await call(ws, kodi_entry, "kodi_remote/search", query="a")
    assert answer["success"] is False
    assert answer["error"]["code"] == "kodi_unreachable"


async def test_search_needs_a_known_box(ws, kodi_entry):
    await ws.send_json_auto_id({"type": "kodi_remote/search", "entry_id": "nope", "query": "a"})
    answer = await ws.receive_json()
    assert answer["error"]["code"] == "not_found"
