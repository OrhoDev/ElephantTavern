import unittest

from engine.context.session_persist import _context_for_persistence
from engine.session_items import (
    explicit_pickup_extraction,
    maybe_mint_player_line_transfer,
    register_session_item,
)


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

    def test_ring_does_not_reuse_spring_latch(self):
        ctx = {
            "turn_count": 3,
            "session_items": [
                {
                    "id": "session-spring-latch",
                    "name": "Spring Latch",
                    "minted_turn": 1,
                    "session_only": True,
                }
            ],
        }
        again = register_session_item(ctx, "spring_latch", turn_number=3)
        self.assertEqual(again.get("id"), "session-spring-latch")
        by_name = register_session_item(ctx, "Spring Latch", turn_number=3)
        self.assertEqual(by_name.get("id"), "session-spring-latch")
        self.assertEqual(len(ctx["session_items"]), 1)
        ring = register_session_item(ctx, "ring", turn_number=3)
        self.assertIsNotNone(ring)
        self.assertNotEqual(ring.get("id"), "session-spring-latch")
        self.assertNotIn("spring", str(ring.get("id")))
        self.assertEqual(len(ctx["session_items"]), 2)

    def test_emergent_display_name_is_title_cased(self):
        ctx = {"turn_count": 7, "systems": {"inventory": True, "inventory_emergent": True}}
        row = register_session_item(ctx, "peanut_butter_sandwich", turn_number=7)
        self.assertEqual(row.get("name"), "Peanut Butter Sandwich")
        self.assertTrue(str(row.get("id", "")).startswith("session-peanut-butter-sandwich"))

    def test_pay_does_not_mint_picked_up_does(self):
        ctx = {
            "turn_count": 2,
            "systems": {"inventory": True, "inventory_emergent": True},
            "characters": [{"name": "Jordan", "is_player": True, "state": {}}],
        }
        self.assertIsNone(maybe_mint_player_line_transfer(ctx, "I pay for the drink."))
        minted = maybe_mint_player_line_transfer(ctx, "I picked up the sweater.")
        self.assertTrue(minted and minted.get("session_minted"))
        inv = ctx["characters"][0]["state"]["inventory"]
        self.assertTrue(any(str(row.get("id") or "").startswith("session-") for row in inv))

    def test_named_pickup_is_an_inventory_gain_and_a_bare_key_is_not(self):
        row = explicit_pickup_extraction(
            "Kaelen picks up the ancient iron key from the floor and slips it into his satchel.",
            ["Kaelen"],
        )
        self.assertEqual(row["attribute"], "inventory.ancient_iron_key")
        self.assertEqual(row["entity"], "Kaelen")
        self.assertTrue(row["new_value"])
        other = explicit_pickup_extraction(
            "Player picks up a heavy iron key from the stone floor.",
            ["Player"],
        )
        self.assertEqual(other["attribute"], "inventory.heavy_iron_key")
        self.assertIsNone(
            explicit_pickup_extraction("Kaelen picks up the key from the floor.", ["Kaelen"])
        )
        self.assertIsNone(explicit_pickup_extraction("I pay for the drink.", ["Kaelen"]))


def test_empty_extract_still_records_a_named_pickup(fresh_db):
    from engine.analyst import execute_analyst_pipeline
    from engine.memory_store import create_entity, get_active_attributes, get_entity_id_by_name

    create_entity("Kaelen", "character", world_id="pickup-world")
    ctx = {
        "memory_session_id": "pickup-empty",
        "characters": [{"name": "Kaelen", "state": {"inventory": []}}],
        "scene": "A dark stone chamber.",
        "world": "pickup-world",
    }

    def _ask(prompt, system, temperature=0.2, max_tokens=512, **kw):
        return '{"changes":[]}', 0, 0, None

    res = execute_analyst_pipeline(
        "Kaelen picks up the ancient iron key from the floor and slips it into his satchel.",
        ctx,
        _ask,
    )
    assert res["status"] == "success"
    eid = get_entity_id_by_name("Kaelen", world_id="pickup-world")
    attrs = get_active_attributes(eid)
    assert any("key" in k and "true" in str(v).lower() for k, v in attrs.items())


if __name__ == "__main__":
    unittest.main()
