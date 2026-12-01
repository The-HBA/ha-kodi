# ruff: noqa: ASYNC109
"""Search, browse, details, play, queue, watched and subtitles against the simulator.

The simulator answers library lists from the recording (titles are sanitised: "Song 12",
"Album 30") and keeps what play, queue and subtitle calls change. How real Kodi reacts to
`VideoLibrary.Set*Details` (counts, last played) and to a resume option is partly guessed,
so those tests check the calls and the simulator's simple effects.
"""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.kodi_remote.lib.exceptions import KodiRpcError
from custom_components.kodi_remote.lib.library import (
    Library,
    LibraryError,
    clean,
    file_item,
    is_system_path,
    library_item,
    looks_like_action,
    parent_of,
    ref_is_system,
)
from custom_components.kodi_remote.lib.models import MediaRef

FILM = MediaRef(kind="movie", id=268)
JELLYFIN = "plugin://plugin.video.jellyfin/"
FAMILY = "plugin://plugin.video.jellyfin/?id=item-0699&mode=browse&type=homevideos&folder=item-0699&server=None"
ENGLISH_ARABIC = ["English", "Arabic"]


@pytest.fixture
def library(client):
    return Library(client)


async def fail(coro) -> LibraryError:
    with pytest.raises(LibraryError) as caught:
        await coro
    return caught.value


# --- pure helpers ----------------------------------------------------------------------


def test_clean_removes_kodi_formatting_tags():
    assert clean("[B]Movies[/B] [COLOR red]now[/COLOR][CR]x") == "Movies now x"
    assert clean(None) == ""


@pytest.mark.parametrize(
    ("path", "system"),
    [
        ("special://home/", True),
        ("/storage/backup/", True),
        ("archive://%2fstorage%2f/", True),
        ("C:\\Videos", True),
        ("plugin://plugin.video.jellyfin/", False),
        ("videodb://movies/titles/", False),
        ("smb://nas/films/", False),
        ("kodi_remote://continue", False),
    ],
)
def test_system_paths(path, system):
    assert is_system_path(path) is system


@pytest.mark.parametrize(
    ("path", "parent"),
    [
        ("plugin://plugin.video.jellyfin/", None),
        (FAMILY, JELLYFIN),
        ("plugin://a.b/x/y/", "plugin://a.b/x/"),
        ("videodb://tvshows/titles/1/1/", "videodb://tvshows/titles/1/"),
        ("videodb://movies/sets/1/?setid=1", "videodb://movies/sets/"),
        ("videodb://", None),
        ("kodi_remote://recent/movie", None),
        ("/storage/backup/", "/storage/"),
    ],
)
def test_parent_of(path, parent):
    assert parent_of(path) == parent


def test_an_http_library_file_is_hidden_but_an_addon_file_is_kept():
    raw = {
        "songid": 5,
        "title": "A",
        "file": "http://192.0.2.10:8000/x?api_key=SECRET",
        "duration": 90,
    }
    song = library_item("song", raw)
    assert song.file is None
    assert song.id == 5
    assert song.runtime == 90
    movie = library_item("movie", {"movieid": 1, "title": "M", "file": "plugin://x/?id=1"})
    assert movie.file == "plugin://x/?id=1"
    assert file_item({**raw, "type": "song", "id": 5, "filetype": "file"}).file is None


def test_action_entries_are_told_from_playable_ones():
    action = {"file": "plugin://a/?mode=addserver", "filetype": "file", "label": "Add server"}
    playable = {**action, "file": "plugin://a/?mode=play&id=1", "label": "Film"}
    detailed = {**action, "runtime": 60, "year": 2020}
    assert looks_like_action(action)
    assert not looks_like_action(playable)
    assert not looks_like_action(detailed)
    assert file_item(action).kind == "action"
    assert file_item(action).playable is False
    assert file_item(playable).playable is True


# --- search ----------------------------------------------------------------------------


async def test_search_sends_every_kind_in_one_batch(library, kodi_sim):
    answer = await library.search("odyssey", None, 20)
    calls = kodi_sim.calls
    assert [c.method for c in calls] == [
        "VideoLibrary.GetMovies",
        "VideoLibrary.GetTVShows",
        "VideoLibrary.GetEpisodes",
        "VideoLibrary.GetMusicVideos",
        "AudioLibrary.GetArtists",
        "AudioLibrary.GetAlbums",
        "AudioLibrary.GetSongs",
    ]
    by_method = {c.method: c.params["filter"] for c in calls}
    assert by_method["AudioLibrary.GetAlbums"]["field"] == "album"  # #18: `title` is refused
    assert by_method["AudioLibrary.GetArtists"]["field"] == "artist"
    assert by_method["VideoLibrary.GetEpisodes"] == {
        "or": [
            {"field": "title", "operator": "contains", "value": "odyssey"},
            {"field": "tvshow", "operator": "contains", "value": "odyssey"},
        ]
    }
    assert {t.title for t in answer["results"]["movie"]} == {"2001: A Space Odyssey", "The Odyssey"}
    assert answer["totals"]["movie"] == 2
    assert set(answer["results"]) == set(answer["totals"]) == {
        "movie", "tvshow", "episode", "musicvideo", "artist", "album", "song"
    }  # fmt: skip
    assert answer["results"]["tvshow"] == []


