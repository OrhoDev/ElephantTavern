import unittest
from unittest.mock import patch, MagicMock
from engine.context import create_context
from engine.state_manager import StateManager
from engine.chat import process_turn

class TestSimulation(unittest.TestCase):
    def setUp(self):
        self.sm = StateManager(world_name="jjk")
        self.maki = self.sm.get_character("maki")
        self.context = create_context(
            state_manager=self.sm,
            characters=[self.maki],
            user_character="maki",
            scene="Testing grounds",
            mode="api"
        )
        # Ensure stats are initialized
        if "stats" not in self.maki["state"]:
            self.maki["state"]["stats"] = {"hp": 100, "energy": 100, "max_hp": 100, "max_energy": 100}
        if "cooldowns" not in self.maki["state"]:
            self.maki["state"]["cooldowns"] = {}

    @patch("engine.engine_groq.ask")
    @patch("engine.engine_groq.validate")
    def test_basic_turn(self, mock_validate, mock_ask):
        # Mock validation to be success
        mock_validate.return_value = ("VALID", 10, 5, "ok", "prompt")
        
        # No NPCs → decision engine skipped. Order: narration LLM, then analyst classifier (skipped path).
        mock_ask.side_effect = [
            ("<narration>Maki swings her spear.</narration><music_mood>combat</music_mood>", 100, 20, "ok"),
            ('{"state_relevant": false, "confidence": 0.92, "categories": []}', 5, 5, "ok"),
        ]
        
        result = process_turn("Maki attacks a target", self.context)
        
        self.assertIn("Maki swings her spear", result["narration_text"])
        self.assertEqual(result["music_mood"], "combat")
        self.assertEqual(self.context["turn_count"], 1)

    @patch("engine.engine_groq.ask")
    @patch("engine.engine_groq.validate")
    def test_damage_command(self, mock_validate, mock_ask):
        mock_validate.return_value = ("VALID", 0, 0, "ok", "prompt")
        # Mock a response that triggers a /damage command
        mock_ask.side_effect = [
            ("<narration>The target is hit! [SYS_COMMAND: /damage 20 maki]</narration>", 100, 20, "ok"),
            ('{"state_relevant": false, "confidence": 0.92, "categories": []}', 5, 5, "ok"),
        ]
        
        initial_hp = self.maki["state"]["stats"]["hp"]
        result = process_turn("hit me", self.context)
        
        self.assertEqual(self.maki["state"]["stats"]["hp"], initial_hp - 20)
        self.assertTrue(any("20 DAMAGE" in p["text"] for p in result["panels"] if p["type"] == "impact"))

if __name__ == "__main__":
    unittest.main()
