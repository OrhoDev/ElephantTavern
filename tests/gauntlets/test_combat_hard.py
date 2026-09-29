"""Offline combat coupling gauntlets: referee restore, occupancy, spawn, HP, techniques."""

from __future__ import annotations

import copy
import json
from unittest.mock import patch

import pytest

from engine.analyst import execute_analyst_pipeline
from engine.ese_apply import apply_ese_ops
from engine.memory.identity import ensure_memory_event_id
from engine.scene_roster import is_entity_in_active_scene, remove_entity_from_active_scene
from tests.gauntlets.conftest import (
    ASH_LUNG,
    STUNNED,
    WORLD_ROSTER,
    ashfall_mini_context,
    char_by,
    mira_stunned,
    player_jack,
    present_names,
    rook,
    run_turn,
    wrap_narration,
)

pytestmark = pytest.mark.gauntlet

HARD_RULES = [
    {
        "id": 1,
        "rule_text": "Named fire techniques are forbidden at Second Cup.",
        "trigger_terms_json": None,
        "bucket": "world",
        "bucket_label": "",
    }
]


def _fight_cast(*, with_mira=False):
    kim = copy_kim()
    cast = [player_jack(), kim, rook()]
    if with_mira:
        cast.append(mira_stunned())
    return cast


def copy_kim():
    kim = copy.deepcopy(WORLD_ROSTER["kim_pine"])
    kim["base_techniques"] = []
    kim.setdefault("state", {}).setdefault("stats", {})
    kim["state"]["stats"].update({"energy": 40, "max_energy": 40})
    kim["state"].setdefault("cooldowns", {})
    kim["state"].setdefault("status_effects", {})
    kim["state"].setdefault("conditions", [])
    return kim


def _status_lookup(key):
    kl = str(key or "").strip().lower()
    if kl in ("ash-lung", "ash lung") or ("ash" in kl and "lung" in kl):
        return dict(ASH_LUNG)
    if "stun" in kl:
        return dict(STUNNED)
    return None


async def _dual_charge_invalid(task, *args, **kwargs):
    if task == "referee":
        return (
            "INVALID_RULE\n"
            "RULE: Named fire techniques are forbidden at Second Cup.\n"
            "MESSAGE: Ember Lance is not allowed here.",
            8,
            6,
            "ok",
        )
    if task == "intent":
        payload = {
            "environment": "",
            "actions": [
                {
                    "actor_id": "rook",
                    "action": "fires Ember Lance at Jack",
                    "beat": "a column of fire",
                    "target_id": "jack",
                }
            ],
        }
        return (json.dumps(payload), 12, 8, "ok")
    raise AssertionError(f"narrator must not run after referee INVALID, got {task!r}")


async def _multi_actor_llm(task, *args, **kwargs):
    if task == "intent":
        payload = {
            "environment": "",
            "actions": [
                {
                    "actor_id": "kim_pine",
                    "action": "uses Crushing Fist",
                    "beat": "finisher",
                    "target_id": "jack",
                },
                {
                    "actor_id": "rook",
                    "action": "fires Ember Lance at Jack",
                    "beat": "a column of fire",
                    "target_id": "jack",
                },
                {
                    "actor_id": "mira",
                    "action": "fires Ember Lance at Rook",
                    "beat": "a stunned lunge",
                    "target_id": "rook",
                },
            ],
        }
        return (json.dumps(payload), 12, 8, "ok")
    if task == "referee":
        return ("VALID", 6, 4, "ok")
    if task == "narrator":
        return (
            wrap_narration(
                "Jack fires Ember Lance. Rook's column answers. Kim's invented "
                "Crushing Fist never forms; Mira stays locked in place.",
                mood="combat",
            ),
            40,
            12,
            "ok",
        )
    return ("", 0, 0, "ok")


@pytest.mark.skip(
    reason="Pre-narration referee LLM removed (dpr._should_skip_referee); "
    "hard rules are narrator-enforced. Re-scope as post-combat-math code gate test."
)
def test_dual_charge_referee_invalid_restores_player_and_npc():
    ctx = ashfall_mini_context(
        characters=_fight_cast(),
        npc_intent=True,
        rules_validation=True,
    )
    jack = char_by(ctx, "jack")
    rook_char = char_by(ctx, "rook")
    jack_energy = int(jack["state"]["stats"]["energy"])
    rook_energy = int(rook_char["state"]["stats"]["energy"])
    extras = {}

    with (
        patch(
            "engine.pipeline.turn_referee_intent.collect_hard_rules",
            return_value=HARD_RULES,
        ),
        patch(
            "engine.pipeline.turn_referee_intent.backfill_uncompiled",
            lambda *_a, **_k: None,
        ),
    ):
        result = run_turn(
            ctx,
            "/use Ember Lance",
            side_effect=_dual_charge_invalid,
            extras=extras,
        )

    assert result.get("blocked") is True
    assert result.get("reason") == "rule_violation"
    jack = char_by(ctx, "jack")
    rook_char = char_by(ctx, "rook")
    assert int(jack["state"]["stats"]["energy"]) == jack_energy
    assert int(rook_char["state"]["stats"]["energy"]) == rook_energy
    assert not (jack["state"].get("cooldowns") or {})
    assert not (rook_char["state"].get("cooldowns") or {})
    mock_ask = extras["mock_ask"]
    tasks = [c.args[0] for c in mock_ask.await_args_list if c.args]
    assert "referee" in tasks
    assert "intent" in tasks
    assert "narrator" not in tasks
    mock_ask.assert_awaited()