async def test_search_normalises_every_kind(library):
    shows = (await library.search("the", ["tvshow", "episode"], 5))["results"]
    show = shows["tvshow"][0]
    assert show.kind == "tvshow"
    assert show.path == f"videodb://tvshows/titles/{show.id}/"
    assert show.browsable
    assert show.playable
    assert show.file is None
    episode = shows["episode"][0]
    assert episode.kind == "episode"
    assert episode.subtitle.startswith("S")
    assert episode.show
    assert episode.file.startswith("plugin://")
    music = (await library.search("album", ["album"], 3))["results"]["album"]
    assert music[0].kind == "album"
    assert music[0].path == f"musicdb://albums/{music[0].id}/"
    assert music[0].album == music[0].title
    songs = (await library.search("song", ["song"], 3))["results"]["song"]
    assert songs[0].kind == "song"
    assert songs[1].subtitle == f"{songs[1].artist} · {songs[1].album}"
    assert songs[1].runtime


async def test_search_puts_titles_that_start_with_the_query_first_and_honours_limit(library):
    shows = (await library.search("the", ["tvshow"], 4))["results"]["tvshow"]
    assert len(shows) == 4
    starts = [s.title.lower().startswith("the") for s in shows]
    assert starts == sorted(starts, reverse=True)
    answer = await library.search("the", ["tvshow"], 4)
    assert answer["totals"]["tvshow"] == 7


async def test_search_reports_empty_kinds(library):
    answer = await library.search("zzqxj-no-match", ["movie", "album"], 5)
    assert answer["results"] == {"movie": [], "album": []}
    assert answer["totals"] == {"movie": 0, "album": 0}


# --- browse ----------------------------------------------------------------------------


async def test_root_lists_the_fixed_folders(library):
    root = await library.browse(None)
    paths = [i.path for i in root["items"]]
    assert paths == [
        "kodi_remote://continue",
        "kodi_remote://next_episodes",
        "kodi_remote://recent/movie",
        "kodi_remote://recent/episode",
        "videodb://movies/titles/",
        "videodb://tvshows/titles/",
        "musicdb://",
        "library://video/",
        "kodi_remote://addons/video",
        "kodi_remote://addons/audio",
        "kodi_remote://sources/video",
        "kodi_remote://sources/music",
    ]  # no music videos in the recording: that folder is left out
    assert all(i.kind == "folder" and i.browsable for i in root["items"])
    assert root["total"] == 12
    assert root["parent"] is None


async def test_an_addon_root_lists_libraries_actions_and_titles_itself(library):
    answer = await library.browse(JELLYFIN, limit=500)
    assert answer["title"] == "Jellyfin"
    assert answer["parent"] is None
    assert answer["total"] == 25
    by_label = {i.title: i for i in answer["items"]}
    assert by_label["Library 1"].kind == "folder"
    assert by_label["Library 1"].path.startswith("plugin://plugin.video.jellyfin/?mode=browse")
    assert by_label["Movies"].path == "library://video/jellyfinmoviesitem-0230/"
    assert by_label["Add server"].kind == "action"
    assert not by_label["Add server"].browsable
    assert not by_label["Add server"].playable
    assert by_label["Perform local database reset"].kind == "action"
    actions = [i for i in answer["items"] if i.kind == "action"]
    assert len(actions) == 6


async def test_an_addon_folder_gives_playable_entries(library):
    answer = await library.browse(FAMILY)
    assert answer["parent"] == JELLYFIN
    video = next(i for i in answer["items"] if i.title == "Family video 1")
    assert video.kind == "video"
    assert video.playable
    assert video.id is None
    assert video.file == "plugin://plugin.video.jellyfin/?id=item-0628&mode=play&server=None"
    assert video.source == "plugin.video.jellyfin"
    assert video.watched is True
    assert video.runtime == 47


async def test_library_folders_give_library_items(library):
    seasons = await library.browse("videodb://tvshows/titles/1/")
    first = seasons["items"][0]
    assert (first.kind, first.id, first.season) == ("season", 1, 0)
    assert first.path == "videodb://tvshows/titles/1/0/"
    episodes = await library.browse("videodb://tvshows/titles/1/1/")
    assert {i.kind for i in episodes["items"]} == {"episode"}
    assert episodes["parent"] == "videodb://tvshows/titles/1/"
    sets = await library.browse("videodb://movies/sets/")
    assert sets["items"][0].kind == "set"
    assert sets["items"][0].path == "videodb://movies/sets/1/"
    albums = await library.browse("musicdb://artists/7/")
    assert albums["items"][0].kind == "album"
    assert albums["items"][0].path == "musicdb://albums/716/"


