"""Tests for pragmatic ESE dispatcher and deferred ghost ordering."""

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from engine.context import create_context
from engine.ese_apply import (
    _derive_combat_active,
    apply_ese_ops,
    apply_ghost_commands_after_analyst,
)
from engine.state_manager import StateManager
from engine.vitals_apply import should_skip_ghost_command


def _char(name="Maki Zenin", hp=100):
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
        self.kim = _char("Kim Pine", hp=100)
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
                "entity": "Maki Zenin",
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
        self.assertIn("hp", out["vitals_applied"].get("maki zenin", []))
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
                "entity": "Kim Pine",
                "attribute": "status.mood",
                "new_value": "annoyed",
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
        self.assertIn("status.mood", keys)
        mood = next(
            row
            for call in mock_bulk.call_args_list
            for row in call[0][0]
            if row["key"] == "status.mood"
        )
        self.assertEqual(mood["value"], "annoyed")

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_player_mood_is_not_applied(self, mock_bulk, mock_log):
        changes = [
            {
                "type": "attribute",
                "entity": "Maki Zenin",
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
        self.assertEqual(changes[0].get("flag"), "player_mood_owned")
        mock_bulk.assert_not_called()

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_player_location_move_drags_the_scene(self, mock_bulk, mock_log):
        changes = [
            {
                "type": "attribute",
                "entity": "Maki Zenin",
                "attribute": "location.current",
                "new_value": "Rooftop",
                "committed": True,
                "confidence": 0.9,
                "_entity_id": 7,
            }
        ]
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertEqual(self.context["scene"], "Rooftop")
        kim = next(c for c in self.context["characters"] if c.get("name") == "Kim Pine")
        self.assertEqual((kim.get("location") or {}).get("current"), "Rooftop")

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_npc_location_move_leaves_the_scene_alone(self, mock_bulk, mock_log):
        gojo = _char(name="Gojo Satoru")
        gojo["character_id"] = "gojo"
        self.context["characters"].append(gojo)
        changes = [
            {
                "type": "attribute",
                "entity": "Gojo Satoru",
                "attribute": "location.current",
                "new_value": "Rooftop",
                "committed": True,
                "confidence": 0.9,
                "_entity_id": 8,
            }
        ]
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertEqual(self.context["scene"], "Training hall")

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
                "minutes_passed": 60,
                "target_clock_minutes": 19 * 60,
                "weekday": "thursday",
                "committed": True,
                "confidence": 0.95,
            }
        ]
        out = apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertEqual(len(out["applied_ops"]), 1)
        self.assertEqual(self.context["chrono"]["minutes"], 19 * 60)
        self.assertTrue(self.context.get("_explicit_time_skip_applied"))

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_relations")
    def test_relation_routed_to_bulk_set_relations(self, mock_bulk_rel, mock_log):
        changes = [
            {
                "type": "relation",
                "subject": "Maki Zenin",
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
                "entity": "Maki Zenin",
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
                "entity": "Maki Zenin",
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
                "entity": "Maki Zenin",
                "attribute": "inventory.invented_sword",
                "new_value": True,
                "committed": True,
                "confidence": 0.9,
                "_entity_id": 7,
            }
        ]
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertFalse(changes[0]["committed"])
        self.assertEqual(changes[0]["flag"], "item_not_in_catalog")
        self.assertEqual(self.maki["state"].get("inventory") or [], [])
        mock_bulk.assert_not_called()

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_empty_catalog_drops_invented_inventory_flag(self, mock_bulk, mock_log):
        self.sm.items_catalog = {}
        changes = [
            {
                "type": "attribute",
                "entity": "Maki Zenin",
                "attribute": "inventory.invented_sword",
                "new_value": True,
                "committed": True,
                "confidence": 0.9,
                "_entity_id": 7,
            }
        ]
        apply_ese_ops(changes, self.context, session_id=42, turn_number=3)
        self.assertFalse(changes[0]["committed"])
        self.assertEqual(changes[0]["flag"], "item_not_in_catalog")
        mock_bulk.assert_not_called()

    @patch("engine.ese_apply.log_event")
    @patch("engine.ese_apply.bulk_set_attributes")
    def test_unauthored_status_condition_is_dropped(self, mock_bulk, mock_log):
        changes = [
            {
                "type": "attribute",
                "entity": "Maki Zenin",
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
                "entity": "Maki Zenin",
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
                "entity": "Maki",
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
                "entity": "Maki Zenin",
                "impact_severity": "minor",
                "ce_delta": 0,
                "committed": True,
            }
        ]
        self.assertTrue(_derive_combat_active(applied, self.context, social_mode=False))


class TestGhostAfterAnalyst(unittest.TestCase):
    def test_skip_ghost_when_analyst_applied_hp(self):
        vitals = {"maki zenin": {"hp"}}
        self.assertTrue(should_skip_ghost_command("/damage 20 maki", vitals))

    def test_apply_ghost_commands_after_analyst_dedupes(self):
        sm = StateManager(world_name="standalone")
        maki = _char()
        ctx = create_context(
            state_manager=sm,
            characters=[maki],
            user_character="maki",
            scene="Training grounds",
            mode="api",
        )
        vitals = {"maki zenin": {"hp"}}
        with patch("engine.chat.handle_command") as mock_cmd:
            applied, _ = apply_ghost_commands_after_analyst(
                ["/damage 20 maki", "/stat ce -5 maki"],
                ctx,
                vitals,
            )
        self.assertEqual(applied, [])
        mock_cmd.assert_not_called()

    def test_heal_ghost_applies_when_analyst_did_not_touch_hp(self):
        sm = StateManager(world_name="standalone")
        maki = _char()
        ctx = create_context(
            state_manager=sm,
            characters=[maki],
            user_character="maki",
            scene="Training grounds",
            mode="api",
        )
        with patch("engine.chat.handle_command") as mock_cmd:
            applied, _ = apply_ghost_commands_after_analyst(
                ["/heal 10 maki", "/spawn ghost"],
                ctx,
                {},
            )
        self.assertEqual(applied, ["/heal 10 maki"])
        mock_cmd.assert_called_once()


class TestDeferredGhostOrdering(unittest.TestCase):
    @patch("engine.pipeline.llm_ask", new_callable=AsyncMock)
    def test_deferred_path_queues_ghost_commands(self, mock_llm):
        mock_llm.return_value = (
            "<narration>Hit! [SYS_COMMAND: /damage 20 maki]</narration>",
            10,
            10,
            "ok",
        )
        sm = StateManager(world_name="standalone")
        maki = _char()
        ctx = create_context(
            state_manager=sm,
            characters=[maki],
            user_character="maki",
            scene="Training grounds",
            mode="api",
        )
        ctx["systems"] = {
            "rules_validation": False,
            "memory": True,
            "analyst": True,
            "npc_intent": False,
        }
        ctx["memory_session_id"] = "sess_test"

        from engine.pipeline import TurnPipeline

        initial_hp = maki["state"]["stats"]["hp"]

        async def _run():
            pipeline = TurnPipeline("attack", ctx, defer_analyst=True)
            return await pipeline.run()

        import asyncio

        result = asyncio.run(_run())
        diag = (result or {}).get("diagnostics") or {}
        payload = diag.get("_deferred_analyst_payload") or {}
        self.assertIn("pending_ghost_commands", payload)
        self.assertTrue(any("/damage" in c for c in payload["pending_ghost_commands"]))
        self.assertEqual(initial_hp, maki["state"]["stats"]["hp"])
        self.assertEqual(diag.get("ghost_fallback_applied"), [])