def test_occupancy_blocked_in_combat_then_retries_on_next_turn():
    ctx = ashfall_mini_context(
        characters=[player_jack(), copy.deepcopy(WORLD_ROSTER["kim_pine"])],
    )
    ctx["combat_active"] = True
    first = run_turn(
        ctx,
        "*I run to the Gatehouse.*",
        wrap_narration("You run to the Gatehouse, still fighting.", mood="combat"),
    )
    assert "error" not in first
    names = present_names(ctx)
    assert "Cafe Clerk" not in names
    assert "Kim Pine" in names
    assert "Tollkeep Vane" not in names
    assert ctx.get("_encounter_last_location") in (None, "")
    assert "Tollkeep Vane" not in (ctx.get("_turn_allowed_spawns") or [])
    diag = first.get("diagnostics") or {}
    enc = diag.get("encounter") or {}
    assert enc.get("applied") is False
    assert enc.get("reason") in {"combat_active", "dpr_combat"}
    assert ctx["scene"] == "The Gatehouse"

    ctx["combat_active"] = False
    second = run_turn(ctx, "I look around.", wrap_narration("The gatehouse is quiet."))
    assert "error" not in second
    assert "Tollkeep Vane" in present_names(ctx)
    retry = (second.get("diagnostics") or {}).get("encounter") or {}
    assert retry.get("applied") is True
    assert "Tollkeep Vane" in (retry.get("names") or [])


