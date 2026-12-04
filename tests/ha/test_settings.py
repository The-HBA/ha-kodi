"""`kodi_remote/settings/get`, `set` and `reset` against the simulator.

The simulator keeps a value written by `Settings.SetSettingValue` and hands it back. Which
category a setting belongs to is a guess there (Kodi's answer does not say), so category tests
rely on the one recorded category (`player/subtitles`) and on the `coreelec` category, whose
settings carry the category name as their prefix. Writes are checked in `kodi_sim.writes`:
a read must never write, and a refused set must not reach Kodi.
"""

from __future__ import annotations

import pytest

from .helpers import call

GET, SET, RESET = ("kodi_remote/settings/" + n for n in ("get", "set", "reset"))
LANGUAGES = "subtitles.languages"


@pytest.fixture
async def ws(hass, hass_ws_client, kodi_entry):
    return await hass_ws_client(hass)


def setting_writes(sim):
    return [w for w in sim.writes if w.method.startswith("Settings.")]


async def test_get_lists_sections_with_labels_help_and_settings(ws, kodi_entry, kodi_sim):
    answer = await call(ws, kodi_entry, GET)
    assert answer["success"] is True
    result = answer["result"]
    sections = {s["id"]: s for s in result["sections"]}
    assert {"player", "system", "interface", "media", "services"} <= set(sections)
    assert sections["player"]["label"] == "Player"
    assert sections["player"]["help"]
    categories = {c["id"]: c for c in sections["player"]["categories"]}
    assert categories["subtitles"]["label"] == "Subtitles"
    languages = next(s for s in result["settings"] if s["id"] == LANGUAGES)
    assert languages["label"]
    assert languages["help"]
    assert (languages["section"], languages["category"]) == ("player", "subtitles")
    assert languages["type"] == "list"
    assert languages["control"] == {"type": "list", "format": "string", "multiselect": True}
    assert languages["value"] == ["Arabic", "English"]
    assert languages["settable"] is True
    assert languages["group"] is None
    assert setting_writes(kodi_sim) == []


async def test_every_setting_is_listed_once_and_within_the_level(ws, kodi_entry):
    ranks = {"basic": 0, "standard": 1, "advanced": 2, "expert": 3}
    by_level = {}
    for level, rank in ranks.items():
        answer = await call(ws, kodi_entry, GET, level=level)
        settings = answer["result"]["settings"]
        ids = [s["id"] for s in settings]
        assert len(ids) == len(set(ids))
        assert all(ranks[s["level"]] <= rank for s in settings)
        by_level[level] = set(ids)
    assert by_level["basic"] < by_level["standard"] < by_level["advanced"] < by_level["expert"]


async def test_the_default_level_is_standard(ws, kodi_entry):
    default = await call(ws, kodi_entry, GET)
    standard = await call(ws, kodi_entry, GET, level="standard")
    assert default["result"] == standard["result"]


async def test_one_category(ws, kodi_entry):
    answer = await call(ws, kodi_entry, GET, section="player", category="subtitles")
    result = answer["result"]
    assert [s["id"] for s in result["sections"]] == ["player"]
    assert [c["id"] for c in result["sections"][0]["categories"]] == ["subtitles"]
    ids = {s["id"] for s in result["settings"]}
    assert {"subtitles.fontname", LANGUAGES} <= ids
    assert {s["category"] for s in result["settings"]} == {"subtitles"}


async def test_coreelec_video_settings_are_listed_when_the_box_has_them(ws, kodi_entry):
    answer = await call(ws, kodi_entry, GET, section="system", category="coreelec", level="expert")
    ids = {s["id"] for s in answer["result"]["settings"]}
    assert {
        "coreelec.amlogic.disabledolbyvision",
        "coreelec.amlogic.sdr2hdr",
        "coreelec.amlogic.hdr2sdr",
    } <= ids
    assert {s["section"] for s in answer["result"]["settings"]} == {"system"}


async def test_list_settings_carry_their_options_and_numbers_their_range(ws, kodi_entry):
    answer = await call(ws, kodi_entry, GET, level="expert")
    settings = {s["id"]: s for s in answer["result"]["settings"]}
    font = settings["subtitles.fontname"]
    assert font["options"] == [{"label": "Default DejaVu Sans", "value": "DEFAULT"}]
    margin = settings["subtitles.marginvertical"]
    assert (margin["minimum"], margin["maximum"], margin["step"]) == (0.0, 50.0, 0.05)
    assert margin["options"] is None


async def test_action_and_disabled_settings_are_not_settable(ws, kodi_entry):
    answer = await call(ws, kodi_entry, GET, level="expert")
    settings = answer["result"]["settings"]
    actions = [s for s in settings if s["type"] == "action"]
    assert actions
    assert all(s["settable"] is False and s["value"] is None for s in actions)
    disabled = [s for s in settings if s["enabled"] is False and s["type"] != "action"]
    assert disabled
    assert all(s["settable"] is False for s in disabled)


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"section": "nope"}, "not_found"),
        ({"section": "player", "category": "nope"}, "not_found"),
        ({"category": "nope"}, "not_found"),
        ({"level": "root"}, "invalid_format"),
        ({"section": ""}, "invalid_format"),
        ({"section": 5}, "invalid_format"),
    ],
)
async def test_get_errors(ws, kodi_entry, fields, code):
    answer = await call(ws, kodi_entry, GET, **fields)
    assert answer["error"]["code"] == code