async def test_paging_sorting_and_filtering_come_from_one_copy(library, kodi_sim):
    page = await library.browse("videodb://tvshows/titles/", start=0, limit=5)
    assert (page["start"], page["total"], len(page["items"])) == (0, 12, 5)
    tail = await library.browse("videodb://tvshows/titles/", start=10, limit=5)
    assert len(tail["items"]) == 2
    titles = [i.title for i in page["items"]]
    desc = await library.browse(
        "videodb://tvshows/titles/", limit=500, sort={"by": "title", "order": "desc"}
    )
    assert [i.title for i in desc["items"]] == sorted(
        (i.title for i in desc["items"]), key=str.casefold, reverse=True
    )
    year = await library.browse(
        "videodb://tvshows/titles/", limit=500, sort={"by": "year", "order": "asc"}
    )
    years = [i.year or 0 for i in year["items"]]
    assert years == sorted(years)
    found = await library.browse("videodb://tvshows/titles/", filter_={"text": titles[0].upper()})
    assert titles[0] in [i.title for i in found["items"]]
    assert found["total"] < 12
    watched = await library.browse(
        "videodb://tvshows/titles/", limit=500, filter_={"watched": True}
    )
    unseen = await library.browse(
        "videodb://tvshows/titles/", limit=500, filter_={"watched": False}
    )
    assert watched["total"] + unseen["total"] == 12
    assert all(i.watched for i in watched["items"])
    shuffled = await library.browse(
        "videodb://tvshows/titles/", limit=500, sort={"by": "random", "order": "asc"}
    )
    assert sorted(i.id for i in shuffled["items"]) == sorted(i.id for i in desc["items"])
    # Seven browses of one folder, one request to Kodi.
    assert [c.params["directory"] for c in kodi_sim.calls if c.method == "Files.GetDirectory"] == [
        "videodb://tvshows/titles/"
    ]


async def test_the_copy_lasts_sixty_seconds_and_refresh_skips_it(client, kodi_sim):
    now = [1000.0]
    library = Library(client, clock=lambda: now[0])

    def asked() -> int:
        return sum(1 for c in kodi_sim.calls if c.method == "Files.GetDirectory")

    await library.browse(FAMILY)
    now[0] += 59
    await library.browse(FAMILY, start=1)
    assert asked() == 1
    now[0] += 2
    await library.browse(FAMILY)
    assert asked() == 2
    await library.browse(FAMILY, refresh=True)
    assert asked() == 3
    await library.browse("videodb://movies/titles/")
    assert asked() == 4


async def test_a_plugin_folder_gets_thirty_seconds_and_others_the_default(client, monkeypatch):
    seen: list[tuple[str, Any]] = []
    real = client.call

    async def spy(method, params=None, *, timeout=None):
        if method == "Files.GetDirectory":
            seen.append((params["directory"], timeout))
        return await real(method, params, timeout=timeout)

    monkeypatch.setattr(client, "call", spy)
    library = Library(client)
    await library.browse(FAMILY)
    await library.browse("videodb://movies/titles/")
    assert seen == [(FAMILY, 30.0), ("videodb://movies/titles/", None)]


async def test_unknown_folders_are_not_found(library):
    assert (await fail(library.browse("videodb://movies/no-such-folder/"))).code == "not_found"
    assert (await fail(library.browse("kodi_remote://nothing"))).code == "not_found"
    assert (await fail(library.browse("kodi_remote://recent/song"))).code == "not_found"


async def test_our_own_lists(library):
    cont = await library.browse("kodi_remote://continue", limit=500)
    assert cont["title"] == "Continue watching"
    assert cont["items"]
    assert {i.kind for i in cont["items"]} <= {"movie", "episode"}
    assert all(i.resume for i in cont["items"] if i.kind == "movie")
    recent = await library.browse("kodi_remote://recent/movie")
    assert {i.kind for i in recent["items"]} == {"movie"}
    assert recent["items"][0].id == 317
    albums = await library.browse("kodi_remote://recent/album")
    assert albums["items"][0].kind == "album"
    addons = await library.browse("kodi_remote://addons/video")
    first = addons["items"][0]
    assert (first.kind, first.title, first.path) == ("addon", "Jellyfin", JELLYFIN)
    assert addons["items"][0].source == "plugin.video.jellyfin"
    assert addons["items"][0].browsable
    assert [i.source for i in addons["items"]] == [
        "plugin.video.jellyfin",
        "plugin.video.themoviedb.helper",
        "script.embuary.info",
    ]
    sources = await library.browse("kodi_remote://sources/video")
    assert [(i.title, i.path) for i in sources["items"]] == [
        ("Videos", "/storage/source-2/"),
        ("TV Shows", "/storage/source-3/"),
    ]  # "Video add-ons" (addons://) is our own list


