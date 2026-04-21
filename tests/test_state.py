import unittest
from pathlib import Path
from engine.state_manager import StateManager
import os

class TestStateManager(unittest.TestCase):
    def test_load_default_world(self):
        # jjk is the default world in this repo
        sm = StateManager(world_name="jjk")
        self.assertEqual(sm.world_name, "jjk")
        self.assertIsNotNone(sm.world_rules)
        self.assertIn("physics", sm.world_rules)
        
    def test_character_loading(self):
        sm = StateManager(world_name="jjk")
        # Check if Maki exists in jjk
        maki = sm.get_character("maki")
        self.assertIsNotNone(maki)
        self.assertEqual(maki["name"], "Maki Zenin")
        
    def test_nonexistent_character(self):
        sm = StateManager(world_name="jjk")
        self.assertIsNone(sm.get_character("nonexistent_hero_123"))

if __name__ == "__main__":
    unittest.main()