async def test_set_writes_reads_back_and_answers_the_kept_value(ws, kodi_entry, kodi_sim):
    answer = await call(ws, kodi_entry, SET, setting=LANGUAGES, value=["English"])
    assert answer["success"] is True, answer
    setting = answer["result"]["setting"]
    assert setting["id"] == LANGUAGES
    assert setting["value"] == ["English"]
    assert (setting["section"], setting["category"]) == ("player", "subtitles")
    # The only write is the one setting that was asked for.
    assert [(w.method, w.params) for w in setting_writes(kodi_sim)] == [
        ("Settings.SetSettingValue", {"setting": LANGUAGES, "value": ["English"]})
    ]
    again = await call(ws, kodi_entry, GET, section="player", category="subtitles")
    kept = next(s for s in again["result"]["settings"] if s["id"] == LANGUAGES)
    assert kept["value"] == ["English"]


async def test_set_each_simple_type(ws, kodi_entry, kodi_sim):
    answer = await call(ws, kodi_entry, GET, level="expert")
    settings = {s["id"]: s for s in answer["result"]["settings"]}
    boolean = next(s for s in settings.values() if s["type"] == "boolean" and s["settable"])
    flipped = await call(ws, kodi_entry, SET, setting=boolean["id"], value=not boolean["value"])
    assert flipped["result"]["setting"]["value"] is (not boolean["value"])
    number = settings["subtitles.marginvertical"]
    moved = await call(ws, kodi_entry, SET, setting=number["id"], value=7)
    assert moved["result"]["setting"]["value"] == 7
    integer = next(
        s
        for s in settings.values()
        if s["type"] == "integer" and s["settable"] and s["options"] is None
    )
    value = integer["minimum"]
    changed = await call(ws, kodi_entry, SET, setting=integer["id"], value=value)
    assert changed["result"]["setting"]["value"] == value
    assert len(setting_writes(kodi_sim)) == 3


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        (LANGUAGES, "English"),
        (LANGUAGES, [1]),
        (LANGUAGES, None),
        ("subtitles.parsecaptions", "yes"),
        ("subtitles.parsecaptions", 1),
        ("subtitles.marginvertical", 99),
        ("subtitles.marginvertical", "7"),
        ("subtitles.marginvertical", True),
        ("subtitles.fontname", "Comic Sans"),
        ("subtitles.fontname", 4),
    ],
)
async def test_set_refuses_a_value_of_the_wrong_type_before_it_reaches_kodi(
    ws, kodi_entry, kodi_sim, setting, value
):
    answer = await call(ws, kodi_entry, SET, setting=setting, value=value)
    assert answer["error"]["code"] == "invalid_format"
    assert setting_writes(kodi_sim) == []


async def test_set_refuses_an_action_a_disabled_setting_and_an_unknown_one(
    ws, kodi_entry, kodi_sim
):
    action = await call(ws, kodi_entry, SET, setting="lookandfeel.skinsettings", value="x")
    assert action["error"]["code"] == "not_supported"
    disabled = await call(ws, kodi_entry, SET, setting="gamesgeneral.rewindtime", value=60)
    assert disabled["error"]["code"] == "not_supported"
    unknown = await call(ws, kodi_entry, SET, setting="no.such.setting", value=1)
    assert unknown["error"]["code"] == "not_found"
    assert setting_writes(kodi_sim) == []


async def test_set_needs_an_id_and_a_value(ws, kodi_entry, kodi_sim):
    for fields in ({"value": 1}, {"setting": LANGUAGES}, {"setting": "", "value": 1}):
        answer = await call(ws, kodi_entry, SET, **fields)
        assert answer["error"]["code"] == "invalid_format"
    assert setting_writes(kodi_sim) == []


async def test_a_read_back_that_differs_answers_setting_rejected(ws, kodi_entry, kodi_sim):
    # Kodi can accept a call and keep another value (a setting that a rule resets).
    kodi_sim.handlers["Settings.SetSettingValue"] = lambda _params: True
    answer = await call(ws, kodi_entry, SET, setting=LANGUAGES, value=["English"])
    assert answer["error"]["code"] == "setting_rejected"


async def test_reset_returns_the_default_and_writes_only_the_reset(ws, kodi_entry, kodi_sim):
    await call(ws, kodi_entry, SET, setting=LANGUAGES, value=["English"])
    kodi_sim.writes.clear()
    answer = await call(ws, kodi_entry, RESET, setting=LANGUAGES)
    assert answer["success"] is True, answer
    setting = answer["result"]["setting"]
    assert setting["value"] == setting["default"]
    assert [(w.method, w.params) for w in kodi_sim.writes] == [
        ("Settings.ResetSettingValue", {"setting": LANGUAGES})
    ]


async def test_reset_errors(ws, kodi_entry, kodi_sim):
    unknown = await call(ws, kodi_entry, RESET, setting="no.such.setting")
    assert unknown["error"]["code"] == "not_found"
    action = await call(ws, kodi_entry, RESET, setting="lookandfeel.skinsettings")
    assert action["error"]["code"] == "not_supported"
    missing = await call(ws, kodi_entry, RESET)
    assert missing["error"]["code"] == "invalid_format"
    assert kodi_sim.writes == []
