"""Session itinerary queue (durable travel plans)."""

from __future__ import annotations

import unittest

from engine.context.session_persist import _context_for_persistence
from engine.location_context import commit_scene_move
from engine.session_itinerary import (
    apply_itinerary_change,
    itinerary_prompt_block,
    set_session_itinerary,
    user_input_references_plan,
)


class SessionItineraryTests(unittest.TestCase):
    def test_set_and_prompt_block(self):
        ctx = {}
        set_session_itinerary(
            ctx,
            [
                {"label": "Hardware store"},
                {"label": "Diner"},
            ],
        )
        block = itinerary_prompt_block(ctx)
        self.assertIn("Hardware store", block)
        self.assertIn("session_itinerary", block)
        self.assertIn("Current/Next", block)

    def test_apply_set_stops_via_ese_shape(self):
        ctx = {}
        change = {
            "type": "itinerary",
            "action": "set_stops",
            "stops": [{"label": "Hardware store"}, {"label": "Diner"}],
            "confidence": 0.9,
        }
        self.assertTrue(apply_itinerary_change(ctx, change))
        rows = ctx.get("session_itinerary") or []
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["status"], "current")

    def test_complete_stop(self):
        ctx = {}
        set_session_itinerary(ctx, [{"id": "hardware_store", "label": "Hardware store"}])
        change = {
            "type": "itinerary",
            "action": "complete_stop",
            "stop_id": "hardware_store",
            "confidence": 0.85,
        }
        self.assertTrue(apply_itinerary_change(ctx, change))
        self.assertEqual((ctx["session_itinerary"][0]["status"]), "done")

    def test_scene_move_does_not_auto_complete_itinerary(self):
        ctx = {"scene": "Second-hand shop", "session_locations": []}
        set_session_itinerary(
            ctx,
            [
                {"label": "Second-hand shop"},
                {"label": "Hardware store"},
            ],
        )
        commit_scene_move(ctx, "Hardware store")
        by_id = {r["id"]: r["status"] for r in ctx["session_itinerary"]}
        self.assertNotEqual(by_id.get("hardware_store"), "done")

    def test_persistence_roundtrip(self):
        ctx = {
            "scene": "Street",
            "turn_count": 3,
            "session_itinerary": [{"id": "diner", "label": "Diner", "status": "pending"}],
        }
        saved = _context_for_persistence(ctx)
        self.assertIn("session_itinerary", saved)
        self.assertEqual(saved["session_itinerary"][0]["label"], "Diner")

    def test_plan_cue_regex(self):
        self.assertTrue(user_input_references_plan("So, are we going to the place we agreed on next?"))
        self.assertFalse(user_input_references_plan("I pick up the sweater."))


if __name__ == "__main__":
    unittest.main()
