from engine.character_scenarios import (
    normalize_scenario_entry,
    normalize_starting_scenarios,
    scenario_opening_and_context,
)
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
    opening = "She's guarded but curious — you bumped into her by accident."
    assert [row["title"] for row in rows] == ["Default", "Café", "Duplicate"]
    assert rows[0]["first_message"] == "Legacy default guidance."
    assert rows[0]["context"] == "Legacy default guidance."
    assert rows[1]["first_message"] == opening
    assert rows[1]["context"] == opening
    assert rows[2]["first_message"] == opening
    assert rows[2]["context"] == opening


def test_same_opening_keeps_distinct_titles_and_collapses_exact_copies():
    from engine.character_scenarios import normalize_scenario_preset_list

    rows = normalize_scenario_preset_list([
        {"id": "dawn", "title": "Dawn", "scenario": "The gate is open."},
        {"id": "dusk", "title": "Dusk", "scenario": "The gate is open."},
        {"title": "Dawn", "scenario": "The gate is open."},
        {"title": "Dawn", "scenario": "The gate is open."},
    ])
    assert [row["title"] for row in rows] == ["Dawn", "Dusk", "Dawn"]


def test_normalize_split_first_message_and_context():
    rows = normalize_starting_scenarios({
        "starting_scenarios": [
            {
                "title": "Gate",
                "first_message": "Ash hangs at the booth.",
                "context": "Kesh wants the cord kept quiet. Mira is not here.",
                "location": "Crossing Gate",
                "characters": ["Guild Officer Kesh"],
            },
        ],
    })
    assert rows[0]["first_message"] == "Ash hangs at the booth."
    assert rows[0]["context"] == "Kesh wants the cord kept quiet. Mira is not here."
    assert rows[0]["scenario"] == "Ash hangs at the booth."
    assert rows[0]["location"] == "Crossing Gate"
    assert rows[0]["characters"] == ["Guild Officer Kesh"]


def test_normalize_context_only_preset():
    rows = normalize_starting_scenarios({
        "starting_scenarios": [
            {"title": "Oil only", "first_message": "", "context": "Keep the night bell overdue."},
        ],
    })
    assert len(rows) == 1
    assert rows[0]["first_message"] == ""
    assert rows[0]["context"] == "Keep the night bell overdue."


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
    assert rows[0]["title"] == "Old"
    assert rows[0]["first_message"] == "Tense reunion after months apart."
    assert rows[0]["context"] == "Tense reunion after months apart."


def test_normalize_starting_scenarios_legacy_only():
    rows = normalize_starting_scenarios({"scenario": "  Alone at the station.  "})
    assert rows[0]["title"] == "Default"
    assert rows[0]["first_message"] == "Alone at the station."
    assert rows[0]["context"] == "Alone at the station."


def test_scenario_opening_and_context_helper():
    assert scenario_opening_and_context({
        "first_message": "Hi.",
        "context": "Keep it tense.",
    }) == ("Hi.", "Keep it tense.")
    assert scenario_opening_and_context({"scenario": "One blob."}) == ("One blob.", "One blob.")
    assert normalize_scenario_entry("Plain.")["context"] == "Plain."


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
    assert _should_skip_analyst({"analyst": False}) == (True, "ledger_frozen")


def test_analyst_fast_path_does_not_skip_a_narrated_beat():
    assert _should_skip_analyst(
        {"analyst": True, "analyst_fast_path": True},
        fast_path_eligible=True,
    ) == (False, "analyst_enabled")
    assert _should_skip_analyst(
        {"analyst": True, "analyst_fast_path": True},
        fast_path_eligible=False,
    ) == (False, "analyst_enabled")


def test_analyst_fast_path_skips_speech_only():
    assert _should_skip_analyst(
        {"analyst": True, "analyst_fast_path": True},
        social_speech_only=True,
    ) == (True, "social_take_speech")
    assert _should_skip_analyst(
        {"analyst": True},
        social_speech_only=True,
    ) == (False, "analyst_enabled")


def test_explicit_analyst_off_is_a_visible_freeze():
    assert _should_skip_analyst(
        {"analyst": False, "analyst_fast_path": True},
        fast_path_eligible=True,
    ) == (True, "ledger_frozen")


def test_empty_line_skips_analyst_on_stable_turn():
    assert _should_skip_analyst(
        {"analyst": True},
        fast_path_eligible=True,
        material_change=False,
    ) == (True, "stable_turn")
    assert _should_skip_analyst(
        {"analyst": True},
        fast_path_eligible=True,
        material_change=True,
    ) == (False, "analyst_enabled")
    assert _should_skip_analyst(
        {"analyst": True},
        fast_path_eligible=False,
        material_change=False,
    ) == (True, "stable_turn")


def test_analyst_strict_keeps_analyst_on_despite_fast_path():
    assert _should_skip_analyst(
        {"analyst": True, "analyst_fast_path": True, "analyst_strict": True},
        fast_path_eligible=True,
    ) == (False, "analyst_strict")
    assert _should_skip_analyst(
        {"analyst": False, "analyst_strict": True},
        fast_path_eligible=True,
    ) == (False, "analyst_strict")
