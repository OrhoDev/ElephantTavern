from engine.character_scenarios import normalize_starting_scenarios
from engine.pipeline import _should_skip_analyst


def test_normalize_starting_scenarios_from_list():
    char = {
        "starting_scenarios": [
            {"title": "Café", "scenario": "She's guarded but curious — you bumped into her by accident."},
            {"title": "Duplicate", "scenario": "She's guarded but curious — you bumped into her by accident."},
        ],
        "scenario": "Legacy default guidance.",
    }
    rows = normalize_starting_scenarios(char)
    assert len(rows) == 2
    assert rows[0] == {"title": "Default", "scenario": "Legacy default guidance."}
    assert rows[1] == {
        "title": "Café",
        "scenario": "She's guarded but curious — you bumped into her by accident.",
    }


def test_normalize_starting_scenarios_keeps_location_and_characters():
    rows = normalize_starting_scenarios({
        "starting_scenarios": [
            {
                "title": "Gate",
                "scenario": "Ash at the booth.",
                "location": "Crossing Gate",
                "characters": ["Guild Officer Kesh", "mira_ashford", "Guild Officer Kesh"],
                "noise": 1,
            },
            {
                "title": "Comma cast",
                "scenario": "Market chatter.",
                "location": "  ",
                "characters": "Ren Carver, mira_ashford",
            },
        ],
    })
    assert rows[0]["location"] == "Crossing Gate"
    assert rows[0]["characters"] == ["Guild Officer Kesh", "mira_ashford"]
    assert "noise" not in rows[0]
    assert "location" not in rows[1]
    assert rows[1]["characters"] == ["Ren Carver", "mira_ashford"]


def test_normalize_starting_scenarios_legacy_scene_key():
    """Legacy cards used ``scene`` for preset text — still readable."""
    rows = normalize_starting_scenarios({
        "starting_scenarios": [{"title": "Old", "scene": "Tense reunion after months apart."}],
    })
    assert rows == [{"title": "Old", "scenario": "Tense reunion after months apart."}]


def test_normalize_starting_scenarios_legacy_only():
    rows = normalize_starting_scenarios({"scenario": "  Alone at the station.  "})
    assert rows == [{"title": "Default", "scenario": "Alone at the station."}]


def test_analyst_runs_unless_systems_toggle_off():
    """The fast gate is opt-in; existing/default sessions still run every turn."""
    assert _should_skip_analyst({}) == (False, "analyst_enabled")
    assert _should_skip_analyst({"analyst": True}) == (False, "analyst_enabled")
    assert _should_skip_analyst(None) == (False, "analyst_enabled")
    assert _should_skip_analyst(
        {"analyst": True},
        fast_path_eligible=True,
    ) == (False, "analyst_enabled")


def test_analyst_skipped_when_systems_analyst_off():
    assert _should_skip_analyst({"analyst": False}) == (True, "systems_analyst_off")


def test_analyst_fast_path_gate_is_functional_and_opt_in():
    assert _should_skip_analyst(
        {"analyst": True, "analyst_fast_path": True},
        fast_path_eligible=True,
    ) == (True, "opt_in_fast_path")
    assert _should_skip_analyst(
        {"analyst": True, "analyst_fast_path": True},
        fast_path_eligible=False,
    ) == (False, "analyst_enabled")


def test_explicit_analyst_off_wins_over_fast_path():
    assert _should_skip_analyst(
        {"analyst": False, "analyst_fast_path": True},
        fast_path_eligible=True,
    ) == (True, "systems_analyst_off")


def test_analyst_strict_keeps_analyst_on_despite_fast_path():
    assert _should_skip_analyst(
        {"analyst": True, "analyst_fast_path": True, "analyst_strict": True},
        fast_path_eligible=True,
    ) == (False, "analyst_strict")
    assert _should_skip_analyst(
        {"analyst": False, "analyst_strict": True},
        fast_path_eligible=True,
    ) == (False, "analyst_strict")
