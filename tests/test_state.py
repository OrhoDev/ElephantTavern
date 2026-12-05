"""StateManager world + character loading against a self-owned fixture world."""

import json
import shutil
import unittest
from pathlib import Path

from engine.state_manager import StateManager

WORLDS_ROOT = Path(__file__).resolve().parent.parent / "worlds"
FIXTURE_WORLD = "zz_state_fixture"


class TestStateManager(unittest.TestCase):
    """Owns its world fixture so the suite never depends on mutable user worlds."""

    @classmethod
    def setUpClass(cls):
        cls.wdir = WORLDS_ROOT / FIXTURE_WORLD
        if cls.wdir.exists():
            shutil.rmtree(cls.wdir)
        (cls.wdir / "characters").mkdir(parents=True)
        (cls.wdir / "world.json").write_text(
            json.dumps({
                "setting": "Cursed-energy Tokyo.",
                "physics": "Cursed energy flows from negative emotion.",
            }),
            encoding="utf-8",
        )
        (cls.wdir / "config.json").write_text(json.dumps({"lore": True}), encoding="utf-8")
        (cls.wdir / "characters" / "maki.json").write_text(
            json.dumps({
                "name": "Guild Officer Kesh",
                "personality": "Blunt.",
                "is_override": True,
            }),
            encoding="utf-8",
        )

    @classmethod
    def tearDownClass(cls):
        if cls.wdir.exists():
            shutil.rmtree(cls.wdir)

    def test_load_world_rules_from_world_json(self):
        sm = StateManager(world_name=FIXTURE_WORLD, enable_retriever=False)
        self.assertEqual(sm.world_name, FIXTURE_WORLD)
        self.assertIn("physics", sm.world_rules)
        self.assertIn("setting", sm.world_rules)

    def test_character_loading_from_per_file_storage(self):
        sm = StateManager(world_name=FIXTURE_WORLD, enable_retriever=False)
        maki = sm.get_character("maki")
        self.assertIsNotNone(maki)
        self.assertEqual(maki["name"], "Guild Officer Kesh")

    def test_nonexistent_character(self):
        sm = StateManager(world_name=FIXTURE_WORLD, enable_retriever=False)
        self.assertIsNone(sm.get_character("nonexistent_hero_123"))


if __name__ == "__main__":
    unittest.main()
