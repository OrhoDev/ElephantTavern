"""Init systems toggles are honored when sent from the client."""

from engine.pipeline import (
    TurnContextState,
    _apply_dpr_to_context,
    _should_skip_intent,
    _should_skip_referee,
)


def _tc(systems: dict, user_input: str = "hello", characters=None, combat_active: bool = False) -> TurnContextState:
    chars = characters or [{"name": "Kesh", "id": "guild_officer_kesh"}]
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


def test_systems_off_skip_intent_referee_llm_always_skipped():
    tc = _tc({"rules_validation": False, "npc_intent": False})
    skip_ref, ref_reason = _should_skip_referee(tc, "hard rule text")
    skip_intent, intent_reason = _should_skip_intent(tc)
    assert skip_ref is True
    assert skip_intent is True
    assert ref_reason == "narrator_enforced"
    assert intent_reason == "systems_npc_intent_off"


def test_social_turn_skips_referee_llm():
    tc = _tc({"rules_validation": True, "npc_intent": True}, user_input="hello there friend")
    skip_ref, ref_reason = _should_skip_referee(tc, "")
    skip_intent, intent_reason = _should_skip_intent(tc)
    assert skip_ref is True
    assert skip_intent is True
    assert ref_reason == "narrator_enforced"
    assert intent_reason == "dpr_social_mode"


def test_triggered_hard_rule_does_not_run_referee_llm():
    tc = _tc({"rules_validation": True, "npc_intent": True}, user_input="hello there friend")
    skip_ref, ref_reason = _should_skip_referee(tc, "hard rule text")
    assert skip_ref is True
    assert ref_reason == "narrator_enforced"


def test_rules_validation_off_still_skips_referee_llm():
    tc = _tc({"rules_validation": False, "npc_intent": True}, user_input="hello there friend")
    skip_ref, ref_reason = _should_skip_referee(tc, "hard rule text")
    assert skip_ref is True
    assert ref_reason == "narrator_enforced"


def test_token_economy_skip_referee_llm_still_skipped():
    tc = _tc({"rules_validation": True, "npc_intent": True}, user_input="hello there friend")
    tc.context["token_economy"] = {"skip_validation_llm": True}
    skip_ref, ref_reason = _should_skip_referee(tc, "hard rule text")
    assert skip_ref is True
    assert ref_reason == "narrator_enforced"


def test_combat_active_enables_intent_with_two_npcs():
    tc = _tc(
        {"rules_validation": True, "npc_intent": True},
        user_input="the brawl continues",
        characters=[
            {"name": "Kesh", "id": "guild_officer_kesh"},
            {"name": "Ren", "id": "ren"},
        ],
        combat_active=True,
    )
    skip_ref, ref_reason = _should_skip_referee(tc, "hard rule text")
    skip_intent, intent_reason = _should_skip_intent(tc)
    assert skip_ref is True
    assert ref_reason == "narrator_enforced"
    assert skip_intent is False
    assert "2_active_npcs" in intent_reason
