"""Material cue corroboration and analyst message shape."""

from engine.analyst.context import assemble_analyst_turn_message
from engine.pipeline.dpr import _turn_has_material_state_signal


def _long_narration_travel():
    return (
        "They grab their coats and head out into the cold night, leaving the venue "
        "behind as the streetlights flicker on. Kim leads the way toward the diner "
        "while Scott trails with the amp case rattling against his leg."
    )


def test_material_cue_suppressed_when_player_only_and_short_narration():
    hit, reason = _turn_has_material_state_signal(
        user_input="Let's head out to the diner.",
        narration="Kim gives",
        context={},
    )
    assert hit is False
    assert reason == "material_cue_uncorroborated"


def test_material_cue_when_player_and_adequate_narration():
    hit, reason = _turn_has_material_state_signal(
        user_input="Let's head out to the diner.",
        narration=_long_narration_travel(),
        context={},
    )
    assert hit is True
    assert reason in ("material_cue", "place_shift")


def test_assemble_analyst_turn_message_current_turn_wrapper():
    msg = assemble_analyst_turn_message(
        "Hero",
        "look around",
        "The room is quiet.",
        context={"turn_count": 2, "scene": "Dojo", "characters": [], "chrono": {}},
    )
    assert "<current_turn>" in msg
    assert "Hero: look around" in msg
    assert "<narrator_response>" in msg
    assert "Intent:" not in msg
    assert "<intent_plan>" not in msg
