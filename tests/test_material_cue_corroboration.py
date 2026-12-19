"""Material cue corroboration and analyst message shape."""

from engine.analyst.context import assemble_analyst_turn_message
from engine.pipeline.dpr import _turn_has_material_state_signal, turn_cue_classes


def _long_narration_travel():
    return (
        "They grab their coats and head out into the cold night, leaving the venue "
        "behind as the streetlights flicker on. Ren leads the way toward the diner "
        "while Mira trails with the amp case rattling against his leg."
    )


def test_material_cue_suppressed_when_player_only_and_short_narration():
    hit, reason = _turn_has_material_state_signal(
        user_input="Let's head out to the diner.",
        narration="Ren gives",
        context={},
    )
    assert hit is False
    assert reason == "material_cue_uncorroborated"


def test_spoken_trust_is_material_when_narration_is_long_enough():
    narration = (
        "Ren Carver turns the brass copy over in her palm and asks what he wants her to do with it. "
        "She waits, weighing the offer, and meets his eyes without answering yet. "
        "The room stays quiet while she turns the metal once more and sets it on the table between them."
    )
    hit, reason = _turn_has_material_state_signal(
        user_input="I tell Ren I trust her with the apartment key.",
        narration=narration,
        context={},
    )
    assert hit is True
    assert reason == "material_cue"
    short_hit, short_reason = _turn_has_material_state_signal(
        user_input="I tell Ren I trust her with the apartment key.",
        narration="Ren nods.",
        context={},
    )
    assert short_hit is False
    assert short_reason == "material_cue_uncorroborated"


def test_spoken_debt_and_cipher_are_material_when_narration_is_long_enough():
    narration = (
        "Mira's hands go still on the wax seal and she keeps her eyes on the lane. "
        "She does not look at Jordan while she listens, and the stall noise stays "
        "behind them while the ash drifts between the crates. The wax cools under "
        "her thumb, and she waits until the lane is empty enough to answer."
    )
    plant = (
        "I take Mira Ashford aside at her stall and tell her the Free Company "
        "cipher for tonight is 'cinder-nine-ash', and that Kesh already marked "
        "three of her toll chits against the debt."
    )
    hit, reason = _turn_has_material_state_signal(
        user_input=plant,
        narration=narration,
        context={},
    )
    assert hit is True
    assert reason == "material_cue"
    classes = turn_cue_classes(user_input=plant, narration=narration, context={})
    assert "owe" in classes
    assert "other" in classes
    short_hit, short_reason = _turn_has_material_state_signal(
        user_input=plant,
        narration="Mira nods.",
        context={},
    )
    assert short_hit is False
    assert short_reason == "material_cue_uncorroborated"


def test_hand_and_afraid_are_cues():
    narration = (
        "Ren takes the weight of it and sets it on the table between them without a speech. "
        "The room stays quiet long enough for the radiator to tick twice, and she does not "
        "look away until he has finished saying the thing he came here to say."
    )
    hand_hit, hand_reason = _turn_has_material_state_signal(
        user_input="I hand Ren the brass lantern I was carrying.",
        narration=narration,
        context={},
    )
    assert hand_hit is True
    assert hand_reason == "material_cue"
    assert "item" in turn_cue_classes(
        user_input="I hand Ren the brass lantern I was carrying.",
        narration=narration,
        context={},
    )
    fear_classes = turn_cue_classes(
        user_input="I admit that I am afraid of the landlord, not of her.",
        narration=narration,
        context={},
    )
    assert "fear" in fear_classes
    aside = turn_cue_classes(
        user_input="On the other hand, the rain is loud.",
        narration=narration,
        context={},
    )
    assert "item" not in aside
    pocket = turn_cue_classes(
        user_input="I pull one hand from my pocket.",
        narration=narration,
        context={},
    )
    assert "item" not in pocket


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