class Stub:
    """Answers what a test sets; for cases the recording cannot show."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, Any]] = []

    async def call(self, method, params=None, *, timeout=None):
        self.calls.append((method, params))
        answer = self.answers[method]
        if isinstance(answer, Exception):
            raise answer
        return answer(params) if callable(answer) else answer

    async def batch(self, calls, *, return_exceptions=False, timeout=None):
        return [await self.call(m, p) for m, p in calls]


async def test_next_episodes_are_the_first_unwatched_of_each_show_in_progress():
    shows = {"tvshows": [{"tvshowid": 7}, {"tvshowid": 3}]}

    def episodes(params):
        number = params["tvshowid"] * 10
        episode = {"episodeid": number, "title": f"E{number}", "season": 1, "episode": 2}
        episode |= {"showtitle": f"Show {params['tvshowid']}", "playcount": 0}
        return {"episodes": [episode]}

    stub = Stub({"VideoLibrary.GetTVShows": shows, "VideoLibrary.GetEpisodes": episodes})
    answer = await Library(stub).browse("kodi_remote://next_episodes")
    assert [i.id for i in answer["items"]] == [70, 30]  # the show played last first
    assert answer["items"][0].subtitle == "S01E02 · Show 7"
    sent = [p for m, p in stub.calls if m == "VideoLibrary.GetEpisodes"]
    assert sent[0]["filter"] == {"field": "playcount", "operator": "is", "value": "0"}
    assert sent[0]["limits"] == {"start": 0, "end": 1}
    assert sent[0]["sort"] == {"method": "episode", "order": "ascending"}
    first_call = stub.calls[0]
    assert first_call[1]["sort"] == {"method": "lastplayed", "order": "descending"}


# --- details ---------------------------------------------------------------------------


async def test_details_fill_the_detail_fields(library):
    episode = await library.item(MediaRef(kind="episode", id=1303))
    assert episode.title == "Pretend Like It's the First Time"
    assert episode.plot.startswith("A moment of darkness")
    assert episode.cast[0]["name"] == "Hailee Steinfeld"
    assert episode.cast[0]["role"] == "Vi (voice)"
    assert episode.cast[0]["thumb"].startswith("image://")
    assert {k: len(v) for k, v in episode.streams.items()} == {
        "video": 1, "audio": 10, "subtitle": 36
    }  # fmt: skip
    assert episode.streams["audio"][0].codec
    assert episode.streams["video"][0]["width"]
    show = await library.item(MediaRef(kind="tvshow", id=12))
    assert (show.episodes, show.watched_episodes) == (18, 11)
    season = await library.item(MediaRef(kind="season", id=97))
    assert season.title == "Season 1"
    assert season.path.endswith("/1/")
    artist = await library.item(MediaRef(kind="artist", id=7))
    assert artist.genres == ["bored"]
    assert (await library.item(MediaRef(kind="set", id=61))).kind == "set"


async def test_an_addon_item_answers_what_files_gives(library):
    file = "plugin://plugin.video.jellyfin/?id=item-0628&mode=play&server=None"
    item = await library.item(MediaRef(file=file))
    assert (item.kind, item.title, item.file) == ("video", "Family video 1", file)
    folder = await library.item(MediaRef(path=JELLYFIN))
    assert (folder.kind, folder.browsable) == ("folder", True)


async def test_unknown_details_are_not_found(library):
    assert (await fail(library.item(MediaRef(kind="movie", id=999999)))).code == "not_found"
    assert (await fail(library.item(MediaRef(file="plugin://x/?nothing")))).code == "not_found"


# --- play, queue, watched --------------------------------------------------------------


def opens(sim):
    return sim.writes_of("Player.Open")


async def test_play_now_replaces_what_plays(library, kodi_sim):
    assert await library.play(FILM, "now", None) == {"playlist": 1, "position": 0}
    assert opens(kodi_sim) == [{"item": {"movieid": 268}}]
    assert kodi_sim.player.item["label"] == "Five Nights at Freddy's"
    assert await library.play(MediaRef(kind="movie", id=327), "now", None) == {
        "playlist": 1,
        "position": 0,
    }
    assert kodi_sim.player.item["id"] == 327
    assert [i["id"] for i in kodi_sim.playlists[1]] == [327]


async def test_play_resume_true_false_and_undecided(library, kodi_sim):
    movie = MediaRef(kind="movie", id=173)  # Peter Pan has a resume point in the recording
    resume = (await library.item(movie)).resume
    assert resume is not None
    assert resume["position"] > 0
    await library.play(movie, "now", resume=True)
    assert opens(kodi_sim)[-1]["options"] == {"resume": True}
    assert kodi_sim.player.position == resume["position"]
    await library.play(movie, "now", resume=False)
    assert opens(kodi_sim)[-1]["options"] == {"resume": False}
    assert kodi_sim.player.position == 0
    await library.play(movie, "now", None)
    assert "options" not in opens(kodi_sim)[-1]  # Kodi decides (the simulator starts over)


async def test_play_by_file_folder_and_set(library, kodi_sim):
    file = "plugin://plugin.video.jellyfin/?id=item-0628&mode=play&server=None"
    await library.play(MediaRef(file=file), "now", None)
    assert opens(kodi_sim)[-1] == {"item": {"file": file}}
    assert kodi_sim.player.item["label"] == "Family video 1"
    result = await library.play(MediaRef(path="videodb://tvshows/titles/1/1/"), "now", None)
    assert opens(kodi_sim)[-1] == {"item": {"directory": "videodb://tvshows/titles/1/1/"}}
    assert result == {"playlist": 1, "position": 0}
    assert len(kodi_sim.playlists[1]) == 12


def pool_of(sim, show, season=None):
    """The episodes of one show that the recording holds, in Kodi's episode order."""
    found = [
        i
        for i in sim.library_items("episode")
        if i.get("tvshowid") == show and (season is None or i.get("season") == season)
    ]
    return sorted(found, key=lambda i: (i["season"], i["episode"]))


