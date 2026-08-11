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
    """Cost gating moved inside the analyst; the pipeline only honors the toggle."""
    assert _should_skip_analyst({}) == (False, "analyst_enabled")
    assert _should_skip_analyst({"analyst": True}) == (False, "analyst_enabled")
    assert _should_skip_analyst(None) == (False, "analyst_enabled")


def test_analyst_skipped_when_systems_analyst_off():
    assert _should_skip_analyst({"analyst": False}) == (True, "systems_analyst_off")
