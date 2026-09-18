"""Dynamic Pipeline Routing (DPR) gate tests — combat_active + named techniques."""

from engine.pipeline import (
    TurnContextState,
    _apply_dpr_to_context,
    _should_skip_intent,
    _should_skip_referee,
    _should_skip_analyst,
    resolve_dpr,
)


def _tc(
    user_input: str,
    *,
    characters=None,
    systems=None,
    is_combat: bool = False,
    combat_active: bool = False,
) -> TurnContextState:
    chars = characters or [
        {"name": "Kim Pine", "id": "kim"},
        {"name": "Maki", "id": "maki"},
    ]
    tc = TurnContextState(
        user_input=user_input,
        context={
            "systems": systems or {"rules_validation": True, "npc_intent": True},
            "characters": chars,
            "user_character": "you",
            "user_character_label": "Jack",
            "scene": "test",
            "combat_active": combat_active,
            "state_manager": type("SM", (), {"techniques": {}})(),
        },
    )
    tc.is_combat = is_combat
    _apply_dpr_to_context(tc)
    return tc


def test_social_turn_skips_referee_when_no_rule_is_triggered():
    tc = _tc("Hey Kim, want to go to Costco?")
    assert tc.diagnostics["dpr"]["mode"] == "social"
    skip_ref, ref_reason = _should_skip_referee(tc, "")
    skip_intent, intent_reason = _should_skip_intent(tc)
    assert skip_ref is True
    assert ref_reason == "dpr_social_mode"
    assert skip_intent is True
    assert intent_reason == "dpr_social_mode"


def test_social_turn_still_runs_referee_for_a_triggered_rule():
    """
    Social mode is a cost gate, not a rules exemption. The relevance gate upstream has
    already decided this action touches a hard rule, so the referee must run.
    """
    tc = _tc("Hey Kim, want to go to Costco?")
    assert tc.diagnostics["dpr"]["mode"] == "social"
    skip_ref, ref_reason = _should_skip_referee(tc, "No flying.")
    assert skip_ref is False
    assert ref_reason == "hard_rule_triggered"


def test_talking_about_fighting_stays_social_without_combat_active():
    tc = _tc("I could punch you if this keeps up.")
    assert tc.diagnostics["dpr"]["mode"] == "social"
    skip_intent, reason = _should_skip_intent(tc)
    assert skip_intent is True
    assert reason == "dpr_social_mode"


def test_kinetic_input_forces_combat_before_analyst_flags_it():
    tc = _tc("I drive my elbow into his ribs.")
    assert tc.diagnostics["dpr"]["mode"] == "combat"
    assert tc.diagnostics["dpr"]["kinetic_input"] is True
    skip_ref, reason = _should_skip_referee(tc, "Characters cannot fly.")
    assert skip_ref is False
    assert reason != "dpr_social_mode"


def test_threat_in_dialogue_stays_social():
    tc = _tc('"I will punch you," I say, not moving.')
    assert tc.diagnostics["dpr"]["mode"] == "social"


def test_plain_attack_is_kinetic():
    tc = _tc("*I punch the guard in the throat.*")
    assert tc.diagnostics["dpr"]["mode"] == "combat"


def test_combat_active_enables_combat_gear():
    tc = _tc("...", combat_active=True)
    assert tc.diagnostics["dpr"]["mode"] == "combat"
    skip_intent, reason = _should_skip_intent(tc)
    assert skip_intent is False


def test_combat_active_skips_intent_with_single_npc():
    tc = _tc(
        "Kim swings.",
        combat_active=True,
        characters=[{"name": "Kim Pine", "id": "kim"}],
    )
    skip_intent, reason = _should_skip_intent(tc)
    assert skip_intent is True
    assert reason == "single_npc_no_coordination"


def test_combat_active_runs_intent_with_two_npcs():
    tc = _tc("The fight continues.", combat_active=True)
    skip_intent, reason = _should_skip_intent(tc)
    assert skip_intent is False
    assert "2_active_npcs" in reason


def test_defeated_npc_is_not_an_intent_actor():
    chars = [
        {"name": "Jack", "is_player": True, "state": {"stats": {"hp": 10}}},
        {
            "name": "Kim Pine",
            "id": "kim",
            "state": {"stats": {"hp": 0}, "conditions": ["Incapacitated"]},
        },
        {"name": "Maki", "id": "maki", "state": {"stats": {"hp": 10}}},
    ]
    tc = _tc("I punch Maki.", characters=chars, combat_active=True)
    assert tc.diagnostics["dpr"]["npc_count"] == 1
    skip_intent, reason = _should_skip_intent(tc)
    assert skip_intent is True
    assert reason == "single_npc_no_coordination"


def test_named_technique_forces_combat_mode():
    tc = _tc("I use smoke-step to dodge.", is_combat=True)
    dpr = resolve_dpr(tc)
    assert dpr["mode"] == "combat"
    assert dpr["is_combat_move"] is True


def test_combat_referee_runs_when_hard_rules_present():
    tc = _tc("Kim attacks.", combat_active=True)
    skip_ref, reason = _should_skip_referee(tc, "Characters cannot fly.")
    assert skip_ref is False
    assert reason == "hard_rule_triggered"


def test_analyst_not_skipped_by_dpr_mode_without_opt_in():
    """DPR mode alone never skips the analyst."""
    skip, reason = _should_skip_analyst({"npc_intent": False, "rules_validation": False})
    assert skip is False
    assert reason == "analyst_enabled"
