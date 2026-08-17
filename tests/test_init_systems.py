"""Init systems toggles are honored when sent from the client."""

from engine.pipeline import (
    TurnContextState,
    _apply_dpr_to_context,
    _should_skip_intent,
    _should_skip_referee,
)


def _tc(systems: dict, user_input: str = "hello", characters=None, combat_active: bool = False) -> TurnContextState:
    chars = characters or [{"name": "Maki", "id": "maki"}]
    tc = TurnContextState(
        user_input=user_input,
        context={
            "systems": systems,
            "characters": chars,
            "user_character": "you",
            "scene": "test",
            "combat_active": combat_active,
            "state_manager": type("SM", (), {"techniques": {}})(),
        },
    )
    _apply_dpr_to_context(tc)
    return tc


def test_systems_off_skip_referee_and_intent():
    tc = _tc({"rules_validation": False, "npc_intent": False})
    skip_ref, ref_reason = _should_skip_referee(tc, "hard rule text")
    skip_intent, intent_reason = _should_skip_intent(tc)
    assert skip_ref is True
    assert skip_intent is True
    assert ref_reason == "systems_rules_validation_off"
    assert intent_reason == "systems_npc_intent_off"


def test_social_turn_skips_referee_when_no_rule_is_triggered():
    tc = _tc({"rules_validation": True, "npc_intent": True}, user_input="hello there friend")
    skip_ref, ref_reason = _should_skip_referee(tc, "")
    skip_intent, intent_reason = _should_skip_intent(tc)
    assert skip_ref is True
    assert skip_intent is True
    assert ref_reason == "dpr_social_mode"
    assert intent_reason == "dpr_social_mode"


def test_social_turn_does_not_exempt_a_triggered_hard_rule():
    tc = _tc({"rules_validation": True, "npc_intent": True}, user_input="hello there friend")
    skip_ref, ref_reason = _should_skip_referee(tc, "hard rule text")
    assert skip_ref is False
    assert ref_reason == "hard_rule_triggered"


def test_rules_validation_off_still_beats_a_triggered_rule():
    """Turning rule enforcement off must remain absolute, not partially enforced."""
    tc = _tc({"rules_validation": False, "npc_intent": True}, user_input="hello there friend")
    skip_ref, ref_reason = _should_skip_referee(tc, "hard rule text")
    assert skip_ref is True
    assert ref_reason == "systems_rules_validation_off"


def test_token_economy_skip_does_not_outrank_a_triggered_hard_rule():
    tc = _tc({"rules_validation": True, "npc_intent": True}, user_input="hello there friend")
    tc.context["token_economy"] = {"skip_validation_llm": True}
    skip_ref, ref_reason = _should_skip_referee(tc, "hard rule text")
    assert skip_ref is False
    assert ref_reason == "hard_rule_triggered"


def test_token_economy_skip_still_applies_when_no_rule_triggered():
    tc = _tc({"rules_validation": True, "npc_intent": True}, user_input="hello there friend")
    tc.context["token_economy"] = {"skip_validation_llm": True}
    skip_ref, ref_reason = _should_skip_referee(tc, "")
    assert skip_ref is True
    assert ref_reason == "token_economy_skip"


def test_combat_active_enables_referee_and_intent_with_two_npcs():
    tc = _tc(
        {"rules_validation": True, "npc_intent": True},
        user_input="the brawl continues",
        characters=[
            {"name": "Maki", "id": "maki"},
            {"name": "Kim", "id": "kim"},
        ],
        combat_active=True,
    )
    skip_ref, ref_reason = _should_skip_referee(tc, "hard rule text")
    skip_intent, intent_reason = _should_skip_intent(tc)
    assert skip_ref is False
    assert skip_intent is False
    assert ref_reason == "hard_rule_triggered"
    assert "2_active_npcs" in intent_reason