async def test_a_show_plays_its_first_unwatched_episode(library, kodi_sim):
    pool = pool_of(kodi_sim, 12)
    expected = next(e["id"] for e in pool if e["playcount"] == 0)
    assert expected == 1317  # seasons 1 and 2: episodes up to S02E02 were played
    await library.play(MediaRef(kind="tvshow", id=12), "now", None)
    assert opens(kodi_sim)[-1] == {"item": {"episodeid": expected}}
    assert [i["id"] for i in kodi_sim.playlists[1]] == [expected]


async def test_a_watched_show_starts_at_its_first_episode(library, kodi_sim):
    await library.set_watched(MediaRef(kind="tvshow", id=12), watched=True)
    await library.play(MediaRef(kind="tvshow", id=12), "now", None)
    assert opens(kodi_sim)[-1]["item"]["episodeid"] == pool_of(kodi_sim, 12)[0]["id"]


async def test_a_show_queues_all_its_episodes_in_order(library, kodi_sim):
    await library.play(FILM, "now", None)
    result = await library.play(MediaRef(kind="tvshow", id=12), "queue", None)
    pool = pool_of(kodi_sim, 12)
    assert len(pool) == 10
    assert result == {"playlist": 1, "position": 1}
    assert [i["id"] for i in kodi_sim.playlists[1]] == [268, *(e["id"] for e in pool)]


async def test_a_season_queues_its_own_episodes_after_the_current_one(library, kodi_sim):
    await library.play(FILM, "now", None)
    await library.play(MediaRef(kind="movie", id=327), "queue", None)
    result = await library.play(MediaRef(kind="season", id=97), "next", None)
    expected = [e["id"] for e in pool_of(kodi_sim, 12, 1)]
    assert expected  # season 97 is season 1 of show 12
    assert result == {"playlist": 1, "position": 1}
    assert [i["id"] for i in kodi_sim.playlists[1]] == [268, *expected, 327]


async def test_next_goes_after_the_current_item_and_queue_to_the_end(library, kodi_sim):
    await library.play(FILM, "now", None)
    assert await library.play(MediaRef(kind="movie", id=327), "queue", None) == {
        "playlist": 1,
        "position": 1,
    }
    assert await library.play(MediaRef(kind="movie", id=173), "next", None) == {
        "playlist": 1,
        "position": 1,
    }
    assert [i["id"] for i in kodi_sim.playlists[1]] == [268, 173, 327]
    assert kodi_sim.writes_of("Playlist.Insert")[-1]["position"] == 1
    assert kodi_sim.player.item["id"] == 268  # still playing the first
    queue = await library.queue()
    assert queue["playlist"] == 1
    assert queue["position"] == 0
    assert [i.id for i in queue["items"]] == [268, 173, 327]
    assert queue["items"][0].title == "Five Nights at Freddy's"


async def test_next_and_queue_start_playback_when_nothing_plays(library, kodi_sim):
    assert await library.play(FILM, "next", None) == {"playlist": 1, "position": 0}
    assert kodi_sim.player.item["id"] == 268
    await library.queue()  # reads fine
    kodi_sim.player = None
    assert await library.play(MediaRef(kind="movie", id=327), "queue", None) == {
        "playlist": 1,
        "position": 0,
    }
    assert kodi_sim.player.item["id"] == 327


async def test_an_empty_queue_answers_no_items_and_no_position(library, kodi_sim):
    assert await library.queue() == {"playlist": 1, "position": None, "items": []}


async def test_a_song_queues_into_the_music_playlist(library, kodi_sim):
    await library.play(FILM, "now", None)
    result = await library.play(MediaRef(kind="song", id=2832), "queue", None)
    assert result == {"playlist": 0, "position": 0}
    assert [i["id"] for i in kodi_sim.playlists[0]] == [2832]
    assert [i["id"] for i in kodi_sim.playlists[1]] == [268]


