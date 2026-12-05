"""Session RAM hygiene: stuck combat_active and ephemeral turn keys."""

from engine.context.session_hygiene import reconcile_simulation_hygiene, scan_simulation_hygiene
from engine.pipeline.dpr import resolve_dpr
from engine.pipeline.turn import TurnContextState


def test_scan_detects_stuck_combat_from_turn_log():
    ctx = {
        "combat_active": True,
        "_dpr_mode": "combat",
        "characters": [{"name": "Ren", "state": {}}],
    }
    turn_log = [
        {
            "turn": 16,
            "user_input": "How much does that membership cost?",
            "narration_text": "Ren rolls her eyes and names a monthly fee.",
        }
    ]
    report = scan_simulation_hygiene(ctx, turn_log=turn_log)
    codes = [i["code"] for i in report["issues"]]
    assert "stuck_combat_active" in codes


def test_reconcile_keeps_manual_combat_and_clears_spawn_allowlist():
    ctx = {
        "combat_active": True,
        "_combat_manual": True,
        "_turn_allowed_spawns": ["matthew patel"],
    }
    turn_log = [
        {
            "turn": 10,
            "user_input": "This is not a fight.",
            "narration_text": "Ren keeps eating.",
        }
    ]
    out = reconcile_simulation_hygiene(ctx, apply=True, turn_log=turn_log)
    assert ctx["combat_active"] is True
    assert ctx.get("_combat_manual") is True
    assert "_turn_allowed_spawns" not in ctx
    codes = [i["code"] for i in out["issues"]]
    assert "stuck_combat_active" not in codes


def test_reconcile_clears_stuck_combat_on_load():
    ctx = {
        "combat_active": True,
        "_dpr_mode": "combat",
        "_combat_technique_turn": True,
        "characters": [{"name": "Ren", "state": {}}],
    }
    turn_log = [
        {
            "turn": 16,
            "user_input": "How much does that membership cost?",
            "narration_text": "Ren rolls her eyes and names a monthly fee.",
        }
    ]
    out = reconcile_simulation_hygiene(ctx, apply=True, turn_log=turn_log)
    assert "cleared_combat_active" in out["fixes_applied"]
    assert ctx["combat_active"] is False
    assert "_combat_technique_turn" not in ctx


def test_next_resolve_dpr_social_after_peaceful_sync():
    ctx = {
        "combat_active": False,
        "_dpr_mode": "social",
        "characters": [{"name": "Ren", "state": {}}],
    }
    tc = TurnContextState(
        user_input="Still talking about rent.",
        context=ctx,
        diagnostics={},
        is_combat=False,
    )
    dpr = resolve_dpr(tc)
    assert dpr["mode"] == "social"
