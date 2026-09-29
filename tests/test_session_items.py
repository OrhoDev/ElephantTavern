import unittest

from engine.context.session_persist import _context_for_persistence
from engine.session_items import register_session_item


class TestSessionItems(unittest.TestCase):
    def test_register_and_persist_round_trip(self):
        ctx = {"turn_count": 5, "systems": {"inventory": True, "inventory_emergent": True}}
        row = register_session_item(ctx, "green_cord_knit_sweater", turn_number=5)
        self.assertIsNotNone(row)
        self.assertTrue(str(row.get("id", "")).startswith("session-"))
        saved = _context_for_persistence(ctx)
        self.assertIn("session_items", saved)
        self.assertEqual(len(saved["session_items"]), 1)


if __name__ == "__main__":
    unittest.main()
