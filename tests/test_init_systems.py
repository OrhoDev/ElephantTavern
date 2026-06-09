"""Init systems toggles are honored when sent from the client."""

from engine.pipeline import TurnContextState, _should_skip_intent, _should_skip_referee


def _tc(systems: dict, user_input: str = "hello") -> TurnContextState:
    return TurnContextState(
        user_input=user_input,
        context={
            "systems": systems,
            "characters": [{"name": "Maki", "id": "maki"}],
            "user_character": "you",
            "scene": "test",
        },
    )


def test_explicit_systems_enable_referee_and_intent():
    tc = _tc({"rules_validation": True, "npc_intent": True})
    skip_ref, ref_reason = _should_skip_referee(tc, "hard rule text")
    skip_intent, intent_reason = _should_skip_intent(tc)
    assert skip_ref is False
    assert skip_intent is False
    assert ref_reason == "rules_present"
    assert "active_npcs" in intent_reason


def test_systems_off_skip_referee_and_intent():
    tc = _tc({"rules_validation": False, "npc_intent": False})
    skip_ref, ref_reason = _should_skip_referee(tc, "hard rule text")
    skip_intent, intent_reason = _should_skip_intent(tc)
    assert skip_ref is True
    assert skip_intent is True
    assert ref_reason == "systems_rules_validation_off"
    assert intent_reason == "systems_npc_intent_off"