async def test_play_errors(library, kodi_sim):
    unknown = MediaRef(kind="movie", id=999999)
    assert (await fail(library.play(unknown, "now", None))).code == "not_found"
    assert (await fail(library.play(unknown, "queue", None))).code == "not_found"
    show = MediaRef(kind="tvshow", id=999999)
    assert (await fail(library.play(show, "now", None))).code == "not_found"
    assert kodi_sim.player is None


async def test_a_file_that_kodi_refuses_is_not_playable(library, client, monkeypatch):
    real = client.call
    refuse = [-32602]

    async def call(method, params=None, *, timeout=None):
        if method == "Player.Open":
            raise KodiRpcError("refused", rpc_code=refuse[0])
        return await real(method, params, timeout=timeout)

    monkeypatch.setattr(client, "call", call)
    file = MediaRef(file="plugin://plugin.video.jellyfin/?nothing")
    assert (await fail(library.play(file, "now", None))).code == "not_playable"
    path = MediaRef(path="plugin://x/")
    assert (await fail(library.play(path, "now", None))).code == "not_playable"
    refuse[0] = -32100  # any other refusal stays Kodi's own error
    with pytest.raises(KodiRpcError) as caught:
        await library.play(file, "now", None)
    assert caught.value.code == "kodi_error"


async def test_marking_a_movie_watched_sets_the_count_and_clears_the_resume_point(
    library, kodi_sim
):
    movie = MediaRef(kind="movie", id=173)
    assert (await library.item(movie)).resume is not None
    item = await library.set_watched(movie, watched=True)
    assert kodi_sim.writes_of("VideoLibrary.SetMovieDetails") == [
        {"movieid": 173, "playcount": 1, "resume": {"position": 0, "total": 0}}
    ]
    assert item.watched is True
    assert item.resume is None
    item = await library.set_watched(movie, watched=False)
    assert item.watched is False
    assert kodi_sim.writes_of("VideoLibrary.SetMovieDetails")[-1]["playcount"] == 0


async def test_marking_an_episode_and_a_show(library, kodi_sim):
    episode = await library.set_watched(MediaRef(kind="episode", id=1303), watched=True)
    assert episode.watched is True
    assert kodi_sim.writes_of("VideoLibrary.SetEpisodeDetails")[0]["episodeid"] == 1303
    kodi_sim.writes.clear()
    await library.set_watched(MediaRef(kind="season", id=97), watched=False)
    written = kodi_sim.writes_of("VideoLibrary.SetEpisodeDetails")
    assert [w["episodeid"] for w in written] == [e["id"] for e in pool_of(kodi_sim, 12, 1)]
    assert {w["playcount"] for w in written} == {0}
    kodi_sim.writes.clear()
    show = await library.set_watched(MediaRef(kind="tvshow", id=12), watched=True)
    assert len(kodi_sim.writes_of("VideoLibrary.SetEpisodeDetails")) == 10
    assert show.kind == "tvshow"
    for number in (w["episodeid"] for w in kodi_sim.writes_of("VideoLibrary.SetEpisodeDetails")):
        assert kodi_sim.find_item("episode", number)["playcount"] == 1


async def test_marking_refuses_other_kinds_and_unknown_ids(library, kodi_sim):
    assert (
        await fail(library.set_watched(MediaRef(kind="artist", id=7), watched=True))
    ).code == "not_supported"
    assert (
        await fail(library.set_watched(MediaRef(file="plugin://x/"), watched=True))
    ).code == "not_supported"
    assert (
        await fail(library.set_watched(MediaRef(kind="movie", id=999999), watched=True))
    ).code == "not_found"
    assert kodi_sim.writes == []


# --- subtitles -------------------------------------------------------------------------


async def test_subtitle_search_needs_a_playing_video(library, kodi_sim):
    assert (await fail(library.subtitles_search(ENGLISH_ARABIC, None, 5))).code == "no_player"


async def test_subtitle_search_asks_every_addon_and_reports_each(library, kodi_sim):
    await library.play(FILM, "now", None)
    kodi_sim.hang_seconds = 0.6
    answer = await library.subtitles_search(ENGLISH_ARABIC, None, 0.3)
    statuses = {a["addon"]: a for a in answer["addons"]}
    assert set(statuses) == {
        "service.subtitles.opensubtitles",
        "service.subtitles.opensubtitles-com",
        "service.subtitles.subsceneplus",
    }
    com = statuses["service.subtitles.opensubtitles-com"]
    assert (com["status"], com["count"], com["addon_name"]) == ("ok", 11, "OpenSubtitles.com")
    assert statuses["service.subtitles.opensubtitles"]["status"] == "timeout"  # never answered
    assert statuses["service.subtitles.subsceneplus"]["status"] == "empty"  # -32602: nothing
    assert statuses["service.subtitles.subsceneplus"]["count"] == 0
    assert all("elapsed_ms" in s for s in answer["addons"])
    searched = [
        c.params["directory"]
        for c in kodi_sim.calls
        if "action=search" in c.params.get("directory", "")
    ]
    assert (
        "plugin://service.subtitles.opensubtitles-com/"
        "?action=search&languages=English,Arabic&preferredlanguage=English"
    ) in searched
    assert statuses["service.subtitles.opensubtitles"]["elapsed_ms"] >= 250


