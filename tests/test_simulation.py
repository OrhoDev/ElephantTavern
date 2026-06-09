import unittest
from unittest.mock import AsyncMock, patch

from engine.chat import process_turn
from engine.context import create_context
from engine.state_manager import StateManager


class TestSimulation(unittest.TestCase):
    def setUp(self):
        self.sm = StateManager(world_name="jjk")
        self.maki = self.sm.get_character("maki")
        self.assertIsNotNone(self.maki)
        self.context = create_context(
            state_manager=self.sm,
            characters=[self.maki],
            user_character="maki",
            scene="Testing grounds",
            mode="api",
        )
        # Keep unit tests offline: one narrator call only.
        self.context["systems"] = {
            "rules_validation": False,
            "analyst": False,
            "memory": False,
        }
        if "stats" not in self.maki["state"]:
            self.maki["state"]["stats"] = {
                "hp": 100,
                "energy": 100,
                "max_hp": 100,
                "max_energy": 100,
            }
        if "cooldowns" not in self.maki["state"]:
            self.maki["state"]["cooldowns"] = {}

    @patch("engine.pipeline.llm_ask", new_callable=AsyncMock)
    def test_basic_turn(self, mock_llm_ask):
        mock_llm_ask.return_value = (
            "<narration>Maki swings her spear.</narration><music_mood>combat</music_mood>",
            100,
            20,
            "ok",
        )

        result = process_turn("Maki attacks a target", self.context)

        self.assertIn("Maki swings her spear", result["narration_text"])
        self.assertEqual(result["music_mood"], "combat")
        self.assertEqual(self.context["turn_count"], 1)
        mock_llm_ask.assert_awaited_once()

    @patch("engine.pipeline.llm_ask", new_callable=AsyncMock)
    def test_damage_command(self, mock_llm_ask):
        mock_llm_ask.return_value = (
            "<narration>The target is hit! [SYS_COMMAND: /damage 20 maki]</narration>",
            100,
            20,
            "ok",
        )

        initial_hp = self.maki["state"]["stats"]["hp"]
        result = process_turn("hit me", self.context)

        self.assertEqual(self.maki["state"]["stats"]["hp"], initial_hp - 20)
        impacts = [p["text"] for p in result["panels"] if p["type"] == "impact"]
        self.assertTrue(any("20" in t and "damage" in t.lower() for t in impacts))


if __name__ == "__main__":
    unittest.main()
