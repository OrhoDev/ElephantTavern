"""Analyst shrink: Python owns mechanics; extractor focuses on interpretation."""

from engine.analyst import execute_analyst_pipeline, run_extractor
from engine.ese_apply import apply_ese_ops
from engine.pipeline.dpr import (
    _apply_dpr_to_context,
    sync_combat_active_after_analyst,
)
from engine.pipeline.turn import TurnContextState


def test_dpr_unnamed_attack_does_not_set_combat_active_without_extract():
    tc = TurnContextState(
        user_input="I punch him in the jaw.",
        context={"combat_active": False},
        diagnostics={},
    )
    dpr = _apply_dpr_to_context(tc)
    assert dpr["mode"] == "social"
    assert "kinetic_input" not in dpr
    assert tc.context.get("combat_active") is not True


def test_sync_combat_active_manual_lock_survives_banter():
    ctx = {
        "combat_active": True,
        "_combat_manual": True,
        "_dpr_mode": "combat",
    }
    write = sync_combat_active_after_analyst(
        ctx,
        [],
        user_input="How much does membership cost?",
        narration="Ren shrugs and quotes a price.",
    )
    assert write is None
    assert ctx["combat_active"] is True
    assert ctx.get("_combat_manual") is True


def test_explicit_combat_off_clears_manual_lock():
    ctx = {"combat_active": True, "_combat_manual": True}
    write = sync_combat_active_after_analyst(
        ctx,
        [{"type": "combat_state", "combat_active": False, "committed": True}],
        user_input="We stop.",
        narration="Matthew backs off.",
    )
    assert write is False
    assert ctx["combat_active"] is False
    assert "_combat_manual" not in ctx


def test_pre_analyst_empty_ops_keep_sticky_combat():
    from engine.pipeline.turn_post_sync import sync_post_narration_combat

    ctx = {
        "combat_active": True,
        "_dpr_mode": "combat",
    }
    diagnostics = {
        "dpr": {
            "mode": "combat",
            "tier": "tier2",
            "combat_active": True,
            "npc_count": 2,
            "is_combat_move": False,
        }
    }
    write = sync_post_narration_combat(
        ctx,
        [],
        user_input="How much does membership cost?",
        narration="Ren shrugs and quotes a price.",
        is_combat_move=False,
        diagnostics=diagnostics,
    )
    assert write is None
    assert ctx["combat_active"] is True
    assert ctx.get("_dpr_mode") == "combat"
    assert diagnostics["dpr"]["combat_active"] is True
    assert diagnostics["dpr"]["mode"] == "combat"


def test_post_narration_sync_with_peaceful_ops_updates_dpr():
    from engine.pipeline.turn_post_sync import sync_post_narration_combat

    ctx = {"combat_active": True, "_dpr_mode": "combat"}
    diagnostics = {
        "dpr": {
            "mode": "combat",
            "tier": "tier2",
            "combat_active": True,
            "npc_count": 1,
            "is_combat_move": False,
        }
    }
    write = sync_post_narration_combat(
        ctx,
        [{"type": "attribute", "attribute": "status.mood", "new_value": "calm", "committed": True}],
        user_input="We talk.",
        narration="They talk.",
        is_combat_move=False,
        diagnostics=diagnostics,
    )
    assert write is False
    assert ctx["combat_active"] is False
    assert ctx["_dpr_mode"] == "social"
    assert diagnostics["dpr"]["combat_active"] is False
    assert diagnostics["dpr"]["mode"] == "social"
    assert diagnostics["dpr"]["tier"] == "tier3"
    assert diagnostics["dpr"]["npc_count"] == 1


def test_sync_combat_active_clears_on_social_banter():
    ctx = {
        "combat_active": True,
        "_dpr_mode": "social",
    }
    cleared = sync_combat_active_after_analyst(
        ctx,
        [],
        user_input="How much does membership cost?",
        narration="Ren shrugs and quotes a price.",
    )
    assert cleared is False
    assert ctx["combat_active"] is False


def test_sync_combat_active_clears_when_dpr_mode_still_combat():
    ctx = {
        "combat_active": True,
        "_dpr_mode": "combat",
    }
    cleared = sync_combat_active_after_analyst(
        ctx,
        [],
        user_input="How much does membership cost?",
        narration="Ren shrugs and quotes a price.",
    )
    assert cleared is False
    assert ctx["combat_active"] is False
    assert ctx["_dpr_mode"] == "social"


def test_apply_ese_ops_combat_state_still_commits_flag():
    ctx = {"combat_active": False, "characters": [], "turn_count": 1}
    apply_ese_ops(
        [
            {
                "type": "combat_state",
                "combat_active": True,
                "confidence": 0.95,
                "committed": True,
            }
        ],
        ctx,
        persist_changes=False,
    )
    assert ctx["combat_active"] is True


def test_run_extractor_prompt_omits_python_owned_types():
    captured = {}

    def fake_ask(prompt, system="", **kw):
        captured["prompt"] = prompt
        return '{"changes": []}', 0, 0, ""

    run_extractor(
        "Ren listens.",
        '{"Ren Carver": {"status.mood": "guarded"}}',
        fake_ask,
        roster=["Ren Carver"],
        world_roster=["Tollkeep Vane"],
    )
    prompt = captured.get("prompt") or ""
    low = prompt.lower()
    assert "spawn_entity" not in low
    assert "despawn_entity" not in low
    assert "occupancy" not in low
    assert "combat_state only when this beat clearly starts or ends a fight" in low
    assert "time_skip" in low


def test_run_extractor_dynamic_schema_includes_entity_enum():
    captured = {}

    def fake_ask(prompt, system="", **kw):
        captured["schema"] = kw.get("json_schema") or {}
        return '{"changes": []}', 0, 0, ""

    from engine.analyst.schema_context import AnalystSchemaContext

    ctx = AnalystSchemaContext(
        db_state={"Ren Carver": {"status.mood": "guarded"}},
        scene_roster=["Ren Carver"],
    )
    run_extractor(
        "Ren listens.",
        '{"Ren Carver": {"status.mood": "guarded"}}',
        fake_ask,
        roster=["Ren Carver"],
        schema_context=ctx,
        extraction_mode="social",
    )
    schema = captured.get("schema") or {}
    any_of = schema.get("properties", {}).get("changes", {}).get("items", {}).get("anyOf") or []
    attr = next(r for r in any_of if r.get("properties", {}).get("type", {}).get("const") == "attribute")
    assert attr["properties"]["entity"].get("enum") == ["Ren Carver"]


def test_mood_extract_does_not_require_spawn_entity():
    ctx = {
        "scene": "The Gatehouse",
        "characters": [
            {"name": "Jordan Reed", "character_id": "jordan_reed", "state": {}},
            {"name": "Tollkeep Vane", "character_id": "tollkeep_vane", "state": {}},
        ],
        "turn_count": 2,
        "memory_session_id": "1",
        "_dpr_mode": "social",
        "state_manager": type("SM", (), {})(),
    }

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return (
                '{"changes": [{"type": "attribute", "entity": "Tollkeep Vane", '
                '"attribute": "status.condition", "new_value": "watchful", "confidence": 0.85}]}',
                0,
                0,
                "",
            )
        return '{"validations": [{"id": 0, "status": "clean", "reason": "ok"}]}', 0, 0, ""

    out = execute_analyst_pipeline(
        "Narrator: Tollkeep Vane watches from the door.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert out.get("status") == "success"
    assert not any(e.get("type") == "spawn_entity" for e in (out.get("extractions") or []))
    assert len(ctx["characters"]) == 2
