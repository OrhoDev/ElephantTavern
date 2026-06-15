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