def test_arrival_seeds_spawn_allowlist_and_rejects_unscheduled():
    ctx = ashfall_mini_context(
        characters=[player_jack(), copy.deepcopy(WORLD_ROSTER["kim_pine"])],
    )
    result = run_turn(
        ctx,
        "*Kim and I walk to the Gatehouse.*",
        wrap_narration("You reach the Gatehouse. The tollkeep is at the door."),
    )
    assert "error" not in result
    assert ctx["scene"] == "The Gatehouse"
    allowed = [str(t).strip().lower() for t in (ctx.get("_turn_allowed_spawns") or [])]
    assert "tollkeep_vane" in allowed or "tollkeep vane" in allowed
    assert is_entity_in_active_scene("tollkeep_vane", ctx)

    ok, _ = remove_entity_from_active_scene("tollkeep_vane", ctx)
    assert ok
    assert not is_entity_in_active_scene("tollkeep_vane", ctx)
    assert ctx.get("_turn_allowed_spawns")

    ctx["turn_count"] = max(int(ctx.get("turn_count") or 0), 4)
    ensure_memory_event_id(ctx)

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return (
                json.dumps(
                    {
                        "changes": [
                            {
                                "type": "spawn_entity",
                                "entity_id": "tollkeep_vane",
                                "evidence": "Tollkeep Vane is at the door.",
                                "confidence": 0.91,
                            },
                            {
                                "type": "spawn_entity",
                                "entity_id": "clerk",
                                "evidence": "The cafe clerk barges in uninvited.",
                                "confidence": 0.91,
                            },
                        ]
                    }
                ),
                0,
                0,
                "ok",
            )
        return ('{"status": "clean"}', 0, 0, "ok")

    out = execute_analyst_pipeline(
        "Narrator: Tollkeep Vane is at the door. A cafe clerk also appears.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    spawns = [e for e in (out.get("extractions") or []) if e.get("type") == "spawn_entity"]
    by_id = {str(e.get("entity_id") or "").lower(): e for e in spawns}
    vane = by_id.get("tollkeep_vane") or next(
        (e for e in spawns if "vane" in str(e.get("entity_id") or "").lower()),
        None,
    )
    clerk = by_id.get("clerk") or next(
        (e for e in spawns if "clerk" in str(e.get("entity_id") or "").lower()),
        None,
    )
    assert vane is not None and vane.get("committed") is True
    assert clerk is not None and clerk.get("flag") == "spawn_not_scheduled"
    assert is_entity_in_active_scene("tollkeep_vane", ctx)
    assert not is_entity_in_active_scene("clerk", ctx)


def test_hp_authority_analyst_wins_over_ghost_prose_does_not():
    ctx = ashfall_mini_context(
        characters=[player_jack(), rook()],
        analyst=True,
        memory=True,
        encounters=False,
    )
    ensure_memory_event_id(ctx)
    rook_char = char_by(ctx, "rook")
    start_hp = int(rook_char["state"]["stats"]["hp"])

    def _analyst_medium(message, context, ask_fn, **kwargs):
        ops = [
            {
                "type": "vitals_delta",
                "entity": "Rook",
                "impact_severity": "medium",
                "ce_delta": 0,
                "condition_applied": "none",
                "condition_removed": "none",
                "committed": True,
                "confidence": 0.95,
            }
        ]
        ledger = apply_ese_ops(
            ops,
            context,
            persist_changes=False,
            turn_events=kwargs.get("turn_events"),
        )
        return {
            "extractions": ops,
            "ese_ledger": ledger,
            "vitals_applied": ledger.get("vitals_applied") or {},
        }

    with patch("engine.pipeline.execute_analyst_pipeline", side_effect=_analyst_medium):
        first = run_turn(
            ctx,
            "I punch Rook.",
            wrap_narration(
                "The hit lands. [SYS_COMMAND: /damage 20 rook]",
                mood="combat",
            ),
        )

    assert "error" not in first
    rook_char = char_by(ctx, "rook")
    assert int(rook_char["state"]["stats"]["hp"]) == start_hp - 15
    ghosts = (first.get("diagnostics") or {}).get("ghost_fallback_applied") or []
    assert not any("/damage 20" in str(c) for c in ghosts)

    after = int(rook_char["state"]["stats"]["hp"])

    def _analyst_empty(*_a, **_k):
        return {
            "extractions": [],
            "ese_ledger": {"applied_ops": []},
            "vitals_applied": {},
        }

    with patch("engine.pipeline.execute_analyst_pipeline", side_effect=_analyst_empty):
        second = run_turn(
            ctx,
            "I wait.",
            wrap_narration("Rook loses 50 HP and looks wounded, but no command fires."),
        )

    assert "error" not in second
    rook_char = char_by(ctx, "rook")
    assert int(rook_char["state"]["stats"]["hp"]) == after


def test_multi_actor_techniques_charge_catalog_and_abort_invented_and_stunned(monkeypatch):
    monkeypatch.setattr(
        "engine.status_mechanics.lookup_status_entry",
        _status_lookup,
    )
    ctx = ashfall_mini_context(
        characters=_fight_cast(with_mira=True),
        npc_intent=True,
        rules_validation=True,
        techniques=True,
    )
    jack = char_by(ctx, "jack")
    kim = char_by(ctx, "kim_pine")
    rook_char = char_by(ctx, "rook")
    mira = char_by(ctx, "mira")
    kim_energy = int(kim["state"]["stats"]["energy"])
    mira_energy = int(mira["state"]["stats"]["energy"])
    rook_energy = int(rook_char["state"]["stats"]["energy"])
    jack_energy = int(jack["state"]["stats"]["energy"])

    extras = {}
    result = run_turn(
        ctx,
        "/use Ember Lance",
        side_effect=_multi_actor_llm,
        extras=extras,
    )
    assert "error" not in result
    assert result.get("blocked") is not True

    jack = char_by(ctx, "jack")
    kim = char_by(ctx, "kim_pine")
    rook_char = char_by(ctx, "rook")
    mira = char_by(ctx, "mira")
    assert int(jack["state"]["stats"]["energy"]) == jack_energy - 15
    assert int(rook_char["state"]["stats"]["energy"]) == rook_energy - 15
    assert int(kim["state"]["stats"]["energy"]) == kim_energy
    assert int(mira["state"]["stats"]["energy"]) == mira_energy
    assert int((rook_char["state"].get("cooldowns") or {}).get("ember-lance") or 0) == 1
    assert int((jack["state"].get("cooldowns") or {}).get("ember-lance") or 0) == 1
    assert "Ash Lung" in (jack["state"].get("status_effects") or {})
    rejections = (result.get("diagnostics") or {}).get("npc_technique_rejections") or []
    assert any(
        r.get("npc") == "Kim Pine" and r.get("reason") == "unknown_technique"
        for r in rejections
    )
    mira_rej = next(
        (r for r in rejections if "mira" in str(r.get("npc") or "").lower()),
        None,
    )
    assert mira_rej is not None, f"expected Mira status abort, got {rejections!r}"
    parsed = (result.get("diagnostics") or {}).get("npc_decisions_parsed") or {}
    actions = parsed.get("actions") or []
    kim_row = next((a for a in actions if a.get("actor_id") == "kim_pine"), None)
    assert kim_row is not None
    assert "Crushing Fist" not in str(kim_row.get("action") or "")
    tasks = [c.args[0] for c in extras["mock_ask"].await_args_list if c.args]
    assert "intent" in tasks
    assert "narrator" in tasks