async def test_subtitle_results_are_ordered_by_language_then_rating(library, kodi_sim):
    await library.play(FILM, "now", None)
    answer = await library.subtitles_search(
        ENGLISH_ARABIC, ["service.subtitles.opensubtitles-com"], 5
    )
    results = answer["results"]
    assert len(results) == 11
    assert len(answer["addons"]) == 1
    assert {r["language"] for r in results} == {"English", "Arabic"}
    languages = [r["language"] for r in results]
    assert languages == sorted(languages, key=ENGLISH_ARABIC.index)
    first = results[0]
    assert first["addon"] == "service.subtitles.opensubtitles-com"
    assert first["download"].startswith(
        "plugin://service.subtitles.opensubtitles-com/?action=download"
    )
    assert first["label"] == first["language"]
    assert first["rating"] == 0  # the recording kept no rating pictures


async def test_subtitle_languages_default_to_kodis_setting(library, kodi_sim):
    await library.play(FILM, "now", None)
    await library.subtitles_search(None, ["service.subtitles.subsceneplus"], 5)
    sent = [
        c.params["directory"]
        for c in kodi_sim.calls
        if "action=search" in c.params.get("directory", "")
    ]
    assert sent == [
        (
            "plugin://service.subtitles.subsceneplus/"
            "?action=search&languages=Arabic,English&preferredlanguage=Arabic"
        )
    ]


async def test_subtitle_search_names_an_unknown_addon(library, kodi_sim):
    await library.play(FILM, "now", None)
    assert (
        await fail(library.subtitles_search(None, ["service.subtitles.nope"], 5))
    ).code == "not_found"


async def test_no_subtitle_addon_is_not_supported():
    stub = Stub(
        {
            "Player.GetActivePlayers": [{"playerid": 1, "type": "video"}],
            "Addons.GetAddons": {"addons": []},
        }
    )
    assert (
        await fail(Library(stub).subtitles_search(["English"], None, 5))
    ).code == "not_supported"


async def test_subtitle_results_parse_flag_and_rating_pictures():
    def entry(number, label, flag, stars):
        return {
            "file": f"plugin://service.subtitles.x/?action=download&id={number}",
            "filetype": "file",
            "label": label,
            "art": {"thumb": f"image://{flag}/", "icon": f"image://{stars}/"},
        }

    stub = Stub(
        {
            "Player.GetActivePlayers": [{"playerid": 1, "type": "video"}],
            "Addons.GetAddons": {"addons": [{"addonid": "service.subtitles.x", "name": "X"}]},
            "Files.GetDirectory": {
                "files": [
                    entry(1, "Arabic", "ar", 5),
                    entry(2, "English", "en", 2),
                    entry(3, "English", "en", 4),
                ]
            },
        }
    )
    answer = await Library(stub).subtitles_search(["English", "Arabic"], None, 5)
    assert [(r["language"], r["language_code"], r["rating"]) for r in answer["results"]] == [
        ("English", "en", 4),
        ("English", "en", 2),
        ("Arabic", "ar", 5),
    ]
    assert answer["addons"][0]["status"] == "ok"


async def test_subtitle_load_adds_switches_and_reports_the_index(library, kodi_sim):
    await library.play(FILM, "now", None)
    before = len(kodi_sim.player.subtitles)
    await library.subtitles_search(ENGLISH_ARABIC, ["service.subtitles.opensubtitles-com"], 5)
    download = (
        "plugin://service.subtitles.opensubtitles-com/?action=download&id=8370539&language=Arabic"
    )
    answer = await library.subtitles_load(download)
    path = (
        "/storage/.kodi/userdata/addon_data/service.subtitles.opensubtitles-com/temp/"
        "TempSubtitle.23c885a4.arabic.srt"
    )
    assert answer["path"] == path
    assert kodi_sim.writes_of("Player.AddSubtitle") == [{"playerid": 1, "subtitle": path}]
    player = kodi_sim.player
    assert len(player.subtitles) == before + 1
    assert answer["subtitle"] == player.subtitles[-1]["index"] == player.subtitle
    assert player.subtitle_on is True
    assert kodi_sim.writes_of("Player.SetSubtitle")[-1] == {
        "playerid": 1, "subtitle": answer["subtitle"], "enable": True
    }  # fmt: skip


