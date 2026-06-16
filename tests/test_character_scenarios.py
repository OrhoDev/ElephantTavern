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


def test_should_skip_analyst_runs_after_fast_path_user_classifier():
    diag = {"classifier": {"state_relevant": False, "confidence": 1.0, "skipped": True}}
    skip, reason = _should_skip_analyst(diag, tier="tier2", is_combat=False)
    assert skip is False
    assert reason == "user_fast_path_only"


def test_should_skip_analyst_tier2_without_classifier_runs_analyst():
    skip, reason = _should_skip_analyst({}, tier="tier2", is_combat=False)
    assert skip is False
    assert reason == "no_classifier_result"


def test_should_skip_analyst_combat_never_skips():
    diag = {"classifier": {"state_relevant": False, "confidence": 1.0}}
    skip, reason = _should_skip_analyst(diag, tier="tier3", is_combat=True)
    assert skip is False
    assert reason == "combat_move"
