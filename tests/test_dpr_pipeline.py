"""Dynamic Pipeline Routing (DPR) gate tests plus TurnPipeline.run staging regressions."""

import asyncio
from unittest.mock import MagicMock, patch

from engine.pipeline import (
    TurnContextState,
    TurnPipeline,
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
        {"name": "Ren Carver", "id": "ren"},
        {"name": "Kesh", "id": "guild_officer_kesh"},
    ]
    tc = TurnContextState(
        user_input=user_input,
        context={
            "systems": systems or {"rules_validation": True, "npc_intent": True},
            "characters": chars,
            "user_character": "you",
            "user_character_label": "Jordan",
            "scene": "test",
            "combat_active": combat_active,
            "state_manager": type("SM", (), {"techniques": {}})(),
        },
    )
    tc.is_combat = is_combat
    _apply_dpr_to_context(tc)
    return tc


def test_social_turn_skips_referee_when_no_rule_is_triggered():
    tc = _tc("Hey Ren, want to go to Crossing Gate?")
    assert tc.diagnostics["dpr"]["mode"] == "social"
    skip_ref, ref_reason = _should_skip_referee(tc, "")
    skip_intent, intent_reason = _should_skip_intent(tc)
    assert skip_ref is True
    assert ref_reason == "narrator_enforced"
    assert skip_intent is True
    assert intent_reason == "dpr_social_mode"


def test_social_turn_still_skips_referee_llm_with_triggered_rule():
    """Hard rules enforce via narrator; pre-narration referee LLM removed."""
    tc = _tc("Hey Ren, want to go to Crossing Gate?")
    assert tc.diagnostics["dpr"]["mode"] == "social"
    skip_ref, ref_reason = _should_skip_referee(tc, "No flying.")
    assert skip_ref is True
    assert ref_reason == "narrator_enforced"


def test_talking_about_fighting_stays_social_without_combat_active():
    tc = _tc("I could punch you if this keeps up.")
    assert tc.diagnostics["dpr"]["mode"] == "social"
    skip_intent, reason = _should_skip_intent(tc)
    assert skip_intent is True
    assert reason == "dpr_social_mode"


def test_a_punch_elbow_shove_or_kick_stays_social():
    for line in (
        "I drive my elbow into his ribs.",
        "*I punch the guard in the throat.*",
        "I shove him into the wall.",
        "I kick him in the shin.",
        "*Kicks a pebble off the curb.*",
        "*hands shoved in his hoodie pocket.*",
    ):
        tc = _tc(line)
        assert tc.diagnostics["dpr"]["mode"] == "social", line
        assert "kinetic_input" not in tc.diagnostics["dpr"]
        assert tc.diagnostics["dpr"]["combat_active"] is False
        skip_intent, reason = _should_skip_intent(tc)
        assert skip_intent is True
        assert reason == "dpr_social_mode"


def test_threat_in_dialogue_stays_social():
    tc = _tc('"I will punch you," I say, not moving.')
    assert tc.diagnostics["dpr"]["mode"] == "social"


def test_combat_active_enables_combat_gear():
    tc = _tc("...", combat_active=True)
    assert tc.diagnostics["dpr"]["mode"] == "combat"
    skip_intent, reason = _should_skip_intent(tc)
    assert skip_intent is False


def test_combat_active_skips_intent_with_single_npc():
    tc = _tc(
        "Ren swings.",
        combat_active=True,
        characters=[{"name": "Ren Carver", "id": "ren"}],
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
        {"name": "Jordan", "is_player": True, "state": {"stats": {"hp": 10}}},
        {
            "name": "Ren Carver",
            "id": "ren",
            "state": {"stats": {"hp": 0}, "conditions": ["Incapacitated"]},
        },
        {"name": "Kesh", "id": "guild_officer_kesh", "state": {"stats": {"hp": 10}}},
    ]
    tc = _tc("I punch Kesh.", characters=chars, combat_active=True)
    assert tc.diagnostics["dpr"]["npc_count"] == 1
    skip_intent, reason = _should_skip_intent(tc)
    assert skip_intent is True
    assert reason == "single_npc_no_coordination"


def test_named_technique_forces_combat_mode():
    tc = _tc("I use smoke-step to dodge.", is_combat=True)
    dpr = resolve_dpr(tc)
    assert dpr["mode"] == "combat"
    assert dpr["is_combat_move"] is True


def test_combat_referee_llm_removed_even_with_hard_rules():
    tc = _tc("Ren attacks.", combat_active=True)
    skip_ref, reason = _should_skip_referee(tc, "Characters cannot fly.")
    assert skip_ref is True
    assert reason == "narrator_enforced"


def test_analyst_not_skipped_by_dpr_mode_without_opt_in():
    """DPR mode alone never skips the analyst."""
    skip, reason = _should_skip_analyst({"npc_intent": False, "rules_validation": False})
    assert skip is False
    assert reason == "analyst_enabled"


def test_pipeline_sets_parsed_intent_before_narration():
    """Regression: run() must use self.tc when staging narration (not bare tc)."""
    state = MagicMock()
    state.config = {"system_math": {}}
    char = {
        "name": "Jordan Reed",
        "state": {"hp": 100, "max_hp": 100, "energy": 50, "max_energy": 50, "cooldowns": {}},
    }
    ctx = {
        "state_manager": state,
        "characters": [char],
        "user_character": "Jordan Reed",
        "scene": "Ashfall Crossing",
        "world_state": "",
        "history": [],
        "turn_count": 0,
        "systems": {},
        "chrono": {},
        "session_prefs": {},
        "use_inventory": True,
    }
    pipeline = TurnPipeline("Hello there.", ctx)

    async def fake_referee_intent():
        pipeline.tc.parsed_decisions = {"npcs": []}
        pipeline.tc.rule_violation = None

    async def fake_narration():
        pipeline.tc.final_output = "The ash settles."
        pipeline.tc.response = "The ash settles."
        pipeline.tc.status = "ACTIVE"
        pipeline.tc.early_exit = False

    async def fake_post_turn():
        pipeline.tc.result = {"narration_text": pipeline.tc.final_output}

    with patch.object(pipeline, "_stage_parallel_referee_intent", fake_referee_intent), patch.object(
        pipeline, "_stage_llm_narration", fake_narration
    ), patch.object(pipeline, "_stage_post_turn_sync", fake_post_turn), patch.object(
        pipeline, "_stage_combat_math", return_value=None
    ), patch.object(
        pipeline, "_prep_validation_context", return_value=None
    ):
        result = asyncio.run(pipeline.run())

    assert pipeline.tc.context.get("_parsed_intent") == {"npcs": []}
    assert "error" not in (result or {})