async def test_subtitle_load_checks_its_input(library, kodi_sim):
    download = (
        "plugin://service.subtitles.opensubtitles-com/?action=download&id=8370539&language=Arabic"
    )
    assert (await fail(library.subtitles_load(download))).code == "no_player"
    await library.play(FILM, "now", None)
    for bad in (
        "/storage/.kodi/userdata/x.srt",
        "plugin://plugin.video.jellyfin/?mode=reset",
        "plugin://service.subtitles.not-installed/?action=download",
        "plugin://service.subtitles.opensubtitles-com\n/x",
    ):
        assert (await fail(library.subtitles_load(bad))).code == "invalid_format"
    # A well-formed address that no search returned is refused too.
    unoffered = "plugin://service.subtitles.opensubtitles-com/?action=download&id=1"
    assert (await fail(library.subtitles_load(unoffered))).code == "invalid_format"
    assert kodi_sim.writes_of("Player.AddSubtitle") == []


async def test_subtitle_load_reports_a_download_that_gave_no_file():
    search = "plugin://service.subtitles.x/?action=download&id=1"

    def listing(params):
        if "action=search" in params["directory"]:
            return {"files": [{"file": search, "filetype": "file", "label": "English"}]}
        return {"files": []}

    stub = Stub(
        {
            "Player.GetActivePlayers": [{"playerid": 1, "type": "video"}],
            "Addons.GetAddons": {"addons": [{"addonid": "service.subtitles.x", "name": "X"}]},
            "Files.GetDirectory": listing,
        }
    )
    library = Library(stub)
    await library.subtitles_search(["English"], None, 5)
    assert (await fail(library.subtitles_load(search))).code == "download_failed"


@pytest.mark.parametrize(
    "path",
    [
        "special://home/",
        "Special://home/",
        "  special://home/",
        "SPECIAL://home",
        "special:/x",
        "special%3a%2f%2fhome%2f",
        "file:///etc/",
        "/storage/",
        "./a",
        "../x",
        "storage/x",
        "",
        "zip://%2fetc/",
        "zip://special%3a%2f%2fhome%2fx.zip/",
        "rar://%2fstorage%2fa.rar/",
        "archive://%2fstorage%2fbackup%2fx.tar/",
        "multipath://special%3a%2f%2fhome%2f/",
        "multipath://smb%3a%2f%2fnas%2fa%2f/%2fstorage%2f/",
        "stack://smb://nas/a.mkv , /storage/b.mkv",
        "stack:///storage/a.mkv , /storage/b.mkv",
        "udf://%2fstorage%2fa.iso/",
        "bluray://%2fstorage%2fa.iso/",
        "image://%2fstorage%2fa.png/",
        "zip://zip://zip://zip://zip://zip://zip://zip://%2fetc/",
        "weird://x/",
        "plugin://a/\x00",
    ],
)
def test_system_path_variants_are_all_caught(path):
    assert is_system_path(path) is True


@pytest.mark.parametrize(
    "path",
    [
        "plugin://plugin.video.jellyfin/",
        "Plugin://plugin.video.jellyfin/",
        "videodb://movies/titles/",
        "musicdb://",
        "library://video/",
        "kodi_remote://continue",
        "smb://nas/films/",
        "nfs://nas/films/",
        "https://example.invalid/a.mkv",
        "sftp://nas/a",
        "zip://smb%3a%2f%2fnas%2fa.zip/",
        "stack://smb://nas/a.mkv , smb://nas/b.mkv",
    ],
)
def test_open_paths_stay_open(path):
    assert is_system_path(path) is False


def test_a_ref_is_system_by_file_or_by_path():
    assert ref_is_system(MediaRef(file="special://home/x.mkv"))
    assert ref_is_system(MediaRef(file="/storage/x.mkv"))
    assert ref_is_system(MediaRef(path="/storage/"))
    assert not ref_is_system(MediaRef(file="plugin://x/?play=1"))
    assert not ref_is_system(MediaRef(kind="movie", id=1))


async def test_random_order_is_the_same_on_every_page_of_one_copy(library):
    path = "videodb://tvshows/titles/"
    sort = {"by": "random", "order": "asc"}
    first = await library.browse(path, limit=5, sort=sort)
    second = await library.browse(path, start=5, limit=5, sort=sort)
    whole = await library.browse(path, limit=500, sort=sort)
    ids = [i.id for i in whole["items"]]
    assert [i.id for i in first["items"]] + [i.id for i in second["items"]] == ids[:10]
    assert len(set(ids)) == 12
    refreshed = [
        [i.id for i in (await library.browse(path, limit=500, sort=sort, refresh=True))["items"]]
        for _ in range(4)
    ]
    assert any(order != ids for order in refreshed)  # a new copy shuffles again


async def test_a_cut_folder_reports_kodis_real_total(client, monkeypatch):
    real = client.call

    async def call(method, params=None, *, timeout=None):
        answer = await real(method, params, timeout=timeout)
        if method == "Files.GetDirectory":
            answer["limits"]["total"] = 9000
        return answer

    monkeypatch.setattr(client, "call", call)
    library = Library(client)
    assert (await library.browse("videodb://tvshows/titles/"))["kodi_total"] == 9000
