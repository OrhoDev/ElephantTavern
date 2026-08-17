"""Pipeline ghost fallback respects analyst vitals_applied."""

import unittest
from unittest.mock import AsyncMock, patch

from engine.chat import process_turn
from engine.context import create_context
from engine.state_manager import StateManager


class TestGhostAnalystDedup(unittest.TestCase):
    def setUp(self):
        self.sm = StateManager(world_name="standalone")
        self.maki = {
            "name": "Maki Zenin",
            "character_id": "maki",
            "state": {
                "stats": {"hp": 100, "energy": 100, "max_hp": 100, "max_energy": 100},
                "cooldowns": {},
                "conditions": [],
                "relationships": {},
            },
        }
        self.context = create_context(
            state_manager=self.sm,
            characters=[self.maki],
            user_character="maki",
            scene="Testing grounds",
            mode="api",
        )
        self.context["systems"] = {
            "rules_validation": False,
            "analyst": False,
            "memory": False,
            "npc_intent": False,
        }

    @patch("engine.pipeline.llm_ask", new_callable=AsyncMock)
    def test_ghost_fallback_applies_when_analyst_off(self, mock_llm_ask):
        mock_llm_ask.return_value = (
            "<narration>Hit! [SYS_COMMAND: /damage 20 maki]</narration>",
            100,
            20,
            "ok",
        )
        initial_hp = self.maki["state"]["stats"]["hp"]
        result = process_turn("attack", self.context)
        self.assertEqual(self.maki["state"]["stats"]["hp"], initial_hp - 20)
        diag = result.get("diagnostics") or {}
        self.assertIn("/damage 20 maki", diag.get("ghost_fallback_applied") or [])

    @patch("engine.pipeline.llm_ask", new_callable=AsyncMock)
    def test_invented_scene_update_is_ignored_when_locations_exist(self, mock_llm_ask):
        self.sm.locations = [
            {"id": "testing-grounds", "name": "Testing grounds", "parent": None},
        ]
        mock_llm_ask.return_value = (
            "<narration>They walk on.</narration><scene_update>The Moon Palace</scene_update>",
            100,
            20,
            "ok",
        )
        process_turn("walk north", self.context)
        self.assertEqual(self.context["scene"], "Testing grounds")

    @patch("engine.pipeline.llm_ask", new_callable=AsyncMock)
    def test_authored_scene_update_is_canonicalized(self, mock_llm_ask):
        self.sm.locations = [
            {"id": "testing-grounds", "name": "Testing grounds", "parent": None},
            {"id": "gatehouse", "name": "The Gatehouse", "parent": None},
        ]
        mock_llm_ask.return_value = (
            "<narration>They reach the gate.</narration><scene_update>gatehouse</scene_update>",
            100,
            20,
            "ok",
        )
        process_turn("enter the gatehouse", self.context)
        self.assertEqual(self.context["scene"], "The Gatehouse")


class TestNarratorCannotSummonViaGhost(unittest.TestCase):
    def setUp(self):
        self.sm = StateManager(world_name="ashfall_crossing")
        player = self.sm.get_character("mira_ashford")
        assert player
        self.mira = dict(player)
        self.mira.setdefault("character_id", "mira_ashford")
        self.context = create_context(
            state_manager=self.sm,
            characters=[self.mira],
            user_character="mira_ashford",
            scene="Crossing Gate",
            mode="api",
        )
        self.context["systems"] = {
            "rules_validation": False,
            "analyst": False,
            "memory": False,
            "npc_intent": False,
        }

    @patch("engine.pipeline.llm_ask", new_callable=AsyncMock)
    def test_narrator_spawn_ghost_does_not_change_roster(self, mock_llm_ask):
        mock_llm_ask.return_value = (
            '<narration>Jordan arrives. [SYS_COMMAND: /spawn "Jordan Reed"]</narration>',
            100,
            20,
            "ok",
        )
        result = process_turn("look around", self.context)
        self.assertEqual(len(self.context["characters"]), 1)
        self.assertEqual(self.context["characters"][0]["name"], self.mira.get("name"))
        applied = (result.get("diagnostics") or {}).get("ghost_fallback_applied") or []
        self.assertFalse(any("spawn" in str(c).lower() for c in applied))
