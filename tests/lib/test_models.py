from __future__ import annotations

import pytest

from custom_components.kodi_remote.lib.models import (
    HomeLayout,
    KodiState,
    MediaItem,
    MediaRef,
    PlayerState,
    SettingInfo,
    Stream,
)


def test_media_ref_forms():
    assert MediaRef(kind="movie", id=327).to_dict() == {"kind": "movie", "id": 327}
    assert MediaRef(file="plugin://x").to_dict() == {"file": "plugin://x"}
    assert MediaRef(path="videodb://movies/").to_dict() == {"path": "videodb://movies/"}
    assert MediaRef.from_dict({"kind": "song", "id": 4}) == MediaRef(kind="song", id=4)


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"kind": "movie"},
        {"kind": "nope", "id": 1},
        {"file": "a", "path": "b"},
        {"kind": "movie", "id": 1, "file": "a"},
    ],
)
def test_media_ref_rejects_bad_forms(kwargs):
    with pytest.raises(ValueError):
        MediaRef(**kwargs)


def test_media_item_shape():
    data = MediaItem(kind="movie", id=327, title="The Odyssey", playable=True).to_dict()
    for key in (
        "kind",
        "id",
        "title",
        "subtitle",
        "year",
        "runtime",
        "rating",
        "art",
        "resume",
        "watched",
        "playable",
        "browsable",
        "path",
        "file",
        "source",
        "show",
        "season",
        "episode",
        "artist",
        "album",
        "plot",
        "tagline",
        "genres",
        "directors",
        "studios",
        "mpaa",
        "trailer",
        "date_added",
        "last_played",
        "cast",
        "streams",
        "episodes",
        "watched_episodes",
    ):
        assert key in data
    assert data["art"] == {"poster": None, "fanart": None, "thumb": None, "clearlogo": None}
    assert data["genres"] == []


def test_media_item_ref():
    assert MediaItem(kind="movie", id=1).ref == MediaRef(kind="movie", id=1)
    assert MediaItem(kind="video", file="plugin://a", playable=True).ref == MediaRef(
        file="plugin://a"
    )
    assert MediaItem(kind="folder", path="x://").ref == MediaRef(path="x://")
    assert MediaItem(kind="action").ref is None


def test_stream_shape():
    assert Stream(index=2, language="ara", codec="dtshd_ma", channels=6).to_dict() == {
        "index": 2,
        "language": "ara",
        "name": None,
        "codec": "dtshd_ma",
        "channels": 6,
        "default": False,
        "forced": False,
        "impaired": False,
        "original": False,
        "external": False,
    }


def test_player_state_nests():
    state = PlayerState(state="playing", item=MediaItem(title="a"), audio_streams=[Stream()])
    data = state.to_dict()
    assert data["item"]["title"] == "a"
    assert data["audio_streams"][0]["index"] == 0
    assert data["tech"] is None
    assert PlayerState().to_dict()["item"] is None


def test_kodi_state_default_is_off():
    data = KodiState().to_dict()
    assert data["available"] is False
    assert data["player"]["state"] == "off"
    assert data["volume"] == {"level": 0, "muted": False}


def test_setting_info_and_from_dict_ignores_unknown():
    s = SettingInfo.from_dict({"id": "a.b", "label": "A", "future": 1})
    assert s.to_dict()["id"] == "a.b"
    assert "future" not in s.to_dict()


def test_default_home_layout():
    data = HomeLayout.default().to_dict()
    assert data["version"] == 1
    assert data["rows"][0]["id"] == "continue"
    assert len(data["rows"]) == 4
    assert [s["id"] for s in data["shortcuts"]] == ["movies", "tvshows", "music", "video-addons"]
    assert data["pinned"] == []
