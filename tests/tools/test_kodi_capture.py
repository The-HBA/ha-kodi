"""The capture tool's file names and login scrubbing, without a Kodi box."""

from __future__ import annotations

import json
from pathlib import Path

from tools import kodi_capture as kc

ENV = {
    "kodi_host": "10.9.8.7",
    "kodi_port": "8123",
    "kodi_user": "kodi",
    "kodi_pass": "very-secret",
}


def test_hash_ignores_key_order() -> None:
    assert kc.params_hash({"a": 1, "b": [2]}) == kc.params_hash({"b": [2], "a": 1})
    assert len(kc.params_hash({})) == 8


def test_same_call_in_another_state_gets_its_own_file(tmp_path: Path) -> None:
    kodi = kc.Recorder(ENV, tmp_path)
    for state, speed in (("playing", 1), ("paused", 0), ("paused", 0)):
        kodi.save("Player.GetProperties", {"playerid": 1}, {"result": {"speed": speed}}, 3, state)

    digest = kc.params_hash({"playerid": 1})
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == [
        f"Player.GetProperties__{digest}.json",
        f"Player.GetProperties__{digest}__paused.json",
    ]
    entry = json.loads((tmp_path / names[0]).read_text(encoding="utf-8"))
    assert entry["state"] == "playing"
    assert entry["error"] is None
    assert entry["recorded"].endswith("+03:00")


def test_login_never_reaches_a_file(tmp_path: Path) -> None:
    kodi = kc.Recorder(ENV, tmp_path)
    kodi.save(
        "Settings.GetSettings",
        {},
        {
            "result": {
                "settings": [
                    {"id": "services.webserverport", "value": 8123, "default": 8080},
                    {"id": "services.webserverusername", "value": "kodi"},
                    {"id": "services.webserverpassword", "value": "very-secret"},
                ],
                "url": "http://kodi:very-secret@10.9.8.7:8123/image",
            }
        },
        3,
        "idle",
    )

    text = next(tmp_path.iterdir()).read_text(encoding="utf-8")
    for secret in ("10.9.8.7", "8123", "very-secret"):
        assert secret not in text
    values = [s["value"] for s in json.loads(text)["result"]["settings"]]
    assert values == ["<redacted-port>", "<redacted-user>", "<redacted-pass>"]
