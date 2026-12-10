"""Tests for pragmatic ESE dispatcher."""

import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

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
        "character_id": "maki",
        "state": {
            "stats": {"hp": hp, "max_hp": 100, "ce": 50, "max_energy": 100},
            "conditions": [],
            "cooldowns": {},
        },
    }


class TestApplyEseOps(unittest.TestCase):
    def setUp(self):
        self.sm = StateManager(world_name="standalone")
        self.maki = _char()
        self.kim = _char("Ren Carver", hp=100)
        self.kim["character_id"] = "kim"
        self.context = create_context(
            state_manager=self.sm,
            characters=[self.maki, self.kim],
            user_character="maki",
            scene="Training hall",
            mode="api",
        )
        self.context["turn_count"] = 3
        self.context["combat_active"] = False
        self.context.setdefault("systems", {})["inventory_emergent"] = False
        txn_cm = MagicMock()
        txn_cm.__enter__.return_value = MagicMock()
        txn_cm.__exit__.return_value = False
        self._txn_patch = patch("engine.ese_apply.memory_transaction", return_value=txn_cm)
        self._txn_patch.start()
        self.addCleanup(self._txn_patch.stop)

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_vitals_delta_applied_in_memory(self, mock_bulk, mock_log):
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
        out = apply_ese_ops(
            changes,
            self.context,
            session_id=42,
            turn_number=3,
            persist_changes=True,
            social_mode=False,
        )
        self.assertEqual(self.maki["state"]["stats"]["hp"], 85)
        self.assertIn("hp", out["vitals_applied"].get("guild officer kesh", []))
        mock_log.assert_called()
        ledger_call = [c for c in mock_log.call_args_list if c.kwargs.get("event_type") == "ese_ledger"]
        self.assertEqual(len(ledger_call), 1)
        self.assertEqual(len(ledger_call[0].kwargs["extractions"]["ese_ops"]), 1)

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_attribute_routed_to_bulk_set(self, mock_bulk, mock_log):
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
        apply_ese_ops(
            changes,
            self.context,
            session_id=42,
            turn_number=3,
            persist_changes=True,
        )
        mock_bulk.assert_called()
        keys = [row["key"] for call in mock_bulk.call_args_list for row in call[0][0]]
        self.assertIn("location.current", keys)

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_player_mood_is_not_applied(self, mock_bulk, mock_log):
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
        out = apply_ese_ops(
            changes,
            self.context,
            session_id=42,
            turn_number=3,
            persist_changes=True,
        )
        self.assertEqual(out["applied_ops"], [])
        self.assertEqual(changes[0].get("flag"), "mood_not_stored")
        mock_bulk.assert_not_called()

    @patch("engine.location.commit_scene_move")
    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_player_location_move_drags_the_scene(self, mock_bulk, mock_log, mock_move):
        def _do_move(ctx, label, **_kwargs):
            ctx["scene"] = label
            for char in ctx.get("characters") or []:
                if isinstance(char, dict):
                    char.setdefault("location", {})["current"] = label
            return {"label": label, "previous": "Training hall"}

        mock_move.side_effect = _do_move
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
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertEqual(self.context["scene"], "Rooftop")
        kim = next(c for c in self.context["characters"] if c.get("name") == "Ren Carver")
        self.assertEqual((kim.get("location") or {}).get("current"), "Rooftop")
        mock_move.assert_called_once()
        self.assertEqual(mock_move.call_args.kwargs.get("source"), "analyst")

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_npc_location_move_leaves_the_scene_alone(self, mock_bulk, mock_log):
        gojo = _char(name="Mira Ashford")
        gojo["character_id"] = "gojo"
        self.context["characters"].append(gojo)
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
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertEqual(self.context["scene"], "Training hall")
        self.assertEqual((gojo.get("location") or {}).get("current"), "Rooftop")

    @patch("engine.ese_apply.log_event")
    def test_time_skip_noops_when_python_already_applied(self, mock_log):
        from engine.analyst import commit_time_skip

        self.context["chrono"] = {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0}
        first = commit_time_skip(self.context, 120, source="python_heuristic")
        self.assertIsNotNone(first)
        day_after = int(self.context["chrono"]["day"])
        mins_after = int(self.context["chrono"]["minutes"])
        changes = [
            {
                "type": "time_skip",
                "minutes_passed": 120,
                "committed": True,
                "confidence": 0.95,
            }
        ]
        out = apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertEqual(out["applied_ops"], [])
        self.assertEqual(changes[0].get("flag"), "already_applied_inline")
        self.assertEqual(self.context["chrono"]["day"], day_after)
        self.assertEqual(self.context["chrono"]["minutes"], mins_after)

    @patch("engine.ese_apply.log_event")
    def test_time_skip_fill_in_lands_clock_when_python_missed(self, mock_log):
        self.context["chrono"] = {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0}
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
        out = apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertEqual(len(out["applied_ops"]), 1)
        from engine.chrono_bands import band_for_minutes

        self.assertEqual(band_for_minutes(self.context["chrono"]["minutes"]), "Evening")
        self.assertTrue(self.context.get("_explicit_time_skip_applied"))

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_relations")
    def test_relation_routed_to_bulk_set_relations(self, mock_bulk_rel, mock_log):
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
        apply_ese_ops(
            changes,
            self.context,
            session_id=42,
            turn_number=3,
            persist_changes=True,
        )
        mock_bulk_rel.assert_called_once()
        row = mock_bulk_rel.call_args[0][0][0]
        self.assertEqual(row["predicate"], "hostile_toward")

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_catalog_item_pickup_lands_in_live_inventory(self, mock_bulk, mock_log):
        self.sm.items_catalog = {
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
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        inv = self.maki["state"]["inventory"]
        self.assertEqual([it["id"] for it in inv], ["bone-charm"])
        self.assertTrue(changes[0]["committed"])

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_catalog_item_drop_removes_stack(self, mock_bulk, mock_log):
        self.sm.items_catalog = {
            "bone-charm": {"id": "bone-charm", "name": "Bone charm", "stackable": True},
        }
        self.maki["state"]["inventory"] = [{"id": "bone-charm", "name": "Bone charm", "qty": 1}]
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
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertEqual(self.maki["state"]["inventory"], [])

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_unauthored_item_is_dropped_entirely(self, mock_bulk, mock_log):
        self.sm.items_catalog = {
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
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertFalse(changes[0]["committed"])
        self.assertEqual(changes[0]["flag"], "item_not_material")
        self.assertEqual(self.maki["state"].get("inventory") or [], [])
        mock_bulk.assert_not_called()

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_empty_catalog_drops_invented_inventory_flag(self, mock_bulk, mock_log):
        self.sm.items_catalog = {}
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
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertFalse(changes[0]["committed"])
        self.assertEqual(changes[0]["flag"], "item_not_material")
        mock_bulk.assert_not_called()

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_emergent_off_drops_unknown_item(self, mock_bulk, mock_log):
        self.context.setdefault("systems", {})["inventory_emergent"] = False
        self.sm.items_catalog = {}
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
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertFalse(changes[0]["committed"])

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_emergent_mints_session_item_on_transfer(self, mock_bulk, mock_log):
        self.context.setdefault("systems", {})["inventory_emergent"] = True
        self.context["_turn_user_input"] = "I buy her a green sweater."
        self.sm.items_catalog = {}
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
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertTrue(changes[0]["committed"])
        self.assertTrue(self.context.get("session_items"))
        inv = self.kim["state"].get("inventory") or []
        self.assertEqual(len(inv), 1)
        self.assertTrue(str(inv[0].get("id", "")).startswith("session-"))

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_session_item_removed_on_inventory_false(self, mock_bulk, mock_log):
        self.context.setdefault("systems", {})["inventory_emergent"] = True
        self.context["_turn_user_input"] = "I buy her a green sweater."
        self.sm.items_catalog = {}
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
        apply_ese_ops(gain, self.context, session_id=42, turn_number=3)
        self.assertEqual(len(self.kim["state"].get("inventory") or []), 1)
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
        apply_ese_ops(loss, self.context, session_id=42, turn_number=4)
        self.assertTrue(loss[0]["committed"])
        self.assertEqual(self.kim["state"].get("inventory") or [], [])

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_emergent_off_drops_unknown_item_loss(self, mock_bulk, mock_log):
        self.context.setdefault("systems", {})["inventory_emergent"] = False
        self.sm.items_catalog = {}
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
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertFalse(changes[0]["committed"])

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_technique_unlock_appends_catalog_move(self, mock_bulk, mock_log):
        self.context.setdefault("systems", {})["techniques"] = True
        self.sm.techniques_catalog = {
            "love-overdrive": {"id": "love-overdrive", "name": "Love Overdrive"},
        }
        changes = [
            {
                "type": "attribute",
                "entity": "Guild Officer Kesh",
                "attribute": "technique.love-overdrive.unlock",
                "new_value": True,
                "committed": True,
                "confidence": 0.9,
                "_entity_id": 7,
            }
        ]
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        unlocked = self.maki["state"].get("unlocked_techniques") or []
        self.assertIn("love-overdrive", unlocked)

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_unknown_technique_unlock_dropped(self, mock_bulk, mock_log):
        self.context.setdefault("systems", {})["techniques"] = True
        self.sm.techniques_catalog = {}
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
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertFalse(changes[0]["committed"])
        self.assertEqual(changes[0]["flag"], "technique_not_in_catalog")

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_technique_revoke_removes_unlocked_only(self, mock_bulk, mock_log):
        self.context.setdefault("systems", {})["techniques"] = True
        self.sm.techniques_catalog = {
            "love-overdrive": {"id": "love-overdrive", "name": "Love Overdrive"},
        }
        grant = [
            {
                "type": "attribute",
                "entity": "Guild Officer Kesh",
                "attribute": "technique.love-overdrive.unlock",
                "new_value": True,
                "committed": True,
                "confidence": 0.9,
                "_entity_id": 7,
            }
        ]
        apply_ese_ops(grant, self.context, session_id=42, turn_number=3)
        revoke = [
            {
                "type": "attribute",
                "entity": "Guild Officer Kesh",
                "attribute": "technique.love-overdrive.unlock",
                "new_value": False,
                "committed": True,
                "confidence": 0.9,
                "_entity_id": 7,
            }
        ]
        apply_ese_ops(revoke, self.context, session_id=42, turn_number=4)
        self.assertTrue(revoke[0]["committed"])
        self.assertEqual(self.maki["state"].get("unlocked_techniques") or [], [])

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_technique_revoke_base_loadout_no_op(self, mock_bulk, mock_log):
        self.context.setdefault("systems", {})["techniques"] = True
        self.sm.techniques_catalog = {
            "love-overdrive": {"id": "love-overdrive", "name": "Love Overdrive"},
        }
        self.maki["base_techniques"] = ["love-overdrive"]
        changes = [
            {
                "type": "attribute",
                "entity": "Guild Officer Kesh",
                "attribute": "technique.love-overdrive.unlock",
                "new_value": False,
                "committed": True,
                "confidence": 0.9,
                "_entity_id": 7,
            }
        ]
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertFalse(changes[0]["committed"])
        self.assertEqual(changes[0]["flag"], "technique_base_loadout")

    def test_itinerary_apply_publishes_context(self):
        changes = [
            {
                "type": "itinerary",
                "action": "set_stops",
                "stops": [{"label": "Hardware store"}, {"label": "Diner"}],
                "committed": True,
                "confidence": 0.9,
            }
        ]
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertTrue(changes[0]["committed"])
        rows = self.context.get("session_itinerary") or []
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["label"], "Hardware store")

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_unauthored_status_condition_is_dropped(self, mock_bulk, mock_log):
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
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertFalse(changes[0]["committed"])
        self.assertEqual(changes[0]["flag"], "status_not_in_catalog")
        mock_bulk.assert_not_called()

    @patch("engine.ese_apply.persist_applied_ese_ops", side_effect=RuntimeError("txn failed"))
    def test_persist_failure_does_not_publish_live_roster(self, _mock_persist):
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
        with self.assertRaises(RuntimeError):
            apply_ese_ops(
                changes,
                self.context,
                session_id=42,
                turn_number=3,
                persist_changes=True,
            )
        self.assertEqual(self.maki["state"]["stats"]["hp"], 100)

    def test_derive_combat_active_social_banter_off(self):
        applied = [
            {
                "type": "attribute",
                "entity": "Kesh",
                "attribute": "status.mood",
                "new_value": "calm",
                "committed": True,
            }
        ]
        self.assertFalse(_derive_combat_active(applied, self.context, social_mode=True))

    def test_derive_combat_active_vitals_damage_on(self):
        applied = [
            {
                "type": "vitals_delta",
                "entity": "Guild Officer Kesh",
                "impact_severity": "minor",
                "ce_delta": 0,
                "committed": True,
            }
        ]
        self.assertTrue(_derive_combat_active(applied, self.context, social_mode=False))

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_secret_discover_publishes_onto_live_context(self, mock_bulk, mock_log):
        changes = [
            {
                "type": "secret_discover",
                "entity": "Joh",
                "secret_id": "kitchen",
                "committed": True,
                "confidence": 0.9,
            }
        ]
        out = apply_ese_ops(
            changes,
            self.context,
            session_id=42,
            turn_number=3,
            persist_changes=True,
        )
        self.assertEqual([op.get("type") for op in out["applied_ops"]], ["secret_discover"])
        self.assertIn("Joh", (self.context.get("_secret_discoveries") or {}).get("kitchen", []))
        mock_bulk.assert_not_called()

    @patch("engine.ese_apply.persist_applied_ese_ops", side_effect=RuntimeError("txn failed"))
    def test_secret_discover_persist_failure_does_not_publish(self, _mock_persist):
        changes = [
            {
                "type": "secret_discover",
                "entity": "Joh",
                "secret_id": "kitchen",
                "committed": True,
                "confidence": 0.9,
            }
        ]
        with self.assertRaises(RuntimeError):
            apply_ese_ops(
                changes,
                self.context,
                session_id=42,
                turn_number=3,
                persist_changes=True,
            )
        self.assertNotIn("_secret_discoveries", self.context)

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_lore_invalidate_publishes_mute_onto_live_context(self, mock_bulk, mock_log):
        changes = [
            {
                "type": "lore_invalidate",
                "entry_ids": ["gate_lore"],
                "reason": "The gate fell",
                "committed": True,
                "confidence": 0.9,
            }
        ]
        out = apply_ese_ops(
            changes,
            self.context,
            session_id=42,
            turn_number=3,
            persist_changes=True,
        )
        self.assertEqual([op.get("type") for op in out["applied_ops"]], ["lore_invalidate"])
        self.assertIn("gate_lore", self.context.get("nce_muted_entries") or {})
        mock_bulk.assert_not_called()


class TestGhostDedupeHelpers(unittest.TestCase):
    def test_skip_ghost_helper_when_hp_committed(self):
        vitals = {"maki zenin": {"hp"}}
        self.assertTrue(should_skip_ghost_command("/damage 20 maki", vitals))


class TestDeferredAnalystPythonVitals(unittest.TestCase):
    @patch("engine.pipeline.llm_ask", new_callable=AsyncMock)
    def test_deferred_path_applies_python_vitals_before_queue(self, mock_llm):
        pad = " ".join(["The scene holds."] * 18)
        body = json.dumps(
            {
                "narration": f"The punch connects. {pad}",
                "dialogue": [],
                "music_mood": "combat",
            }
        )
        mock_llm.return_value = (body, 10, 10, "ok")
        sm = StateManager(world_name="standalone")
        player = {
            "name": "Jordan Reed",
            "character_id": "jack",
            "type": "persona",
            "is_player": True,
            "state": {
                "stats": {"hp": 100, "energy": 100, "max_hp": 100, "max_energy": 100},
                "cooldowns": {},
                "conditions": [],
            },
        }
        maki = _char()
        ctx = create_context(
            state_manager=sm,
            characters=[player, maki],
            user_character="jack",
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

        initial_hp = maki["state"]["stats"]["hp"]

        async def _run():
            pipeline = TurnPipeline("I punch Kesh.", ctx, defer_analyst=True)
            return await pipeline.run()

        import asyncio

        result = asyncio.run(_run())
        diag = (result or {}).get("diagnostics") or {}
        payload = diag.get("_deferred_analyst_payload") or {}
        self.assertIn("message", payload)
        self.assertNotIn("pending_ghost_commands", payload)
        self.assertEqual(maki["state"]["stats"]["hp"], initial_hp)
        self.assertFalse((diag.get("python_vitals") or {}).get("applied"))
        self.assertNotIn("ghost_fallback_applied", diag)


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
        eid = _resolve_session_entity_id({"scene": "Lee's Palace"}, session_id=98034761)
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
        "characters": [{"name": "Joh"}],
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
            char_entities={9: "Joh"},
            session_id=7,
            turn_number=2,
            turn_witnesses=["Joh"],
            validation_status_for=lambda _idx, _ext: "clean",
            message="The gate is gone.",
            target_entities={9: "Joh"},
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
