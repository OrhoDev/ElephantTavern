import unittest

from engine.context.session_persist import _context_for_persistence
from engine.session_items import maybe_mint_player_line_transfer, register_session_item


class TestSessionItems(unittest.TestCase):
    def test_register_and_persist_round_trip(self):
        ctx = {"turn_count": 5, "systems": {"inventory": True, "inventory_emergent": True}}
        row = register_session_item(ctx, "green_cord_knit_sweater", turn_number=5)
        self.assertIsNotNone(row)
        self.assertTrue(str(row.get("id", "")).startswith("session-"))
        self.assertEqual(row.get("name"), "Green Cord Knit Sweater")
        saved = _context_for_persistence(ctx)
        self.assertIn("session_items", saved)
        self.assertEqual(len(saved["session_items"]), 1)

    def test_emergent_display_name_is_title_cased(self):
        ctx = {"turn_count": 7, "systems": {"inventory": True, "inventory_emergent": True}}
        row = register_session_item(ctx, "peanut_butter_sandwich", turn_number=7)
        self.assertEqual(row.get("name"), "Peanut Butter Sandwich")
        self.assertTrue(str(row.get("id", "")).startswith("session-peanut-butter-sandwich"))

    def test_pay_does_not_mint_picked_up_does(self):
        ctx = {
            "turn_count": 2,
            "systems": {"inventory": True, "inventory_emergent": True},
            "characters": [{"name": "Jack", "is_player": True, "state": {}}],
        }
        self.assertIsNone(maybe_mint_player_line_transfer(ctx, "I pay for the drink."))
        minted = maybe_mint_player_line_transfer(ctx, "I picked up the sweater.")
        self.assertTrue(minted and minted.get("session_minted"))
        inv = ctx["characters"][0]["state"]["inventory"]
        self.assertTrue(any(str(row.get("id") or "").startswith("session-") for row in inv))


if __name__ == "__main__":
    unittest.main()
