"""The sanitiser on small made-up recordings; none of the values here are real."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tools import sanitize_capture as sc
from tools.kodi_capture import call_filename

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "kodi21"
SERVER = "10.1.2.3"
ITEM = "0123456789abcdef0123456789abcdef"
VIDEOS = f"plugin://plugin.video.jellyfin/?mode=browse&type=homevideos&id={ITEM}"
ART = f"image://http%3a%2f%2f{SERVER}%3a8096%2fItems%2f{ITEM}%2fImages%2fPrimary/"


def _write(folder: Path, method: str, params: dict[str, Any], result: Any) -> None:
    call = {
        "method": method,
        "params": params,
        "result": result,
        "error": None,
        "elapsed_ms": 5,
        "recorded": "2026-01-01T07:00:00Z",
        "state": "idle",
    }
    path = call_filename(folder, method, params, "idle")
    path.write_text(json.dumps(call, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def raw(tmp_path: Path) -> Path:
    folder = tmp_path / "raw"
    folder.mkdir()
    _write(
        folder,
        "Files.GetDirectory",
        {"directory": VIDEOS},
        {
            "files": [
                {
                    "label": "Birthday at the lake",
                    "filetype": "file",
                    "file": f"plugin://plugin.video.jellyfin/?id={ITEM}&mode=play",
                    "art": {"thumb": ART},
                },
                {"label": "Recently added", "filetype": "directory", "file": VIDEOS},
            ]
        },
    )
    _write(
        folder,
        "AudioLibrary.GetSongs",
        {"limits": {"end": 1}},
        {
            "songs": [
                {
                    "songid": 1,
                    "label": "Our own song",
                    "artist": ["A relative"],
                    "file": f"http://{SERVER}:8096/Audio/{ITEM}/stream?api_key=abc123def",
                }
            ]
        },
    )
    _write(
        folder,
        "Settings.GetSettings",
        {"level": "expert"},
        {
            "settings": [
                {"id": "services.devicename", "value": "Smiths-Box", "default": "Kodi"},
                {"id": "services.webserverpassword", "value": "<redacted-pass>"},
            ]
        },
    )
    _write(
        folder,
        "VideoLibrary.GetMovies",
        {"sort": {"method": "title"}},
        {
            "movies": [
                {
                    "label": "A public film",
                    "file": "plugin://plugin.video.jellyfin/movies/?filename=Film+REMUX-GRP.mkv",
                    "plot": "Birthday at the lake, filmed by Jordan at nas.local",
                    "path": "smb://alex:hunter2@tower/home/alex/films/",
                }
            ]
        },
    )
    _write(
        folder,
        "Addons.GetAddons",
        {},
        {"addons": [{"version": "21.0.2.1", "mac": "aa:bb:cc:dd:ee:ff"}]},
    )
    (folder / "notes.md").write_text("Played Birthday at the lake.\n", encoding="utf-8")
    return folder


@pytest.fixture
def terms(tmp_path: Path) -> Path:
    path = tmp_path / "private-terms.txt"
    path.write_text("# comment\nJordan\n", encoding="utf-8")
    return path


def _all_text(folder: Path) -> str:
    return "".join(p.read_text(encoding="utf-8") for p in sorted(folder.iterdir()))


def test_replaces_private_values(raw: Path, tmp_path: Path, terms: Path) -> None:
    out = tmp_path / "clean"

    assert sc.sanitize(raw, out, terms) == 5

    text = _all_text(out)
    for private in (
        SERVER,
        ITEM,
        "Birthday",
        "Our own song",
        "A relative",
        "Smiths",
        "Jordan",
        "nas.local",
        "alex",
        "hunter2",
        "tower",
        "abc123def",
        "REMUX",
        "<redacted",
        "aa:bb:cc",
    ):
        assert private not in text, private
    for placeholder in (
        "192.0.2.10",
        "item-0001",
        "Family video 1",
        "Song 1",
        "Artist 1",
        "kodi-box",
        "filename=item.mkv",
        "A public film",
        "Recently added",
        "21.0.2+1",
    ):
        assert placeholder in text, placeholder


def test_placeholders_are_stable_and_files_renamed(raw: Path, tmp_path: Path, terms: Path) -> None:
    out = tmp_path / "clean"
    sc.sanitize(raw, out, terms)

    listing = json.loads(next(out.glob("Files.GetDirectory__*.json")).read_text(encoding="utf-8"))
    first = listing["result"]["files"][0]
    assert "item-0001" in listing["params"]["directory"]
    assert "id=item-0001" in first["file"]
    assert "%2fItems%2fitem-0001%2f" in first["art"]["thumb"]
    expected = call_filename(out, "Files.GetDirectory", listing["params"], "idle")
    assert expected.exists()
    assert "Family video 1" in (out / "notes.md").read_text(encoding="utf-8")


def test_home_video_titles_join_the_private_list(raw: Path, tmp_path: Path, terms: Path) -> None:
    sc.sanitize(raw, tmp_path / "clean", terms)
    sc.sanitize(raw, tmp_path / "clean", terms)

    assert sc.load_terms(terms) == ["Jordan", "Birthday at the lake"]


def test_check_passes_clean_fixtures(raw: Path, tmp_path: Path, terms: Path) -> None:
    out = tmp_path / "clean"
    sc.sanitize(raw, out, terms)

    assert sc.check(out, terms, tmp_path / "no.env") == []
    assert sc.main(["--check", str(out), "--terms", str(terms)]) == 0


def test_check_fails_on_the_raw_recording(raw: Path, terms: Path) -> None:
    assert sc.main(["--check", str(raw), "--terms", str(terms)]) == 1


@pytest.mark.parametrize(
    "planted",
    [
        "http://192.168.1.20:8096/Items",
        "image://http%3a%2f%2f10.0.0.9%2fa.jpg/",
        "seen from 8.8.8.8",
        "http://media-box:8096/",
        "tower.local",
        ITEM,
        "Items%2f" + ITEM,
        "12345678-1234-1234-1234-123456789abc",
        "3c:22:fb:00:11:22",
        "fe80::1c2b:3aff:fe4d:5e6f",
        "ftp://someone:pw@example.example/",
        "stream?api_key=zzz999",
        "/home/alex/videos",
        "?filename=Film-GRP.mkv",
        "Written by Jordan",
    ],
)
def test_check_fails_on_a_planted_value(
    raw: Path, tmp_path: Path, terms: Path, planted: str
) -> None:
    out = tmp_path / "clean"
    sc.sanitize(raw, out, terms)
    _write(out, "JSONRPC.Ping", {}, {"note": planted})

    assert sc.check(out, terms, tmp_path / "no.env")


@pytest.mark.parametrize(
    "planted",
    [
        {"password": "hunter2"},
        {"token": "abcdef"},
        {"apikey": "abcdef"},
        {"api_key": 12345},
        {"Authorization": "Bearer abcdef"},
        {"services.proxy.password": "abcdef"},
        "Authorization: Basic YWxleDpodW50ZXIy",
        "Basic%20YWxleDpodW50ZXIy",
        "write to alex@mail.test",
        {"version": "10.0.0.7"},
        {"minversion": "8.8.4.4"},
        "resource.language.fr_ca",
        "2026-12-01T21:04:05+03:00",
        "2026-12-01T21:04-0500",
        "Asia/Tokyo",
        "America/Argentina/Buenos_Aires",
        "tower.home",
        "tower.lan",
        "tower.local",
        "tower.internal",
        "\\\\tower\\films",
        "/storage/holidays/2019/",
        "/var/media/disk/films",
        "/media/usb/film.mkv",
        "smb://host-1.example/films/",
        "nfs://192.0.2.10/export",
        "image://%2fstorage%2fholidays%2fa.jpg/",
        "http://192.0.2.10:8096/Items",
        "image://http%3a%2f%2f192.0.2.10%3a8096%2fa/",
    ],
)
def test_check_needs_no_word_list_for(tmp_path: Path, planted: Any) -> None:
    _write(tmp_path, "JSONRPC.Ping", {}, {"note": planted})

    assert sc.check(tmp_path, tmp_path / "none", tmp_path / "no.env")


@pytest.mark.parametrize(
    "harmless",
    [
        {"password": ""},
        "2026-12-01T18:04:05Z and 2026-12-01T18:04:05+00:00",
        "Europe/London and UTC and Input/Output",
        {"sorttokens": ["abc"]},
        "Input.Home and metadata.local",
        "Basic information",
        "icon@2x.png",
        "/storage/.kodi/addons/x/icon.png",
        "special://home/media/a.png",
        "image://%2fstorage%2f.kodi%2fx%2fresources%2fmedia%2ficon.png/",
        "/storage/backup/20260101000000.tar",
        "http://192.0.2.10:8000/Items and http://192.0.2.1:8080/image",
    ],
)
def test_check_allows(tmp_path: Path, harmless: Any) -> None:
    _write(tmp_path, "JSONRPC.Ping", {}, {"note": harmless})

    assert sc.check(tmp_path, tmp_path / "none", tmp_path / "no.env") == []


def test_paths_ports_logins_and_versions_are_replaced(tmp_path: Path) -> None:
    raw, out = tmp_path / "raw", tmp_path / "clean"
    raw.mkdir()
    values = [
        "/storage/holidays/2019/",
        "/media/usb/film.mkv",
        "smb://tower/films/",
        "\\\\tower\\films",
        "image://%2fstorage%2fholidays%2fa.jpg/",
        "http://10.1.2.3:8096/Items",
        "Basic YWxleDpodW50ZXIy",
        "alex@mail.test",
        "tower.home",
    ]
    result = {"values": values, "password": "hunter2", "version": "21.0.2.1"}
    _write(raw, "JSONRPC.Ping", {}, result)

    sc.sanitize(raw, out, tmp_path / "none")

    text = _all_text(out)
    for private in ("holidays", "usb", "tower", "8096", "hunter2", "YWxl", "mail.test", "21.0.2.1"):
        assert private not in text, private
    assert sc.check(out, tmp_path / "none", tmp_path / "no.env") == []


def test_times_become_utc_and_zone_names_go(tmp_path: Path) -> None:
    raw, out = tmp_path / "raw", tmp_path / "clean"
    raw.mkdir()
    _write(raw, "JSONRPC.Ping", {}, {"at": "2026-12-01T21:04:05+03:00", "zone": "Asia/Tokyo"})
    call = json.loads(next(raw.glob("*.json")).read_text(encoding="utf-8"))
    call["recorded"] = "2026-12-01T21:04:05+03:00"
    next(raw.glob("*.json")).write_text(json.dumps(call), encoding="utf-8")
    (raw / "notes.md").write_text("## 2026-12-01T21:44+03:00\n", encoding="utf-8")

    sc.sanitize(raw, out, tmp_path / "none")

    saved = json.loads(next(out.glob("JSONRPC.Ping__*.json")).read_text(encoding="utf-8"))
    assert saved["recorded"] == "2026-12-01T18:04:05Z"
    assert saved["result"] == {"at": "2026-12-01T18:04:05Z", "zone": "Europe/London"}
    assert (out / "notes.md").read_text(encoding="utf-8") == "## 2026-12-01T18:44Z\n"
    assert sc.check(out, tmp_path / "none", tmp_path / "no.env") == []


@pytest.mark.parametrize(
    ("label", "value"),
    [("Network.Hostname", "living-room"), ("System.FriendlyName", "Kodi (living-room)")],
)
def test_check_fails_on_a_box_name(tmp_path: Path, label: str, value: str) -> None:
    _write(tmp_path, "XBMC.GetInfoLabels", {}, {label: value})

    findings = sc.check(tmp_path, tmp_path / "none", tmp_path / "no.env")

    assert any(f"{label}: box name" in f for f in findings)
    assert value not in " ".join(findings)


def test_box_names_are_replaced(tmp_path: Path) -> None:
    raw, out = tmp_path / "raw", tmp_path / "clean"
    raw.mkdir()
    _write(
        raw, "XBMC.GetInfoLabels", {}, {"Network.Hostname": "den", "System.FriendlyName": "K (den)"}
    )

    sc.sanitize(raw, out, tmp_path / "none")

    assert "den" not in _all_text(out)
    assert sc.check(out, tmp_path / "none", tmp_path / "no.env") == []


# --- Settings ----------------------------------------------------------------------------

ZONE = "Mars/Olympus"
SETTING = {
    "id": "locale.timezone",
    "value": ZONE,
    "default": ZONE,
    "options": [{"label": ZONE, "value": ZONE}],
    "minimum": ZONE,
}


def test_every_field_of_a_private_setting_is_replaced(tmp_path: Path) -> None:
    raw, out = tmp_path / "raw", tmp_path / "clean"
    raw.mkdir()
    _write(raw, "Settings.GetSettings", {}, {"settings": [dict(SETTING)]})
    _write(raw, "Settings.GetSettingValue", {"setting": "services.devicename"}, {"value": ZONE})

    sc.sanitize(raw, out, tmp_path / "none")

    assert ZONE not in _all_text(out)
    assert sc.check(out, tmp_path / "none", tmp_path / "no.env") == []


@pytest.mark.parametrize("field", ["value", "default", "options", "minimum"])
def test_check_inspects_each_field_of_a_setting(tmp_path: Path, field: str) -> None:
    clean = {
        "id": "locale.timezone",
        "value": "Europe/London",
        "default": "Europe/London",
        "options": [{"label": "Europe/London", "value": "Europe/London"}],
    }
    _write(tmp_path, "Settings.GetSettings", {}, {"settings": [{**clean, field: SETTING[field]}]})

    findings = sc.check(tmp_path, tmp_path / "none", tmp_path / "no.env")

    assert any(f"locale.timezone: {field}" in f for f in findings)
    assert ZONE not in " ".join(findings)


def test_check_inspects_a_setting_value_answer(tmp_path: Path) -> None:
    params = {"setting": "services.devicename"}
    _write(tmp_path, "Settings.GetSettingValue", params, {"value": "Den"})

    findings = sc.check(tmp_path, tmp_path / "none", tmp_path / "no.env")

    assert any("services.devicename: value" in f for f in findings)


# --- Personal titles and library names ---------------------------------------------------


def test_titles_in_the_queue_info_labels_and_path_folders(tmp_path: Path) -> None:
    raw, out = tmp_path / "raw", tmp_path / "clean"
    raw.mkdir()
    unknown = {"label": "Picnic", "title": "", "type": "unknown", "file": "plugin://x/?mode=play"}
    _write(raw, "Playlist.GetItems", {"playlistid": 1}, {"items": [unknown]})
    _write(
        raw,
        "XBMC.GetInfoLabels",
        {"labels": ["VideoPlayer.Title"]},
        {"VideoPlayer.Title": "Parade", "Player.Filename": "parade.mkv", "Player.FinishTime": "9"},
    )
    _write(
        raw,
        "Files.GetDirectory",
        {"directory": "plugin://plugin.video.jellyfin/lib/folder/"},
        {
            "files": [
                {"label": "Camping", "filetype": "file", "type": "unknown"},
                {"label": "Season 1", "filetype": "directory", "type": "unknown"},
            ]
        },
    )
    assert sc.check(raw, tmp_path / "none", tmp_path / "no.env")

    sc.sanitize(raw, out, tmp_path / "none")

    text = _all_text(out)
    for private in ("Picnic", "Parade", "parade.mkv", "Camping"):
        assert private not in text, private
    assert "Season 1" in text
    assert '"Player.FinishTime": "9"' in text


def test_info_labels_of_a_library_item_are_kept(tmp_path: Path) -> None:
    raw, out = tmp_path / "raw", tmp_path / "clean"
    raw.mkdir()
    _write(raw, "Player.GetItem", {}, {"item": {"label": "A public film", "type": "movie"}})
    _write(raw, "XBMC.GetInfoLabels", {}, {"VideoPlayer.Title": "A public film"})

    sc.sanitize(raw, out, tmp_path / "none")

    assert _all_text(out).count("A public film") == 2


def test_library_names_are_replaced(tmp_path: Path) -> None:
    raw, out = tmp_path / "raw", tmp_path / "clean"
    raw.mkdir()
    root = [
        {"label": name, "filetype": "directory", "file": "library://video/x/", "type": "unknown"}
        for name in ("Movies", "Cartoons", "Films-4K")
    ]
    _write(
        raw, "Files.GetDirectory", {"directory": "plugin://plugin.video.jellyfin/"}, {"files": root}
    )
    (raw / "notes.md").write_text("Played from Films-4K.\n", encoding="utf-8")
    terms = tmp_path / "terms.txt"
    assert sc.check(raw, terms, tmp_path / "no.env")

    sc.sanitize(raw, out, terms)

    text = _all_text(out)
    for private in ("Cartoons", "Films-4K"):
        assert private not in text, private
    assert "Movies" in text
    assert "Library 1" in text
    assert sc.load_terms(terms) == ["Films-4K"]


# --- What --check prints -----------------------------------------------------------------


def test_check_never_prints_what_it_found(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    terms = tmp_path / "terms.txt"
    terms.write_text("Zebedee\n", encoding="utf-8")
    folder = tmp_path / "folder"
    folder.mkdir()
    _write(folder, "AudioLibrary.GetArtists", {}, {"artists": [{"artist": "Ermintrude"}]})
    _write(folder, "JSONRPC.Ping", {}, {"Zebedee": {"plot": "by Zebedee at 10.1.2.3"}})

    assert sc.main(["--check", str(folder), "--terms", str(terms)]) == 1

    printed = capsys.readouterr().out
    assert "private term #1" in printed
    assert "personal name" in printed
    for private in ("Zebedee", "Ermintrude", "10.1.2.3", "warning"):
        assert private not in printed, private


def test_check_warns_without_a_word_list(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path, "JSONRPC.Ping", {}, "pong")

    assert sc.main(["--check", str(tmp_path), "--terms", str(tmp_path / "none")]) == 0

    assert capsys.readouterr().out.count("warning:") == 1


def test_check_judges_names_by_where_they_sit(tmp_path: Path) -> None:
    _write(tmp_path, "AudioLibrary.GetArtists", {}, {"artists": [{"artist": "Somebody"}]})

    findings = sc.check(tmp_path, tmp_path / "none", tmp_path / "no.env")

    assert any("personal name" in f for f in findings)


def test_check_finds_the_box_login_without_printing_it(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("kodi_pass=s3cret-word\n", encoding="utf-8")
    folder = tmp_path / "clean"
    folder.mkdir()
    _write(folder, "JSONRPC.Ping", {}, "s3cret-word")

    findings = sc.check(folder, tmp_path / "none", env)

    assert findings
    assert "s3cret-word" not in " ".join(findings)


def test_check_refuses_an_empty_folder(tmp_path: Path) -> None:
    assert sc.main(["--check", str(tmp_path)]) == 2


def test_committed_fixtures_are_clean_and_well_formed() -> None:
    assert sc.check(FIXTURES, FIXTURES / "no-terms", FIXTURES / "no.env") == []
    assert (FIXTURES / "introspect.json").is_file()
    keys = {"method", "params", "result", "error", "elapsed_ms", "recorded", "state"}
    for path in FIXTURES.glob("*__*.json"):
        call = json.loads(path.read_text(encoding="utf-8"))
        assert set(call) == keys, path.name
        method, digest = path.stem.split("__")[:2]
        expected = call_filename(FIXTURES, call["method"], call["params"], call["state"]).stem
        assert expected.split("__")[:2] == [method, digest], path.name
