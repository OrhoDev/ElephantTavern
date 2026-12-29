"""Tests for pragmatic ESE dispatcher."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from engine.context import create_context
from engine.ese_apply import (
    _derive_combat_active,
    apply_ese_ops,
)
from engine.state_manager import StateManager
from engine.vitals_apply import should_skip_ghost_command


def _char(name="Guild Officer Kesh", hp=100):
    return {
        "name": name,
        "character_id": "guild_officer_kesh",
        "state": {
            "stats": {"hp": hp, "max_hp": 100, "ce": 50, "max_energy": 100},
            "conditions": [],
            "cooldowns": {},
        },
    }


@pytest.fixture()
def ese():
    sm = StateManager(world_name="standalone")
    guild_officer_kesh = _char()
    ren = _char("Ren Carver", hp=100)
    ren["character_id"] = "ren"
    context = create_context(
        state_manager=sm,
        characters=[guild_officer_kesh, ren],
        user_character="guild_officer_kesh",
        scene="Training hall",
        mode="api",
    )
    context["turn_count"] = 3
    context["combat_active"] = False
    context.setdefault("systems", {})["inventory_emergent"] = False
    txn_cm = MagicMock()
    txn_cm.__enter__.return_value = MagicMock()
    txn_cm.__exit__.return_value = False
    with patch("engine.ese_apply.memory_transaction", return_value=txn_cm):
        yield SimpleNamespace(sm=sm, guild_officer_kesh=guild_officer_kesh, ren=ren, context=context)


def test_vitals_delta_applied_in_memory(ese):
    changes = [
        {
            "type": "vitals_delta",
            "entity": "Guild Officer Kesh",
            "impact_severity": "medium",
            "ce_delta": 0,
            "condition_applied": "none",
            "condition_removed": "none",
            "committed": True,
            "confidence": 0.9,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes"), patch("engine.ese_apply.log_event") as mock_log:
        out = apply_ese_ops(
            changes,
            ese.context,
            session_id=42,
            turn_number=3,
            persist_changes=True,
            social_mode=False,
        )
    assert 80 <= ese.guild_officer_kesh["state"]["stats"]["hp"] <= 88
    assert "hp" in out["vitals_applied"].get("guild officer kesh", [])
    mock_log.assert_called()
    ledger_call = [c for c in mock_log.call_args_list if c.kwargs.get("event_type") == "ese_ledger"]
    assert len(ledger_call) == 1
    assert len(ledger_call[0].kwargs["extractions"]["ese_ops"]) == 1


def test_attribute_routed_to_bulk_set(ese):
    changes = [
        {
            "type": "attribute",
            "entity": "Ren Carver",
            "attribute": "location.current",
            "new_value": "Workshop",
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 7,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes") as mock_bulk, patch("engine.ese_apply.log_event"):
        apply_ese_ops(
            changes,
            ese.context,
            session_id=42,
            turn_number=3,
            persist_changes=True,
        )
    mock_bulk.assert_called()
    keys = [row["key"] for call in mock_bulk.call_args_list for row in call[0][0]]
    assert "location.current" in keys


def test_player_mood_is_not_applied(ese):
    changes = [
        {
            "type": "attribute",
            "entity": "Guild Officer Kesh",
            "attribute": "status.mood",
            "new_value": "anxious",
            "committed": True,
            "confidence": 0.95,
            "_entity_id": 8,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes") as mock_bulk, patch("engine.ese_apply.log_event"):
        out = apply_ese_ops(
            changes,
            ese.context,
            session_id=42,
            turn_number=3,
            persist_changes=True,
        )
    assert out["applied_ops"] == []
    assert changes[0].get("flag") == "mood_not_stored"
    mock_bulk.assert_not_called()


def test_player_location_move_drags_the_scene(ese):
    def _do_move(ctx, label, **_kwargs):
        ctx["scene"] = label
        for char in ctx.get("characters") or []:
            if isinstance(char, dict):
                char.setdefault("location", {})["current"] = label
        return {"label": label, "previous": "Training hall"}

    changes = [
        {
            "type": "attribute",
            "entity": "Guild Officer Kesh",
            "attribute": "location.current",
            "new_value": "Rooftop",
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 7,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes"), patch("engine.ese_apply.log_event"), patch(
        "engine.location.commit_scene_move", side_effect=_do_move
    ) as mock_move:
        apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    assert ese.context["scene"] == "Rooftop"
    ren = next(c for c in ese.context["characters"] if c.get("name") == "Ren Carver")
    assert (ren.get("location") or {}).get("current") == "Rooftop"
    mock_move.assert_called_once()
    assert mock_move.call_args.kwargs.get("source") == "analyst"


def test_npc_location_move_leaves_the_scene_alone(ese):
    mira_ashford = _char(name="Mira Ashford")
    mira_ashford["character_id"] = "mira_ashford"
    ese.context["characters"].append(mira_ashford)
    changes = [
        {
            "type": "attribute",
            "entity": "Mira Ashford",
            "attribute": "location.current",
            "new_value": "Rooftop",
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 8,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes"), patch("engine.ese_apply.log_event"):
        apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    assert ese.context["scene"] == "Training hall"
    assert (mira_ashford.get("location") or {}).get("current") == "Rooftop"


def test_time_skip_noops_when_python_already_applied(ese):
    from engine.analyst import commit_time_skip

    ese.context["chrono"] = {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0}
    first = commit_time_skip(ese.context, 120, source="python_heuristic")
    assert first is not None
    day_after = int(ese.context["chrono"]["day"])
    mins_after = int(ese.context["chrono"]["minutes"])
    changes = [
        {
            "type": "time_skip",
            "minutes_passed": 120,
            "committed": True,
            "confidence": 0.95,
        }
    ]
    with patch("engine.ese_apply.log_event"):
        out = apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    assert out["applied_ops"] == []
    assert changes[0].get("flag") == "already_applied_inline"
    assert ese.context["chrono"]["day"] == day_after
    assert ese.context["chrono"]["minutes"] == mins_after


def test_time_skip_fill_in_lands_clock_when_python_missed(ese):
    ese.context["chrono"] = {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0}
    changes = [
        {
            "type": "time_skip",
            "band": "evening",
            "minutes_passed": 60,
            "target_clock_minutes": 19 * 60,
            "tier": "A",
            "committed": True,
            "confidence": 0.95,
        }
    ]
    with patch("engine.ese_apply.log_event"):
        out = apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    assert len(out["applied_ops"]) == 1
    from engine.chrono_bands import band_for_minutes

    assert band_for_minutes(ese.context["chrono"]["minutes"]) == "Evening"
    assert ese.context.get("_explicit_time_skip_applied")


def test_relation_routed_to_bulk_set_relations(ese):
    changes = [
        {
            "type": "relation",
            "subject": "Guild Officer Kesh",
            "predicate": "hostile_toward",
            "object": "Target",
            "valence": "negative",
            "committed": True,
            "confidence": 0.9,
            "_subject_id": 1,
            "_object_id": 2,
        }
    ]
    with patch("engine.ese_apply.bulk_set_relations") as mock_bulk_rel, patch("engine.ese_apply.log_event"):
        apply_ese_ops(
            changes,
            ese.context,
            session_id=42,
            turn_number=3,
            persist_changes=True,
        )
    mock_bulk_rel.assert_called_once()
    row = mock_bulk_rel.call_args[0][0][0]
    assert row["predicate"] == "hostile_toward"


def test_catalog_item_pickup_lands_in_live_inventory(ese):
    ese.sm.items_catalog = {
        "bone-charm": {"id": "bone-charm", "name": "Bone charm", "stackable": True},
    }
    changes = [
        {
            "type": "attribute",
            "entity": "Guild Officer Kesh",
            "attribute": "inventory.bone_charm",
            "new_value": True,
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 7,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes"), patch("engine.ese_apply.log_event"):
        apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    inv = ese.guild_officer_kesh["state"]["inventory"]
    assert [it["id"] for it in inv] == ["bone-charm"]
    assert changes[0]["committed"]


def test_catalog_item_drop_removes_stack(ese):
    ese.sm.items_catalog = {
        "bone-charm": {"id": "bone-charm", "name": "Bone charm", "stackable": True},
    }
    ese.guild_officer_kesh["state"]["inventory"] = [{"id": "bone-charm", "name": "Bone charm", "qty": 1}]
    changes = [
        {
            "type": "attribute",
            "entity": "Guild Officer Kesh",
            "attribute": "inventory.bone_charm",
            "new_value": False,
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 7,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes"), patch("engine.ese_apply.log_event"):
        apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    assert ese.guild_officer_kesh["state"]["inventory"] == []


def test_unauthored_item_is_dropped_entirely(ese):
    ese.sm.items_catalog = {
        "bone-charm": {"id": "bone-charm", "name": "Bone charm"},
    }
    changes = [
        {
            "type": "attribute",
            "entity": "Guild Officer Kesh",
            "attribute": "inventory.invented_sword",
            "new_value": True,
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 7,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes") as mock_bulk, patch("engine.ese_apply.log_event"):
        apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    assert not changes[0]["committed"]
    assert changes[0]["flag"] == "item_not_material"
    assert (ese.guild_officer_kesh["state"].get("inventory") or []) == []
    mock_bulk.assert_not_called()


def test_empty_catalog_drops_invented_inventory_flag(ese):
    ese.sm.items_catalog = {}
    changes = [
        {
            "type": "attribute",
            "entity": "Guild Officer Kesh",
            "attribute": "inventory.invented_sword",
            "new_value": True,
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 7,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes") as mock_bulk, patch("engine.ese_apply.log_event"):
        apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    assert not changes[0]["committed"]
    assert changes[0]["flag"] == "item_not_material"
    mock_bulk.assert_not_called()


def test_emergent_off_drops_unknown_item(ese):
    ese.context.setdefault("systems", {})["inventory_emergent"] = False
    ese.sm.items_catalog = {}
    changes = [
        {
            "type": "attribute",
            "entity": "Ren Carver",
            "attribute": "inventory.green_sweater",
            "new_value": True,
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 8,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes"), patch("engine.ese_apply.log_event"):
        apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    assert not changes[0]["committed"]


def test_emergent_mints_session_item_on_transfer(ese):
    ese.context.setdefault("systems", {})["inventory_emergent"] = True
    ese.context["_turn_user_input"] = "I buy her a green sweater."
    ese.sm.items_catalog = {}
    changes = [
        {
            "type": "attribute",
            "entity": "Ren Carver",
            "attribute": "inventory.green_sweater",
            "new_value": True,
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 8,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes"), patch("engine.ese_apply.log_event"):
        apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    assert changes[0]["committed"]
    assert ese.context.get("session_items")
    inv = ese.ren["state"].get("inventory") or []
    assert len(inv) == 1
    assert str(inv[0].get("id", "")).startswith("session-")


def test_session_item_removed_on_inventory_false(ese):
    ese.context.setdefault("systems", {})["inventory_emergent"] = True
    ese.context["_turn_user_input"] = "I buy her a green sweater."
    ese.sm.items_catalog = {}
    gain = [
        {
            "type": "attribute",
            "entity": "Ren Carver",
            "attribute": "inventory.green_sweater",
            "new_value": True,
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 8,
        }
    ]
    loss = [
        {
            "type": "attribute",
            "entity": "Ren Carver",
            "attribute": "inventory.green_sweater",
            "new_value": False,
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 8,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes"), patch("engine.ese_apply.log_event"):
        apply_ese_ops(gain, ese.context, session_id=42, turn_number=3)
        assert len(ese.ren["state"].get("inventory") or []) == 1
        apply_ese_ops(loss, ese.context, session_id=42, turn_number=4)
    assert loss[0]["committed"]
    assert (ese.ren["state"].get("inventory") or []) == []


def test_emergent_off_drops_unknown_item_loss(ese):
    ese.context.setdefault("systems", {})["inventory_emergent"] = False
    ese.sm.items_catalog = {}
    changes = [
        {
            "type": "attribute",
            "entity": "Ren Carver",
            "attribute": "inventory.green_sweater",
            "new_value": False,
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 8,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes"), patch("engine.ese_apply.log_event"):
        apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    assert not changes[0]["committed"]


def test_technique_unlock_appends_catalog_move(ese):
    ese.context.setdefault("systems", {})["techniques"] = True
    ese.sm.techniques_catalog = {
        "ember-lance": {"id": "ember-lance", "name": "Ember Lance"},
    }
    changes = [
        {
            "type": "attribute",
            "entity": "Guild Officer Kesh",
            "attribute": "technique.ember-lance.unlock",
            "new_value": True,
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 7,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes"), patch("engine.ese_apply.log_event"):
        apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    unlocked = ese.guild_officer_kesh["state"].get("unlocked_techniques") or []
    assert "ember-lance" in unlocked


def test_unknown_technique_unlock_dropped(ese):
    ese.context.setdefault("systems", {})["techniques"] = True
    ese.sm.techniques_catalog = {}
    changes = [
        {
            "type": "attribute",
            "entity": "Guild Officer Kesh",
            "attribute": "technique.invented-beam.unlock",
            "new_value": True,
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 7,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes"), patch("engine.ese_apply.log_event"):
        apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    assert not changes[0]["committed"]
    assert changes[0]["flag"] == "technique_not_in_catalog"


def test_technique_revoke_removes_unlocked_only(ese):
    ese.context.setdefault("systems", {})["techniques"] = True
    ese.sm.techniques_catalog = {
        "ember-lance": {"id": "ember-lance", "name": "Ember Lance"},
    }
    grant = [
        {
            "type": "attribute",
            "entity": "Guild Officer Kesh",
            "attribute": "technique.ember-lance.unlock",
            "new_value": True,
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 7,
        }
    ]
    revoke = [
        {
            "type": "attribute",
            "entity": "Guild Officer Kesh",
            "attribute": "technique.ember-lance.unlock",
            "new_value": False,
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 7,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes"), patch("engine.ese_apply.log_event"):
        apply_ese_ops(grant, ese.context, session_id=42, turn_number=3)
        apply_ese_ops(revoke, ese.context, session_id=42, turn_number=4)
    assert revoke[0]["committed"]
    assert (ese.guild_officer_kesh["state"].get("unlocked_techniques") or []) == []


def test_technique_revoke_base_loadout_no_op(ese):
    ese.context.setdefault("systems", {})["techniques"] = True
    ese.sm.techniques_catalog = {
        "ember-lance": {"id": "ember-lance", "name": "Ember Lance"},
    }
    ese.guild_officer_kesh["base_techniques"] = ["ember-lance"]
    changes = [
        {
            "type": "attribute",
            "entity": "Guild Officer Kesh",
            "attribute": "technique.ember-lance.unlock",
            "new_value": False,
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 7,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes"), patch("engine.ese_apply.log_event"):
        apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    assert not changes[0]["committed"]
    assert changes[0]["flag"] == "technique_base_loadout"


def test_itinerary_apply_publishes_context(ese):
    changes = [
        {
            "type": "itinerary",
            "action": "set_stops",
            "stops": [{"label": "Hardware store"}, {"label": "Diner"}],
            "committed": True,
            "confidence": 0.9,
        }
    ]
    apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    assert changes[0]["committed"]
    rows = ese.context.get("session_itinerary") or []
    assert len(rows) == 2
    assert rows[0]["label"] == "Hardware store"


def test_unauthored_status_condition_is_dropped(ese):
    changes = [
        {
            "type": "attribute",
            "entity": "Guild Officer Kesh",
            "attribute": "status.condition",
            "new_value": "cursed_by_moonfire",
            "committed": True,
            "confidence": 0.9,
            "_entity_id": 7,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes") as mock_bulk, patch("engine.ese_apply.log_event"):
        apply_ese_ops(changes, ese.context, session_id=42, turn_number=3)
    assert not changes[0]["committed"]
    assert changes[0]["flag"] == "status_not_in_catalog"
    mock_bulk.assert_not_called()


def test_persist_failure_does_not_publish_live_roster(ese):
    changes = [
        {
            "type": "vitals_delta",
            "entity": "Guild Officer Kesh",
            "impact_severity": "medium",
            "ce_delta": 0,
            "condition_applied": "none",
            "condition_removed": "none",
            "committed": True,
            "confidence": 0.9,
        }
    ]
    with patch("engine.ese_apply.persist_applied_ese_ops", side_effect=RuntimeError("txn failed")):
        with pytest.raises(RuntimeError):
            apply_ese_ops(
                changes,
                ese.context,
                session_id=42,
                turn_number=3,
                persist_changes=True,
            )
    assert ese.guild_officer_kesh["state"]["stats"]["hp"] == 100


def test_derive_combat_active_social_banter_off(ese):
    applied = [
        {
            "type": "attribute",
            "entity": "Kesh",
            "attribute": "status.mood",
            "new_value": "calm",
            "committed": True,
        }
    ]
    assert not _derive_combat_active(applied, ese.context, social_mode=True)


def test_derive_combat_active_vitals_damage_on(ese):
    applied = [
        {
            "type": "vitals_delta",
            "entity": "Guild Officer Kesh",
            "impact_severity": "minor",
            "ce_delta": 0,
            "committed": True,
        }
    ]
    assert _derive_combat_active(applied, ese.context, social_mode=False)


def test_secret_discover_publishes_onto_live_context(ese):
    changes = [
        {
            "type": "secret_discover",
            "entity": "Jordan Reed",
            "secret_id": "kitchen",
            "committed": True,
            "confidence": 0.9,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes") as mock_bulk, patch("engine.ese_apply.log_event"):
        out = apply_ese_ops(
            changes,
            ese.context,
            session_id=42,
            turn_number=3,
            persist_changes=True,
        )
    assert [op.get("type") for op in out["applied_ops"]] == ["secret_discover"]
    assert "Jordan Reed" in ((ese.context.get("_secret_discoveries") or {}).get("kitchen", []))
    mock_bulk.assert_not_called()


def test_secret_discover_persist_failure_does_not_publish(ese):
    changes = [
        {
            "type": "secret_discover",
            "entity": "Jordan Reed",
            "secret_id": "kitchen",
            "committed": True,
            "confidence": 0.9,
        }
    ]
    with patch("engine.ese_apply.persist_applied_ese_ops", side_effect=RuntimeError("txn failed")):
        with pytest.raises(RuntimeError):
            apply_ese_ops(
                changes,
                ese.context,
                session_id=42,
                turn_number=3,
                persist_changes=True,
            )
    assert "_secret_discoveries" not in ese.context


def test_lore_invalidate_publishes_mute_onto_live_context(ese):
    changes = [
        {
            "type": "lore_invalidate",
            "entry_ids": ["gate_lore"],
            "reason": "The gate fell",
            "committed": True,
            "confidence": 0.9,
        }
    ]
    with patch("engine.ese_apply.bulk_set_attributes") as mock_bulk, patch("engine.ese_apply.log_event"):
        out = apply_ese_ops(
            changes,
            ese.context,
            session_id=42,
            turn_number=3,
            persist_changes=True,
        )
    assert [op.get("type") for op in out["applied_ops"]] == ["lore_invalidate"]
    assert "gate_lore" in (ese.context.get("nce_muted_entries") or {})
    mock_bulk.assert_not_called()


def test_skip_ghost_helper_when_hp_committed():
    vitals = {"kesh": {"hp"}}
    assert should_skip_ghost_command("/damage 20 guild_officer_kesh", vitals)


def test_deferred_path_applies_python_vitals_before_queue():
    pad = " ".join(["The scene holds."] * 18)
    body = json.dumps(
        {
            "narration": f"The punch connects. {pad}",
            "dialogue": [],
            "music_mood": "combat",
        }
    )
    sm = StateManager(world_name="standalone")
    player = {
        "name": "Jordan Reed",
        "character_id": "jordan",
        "type": "persona",
        "is_player": True,
        "state": {
            "stats": {"hp": 100, "energy": 100, "max_hp": 100, "max_energy": 100},
            "cooldowns": {},
            "conditions": [],
        },
    }
    guild_officer_kesh = _char()
    ctx = create_context(
        state_manager=sm,
        characters=[player, guild_officer_kesh],
        user_character="jordan",
        scene="Training grounds",
        mode="api",
    )
    ctx["systems"] = {
        "rules_validation": False,
        "memory": True,
        "analyst": True,
        "npc_intent": False,
        "techniques": True,
    }
    ctx["memory_session_id"] = "sess_test"

    from engine.pipeline import TurnPipeline

    initial_hp = guild_officer_kesh["state"]["stats"]["hp"]

    async def _run():
        pipeline = TurnPipeline("I punch Kesh.", ctx, defer_analyst=True)
        return await pipeline.run()

    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = (body, 10, 10, "ok")
        result = asyncio.run(_run())
    diag = (result or {}).get("diagnostics") or {}
    payload = diag.get("_deferred_analyst_payload") or {}
    assert "message" in payload
    assert "pending_ghost_commands" not in payload
    assert guild_officer_kesh["state"]["stats"]["hp"] == initial_hp
    assert not (diag.get("python_vitals") or {}).get("applied")
    assert "ghost_fallback_applied" not in diag


def test_combat_flag_entity_is_the_session_concept_not_the_scene():
    from engine.ese.work import _resolve_session_entity_id

    calls = {}

    def _get(name, *, world_id, conn=None):
        calls["get"] = name
        return None

    def _create(name, entity_type, is_player=False, *, world_id, conn=None):
        calls["create"] = (name, entity_type)
        return 44

    with patch("engine.ese.work.get_entity_id_by_name", side_effect=_get), patch(
        "engine.ese.work.create_entity", side_effect=_create
    ), patch("engine.ese.work.world_id_from_context", return_value="mira_ashford"):
        eid = _resolve_session_entity_id({"scene": "Cinder Chapel"}, session_id=98034761)
    assert eid == 44
    assert calls["get"] == "session:98034761"
    assert calls["create"] == ("session:98034761", "concept")


def test_lore_invalidate_validate_does_not_mute_until_apply():
    from pathlib import Path

    from engine.analyst.validate_ops import ValidateCtx, dispatch_validate
    from engine.nce.engine import NceEngine
    from engine.nce.models import LoreEntry, NceConfig

    nce = NceEngine(
        Path("."),
        entries=[
            LoreEntry(
                id="gate_lore",
                title="Crossing Gate",
                keys=["gate"],
                content="Guards patrol at dawn.",
            )
        ],
        chunks=[],
        graph={},
        config=NceConfig(),
    )
    ctx = {
        "state_manager": type("SM", (), {"nce": nce, "world_name": "standalone"})(),
        "characters": [{"name": "Jordan Reed"}],
        "turn_count": 2,
        "nce_muted_entries": {},
    }
    ext = {
        "type": "lore_invalidate",
        "entry_ids": ["gate_lore"],
        "reason": "The gate fell",
        "confidence": 0.9,
    }
    dispatch_validate(
        ValidateCtx(
            ext=ext,
            idx=0,
            results=[],
            context=ctx,
            persist_changes=False,
            dm_firewall=None,
            world_id="standalone",
            agenda_allowlist=set(),
            char_entities={9: "Jordan Reed"},
            session_id=7,
            turn_number=2,
            turn_witnesses=["Jordan Reed"],
            validation_status_for=lambda _idx, _ext: "clean",
            message="The gate is gone.",
            target_entities={9: "Jordan Reed"},
            db_state={},
            place_names=set(),
            resolve_offcast_arrival_location=lambda *_a, **_k: None,
        ),
        "lore_invalidate",
    )
    assert ext.get("committed") is True
    assert ctx["nce_muted_entries"] == {}

    out = apply_ese_ops([ext], ctx, persist_changes=False, turn_number=2)
    assert [op.get("type") for op in out["applied_ops"]] == ["lore_invalidate"]
    assert "gate_lore" in ctx["nce_muted_entries"]


def test_complete_agenda_off_allowlist_does_not_complete(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)

    from engine.agenda_manager import (
        get_session_agendas,
        hydrate_session_agendas,
        preview_completable_agenda_goal,
        seed_entity_agendas,
    )
    from engine.memory.identity import ensure_memory_event_id
    from engine.memory_store import create_entity, ensure_schema

    ensure_schema()
    eid = create_entity("Hero", "character", world_id="off_world")
    seed_entity_agendas(
        eid,
        [{"goal": "Win the duel", "priority": 5, "agenda_key": "win_duel"}],
    )
    context = {
        "world": "off_world",
        "memory_session_id": "off-agenda-1",
        "turn_count": 3,
        "characters": [{"name": "Watcher"}],
        "combat_active": False,
    }
    sid = int(ensure_memory_event_id(context))
    hydrate_session_agendas(sid, "off_world")
    assert preview_completable_agenda_goal(sid, eid, "win_duel", world_id="off_world")

    change = {
        "type": "complete_agenda",
        "entity": "Hero",
        "agenda_key": "win_duel",
        "confidence": 0.9,
        "committed": True,
        "_entity_id": eid,
    }
    out = apply_ese_ops(
        [change],
        context,
        session_id=sid,
        turn_number=3,
        persist_changes=True,
        turn_witnesses=["Watcher"],
    )
    assert out["applied_ops"] == []
    assert change.get("committed") is False
    assert change.get("flag") == "unknown_agenda_key"
    assert "_milestone_content" not in change
    rows = get_session_agendas(sid, "off_world", include_done=True)
    assert rows[0]["status"] == "active"
