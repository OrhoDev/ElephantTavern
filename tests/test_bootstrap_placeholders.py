"""Bootstrap opening lines expand SillyTavern-style placeholders."""

from api import _derive_bootstrap_messages


class _FakeState:
    world_name = "dm_test"
    world_rules = {}


def test_bootstrap_first_message_expands_user_and_char():
    target = {
        "name": "Jordan Reed",
        "character_id": "jordan_reed",
        "first_message": '*Jordan looked up.* "{{user}}, what\'s up?"',
    }
    out = _derive_bootstrap_messages(
        state=_FakeState(),
        standalone_mode=True,
        is_character_dm=True,
        target_seed=target,
        user_display_name="Alex",
    )
    msg = out["character_first_message"]
    assert "Alex" in msg
    assert "{{user}}" not in msg
    assert "{{char}}" not in msg
    assert out["character_first_speaker"] == "Jordan Reed"
    assert out["world_intro"] == ""


class _WorldState:
    world_name = "ashfall_crossing"
    world_rules = {"intro_message": "Ash drifts over the default crossing."}


def test_bootstrap_scenario_replaces_world_intro():
    out = _derive_bootstrap_messages(
        state=_WorldState(),
        standalone_mode=False,
        is_character_dm=False,
        target_seed=None,
        user_display_name="Jordan",
        starting_scenario="Tokugawa taps his cane. {{user}} is already in the sand.",
    )
    assert "Tokugawa taps his cane" in out["world_intro"]
    assert "Jordan" in out["world_intro"]
    assert "default crossing" not in out["world_intro"]
    assert "{{user}}" not in out["world_intro"]


def test_bootstrap_world_intro_used_when_no_scenario():
    out = _derive_bootstrap_messages(
        state=_WorldState(),
        standalone_mode=False,
        is_character_dm=False,
        target_seed=None,
        user_display_name="Jordan",
    )
    assert out["world_intro"] == "Ash drifts over the default crossing."
