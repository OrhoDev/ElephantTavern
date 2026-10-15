"""Slash-command behaviours that the live QA gauntlet caught drifting."""

import unittest
from unittest.mock import patch

from engine.chat import handle_command
from engine.context import create_context
from engine.state_manager import StateManager


def _char(name="Maki Zenin", char_id="maki"):
    return {
        "name": name,
        "character_id": char_id,
        "state": {
            "stats": {"hp": 100, "max_hp": 100, "ce": 50, "max_energy": 100},
            "conditions": [],
            "cooldowns": {},
        },
    }


class TestSlashCommands(unittest.TestCase):
    def setUp(self):
        self.sm = StateManager(world_name="standalone")
        self.maki = _char()
        self.context = create_context(
            state_manager=self.sm,
            characters=[self.maki],
            user_character="maki",
            scene="Training hall",
            mode="api",
        )

    def test_help_lists_commands(self):
        events = []
        handle_command("/help", self.context, events)
        self.assertEqual(len(events), 1)
        text = events[0]["text"]
        for cmd in ("/damage", "/inv", "/condition", "/weather", "/chapter"):
            self.assertIn(cmd, text)

    def test_condition_dual_writes_status_and_conditions(self):
        events = []
        handle_command('/condition "Stunned" 2 Maki', self.context, events)
        state = self.maki["state"]
        self.assertEqual(state["status_effects"]["Stunned"], 2)
        self.assertIn("Stunned", state["conditions"])

    def test_condition_does_not_duplicate_existing_condition(self):
        self.maki["state"]["conditions"].append("stunned")
        handle_command('/condition "Stunned" 2 Maki', self.context, [])
        self.assertEqual(self.maki["state"]["conditions"], ["stunned"])

    def test_location_reseeds_roster_locations(self):
        with patch("engine.context.session_persist.seed_session_roster_locations") as mock_seed:
            handle_command("/location Market square", self.context, [])
        self.assertEqual(self.context["scene"], "Market square")
        self.assertEqual(self.maki.get("location", {}).get("current"), "Market square")
        mock_seed.assert_called_once_with(self.context)

    def test_location_commit_runs_occupancy_side_effects(self):
        self.context["systems"] = {"encounters": True}
        self.sm.characters["market_vendor"] = {
            "character_id": "market_vendor",
            "name": "Market Vendor",
            "location": "Market square",
            "state": {"stats": {"hp": 20, "max_hp": 20}},
        }
        with patch("engine.presence.boundary.apply_scene_side_effects") as mock_side:
            mock_side.return_value = {"encounter": {"applied": False, "reason": "test"}}
            handle_command("/location Market square", self.context, [])
        mock_side.assert_called_once()
        call_kw = mock_side.call_args.kwargs
        self.assertEqual(call_kw.get("source"), "slash_location")
        self.assertEqual(call_kw.get("move_info", {}).get("label"), "Market square")

    def test_encounter_reports_when_nobody_is_placed_here(self):
        events = []
        handle_command("/encounter", self.context, events)
        self.assertEqual(len(events), 1)
        self.assertIn("Nobody is invented", events[0]["text"])
        self.assertEqual(len(self.context["characters"]), 1)

    def test_encounter_forces_the_authored_local_into_the_scene(self):
        self.sm.characters["gate_warden"] = {
            "character_id": "gate_warden",
            "name": "Gate Warden",
            "location": "Training hall",
            "state": {"stats": {"hp": 40, "max_hp": 40}},
        }
        events = []
        handle_command("/encounter", self.context, events)
        names = [c["name"] for c in self.context["characters"]]
        self.assertIn("Gate Warden", names)
        self.assertIn("Gate Warden", events[0]["text"])

    def test_remove_quoted_name_with_extra_words(self):
        kim = _char(name="Kim Pine", char_id="kim_pine")
        self.context["characters"].append(kim)
        events = []
        handle_command('/remove Kim "Kim Pine"', self.context, events)
        names = [c["name"] for c in self.context["characters"]]
        self.assertEqual(names, ["Maki Zenin"])
        self.assertTrue(any("Removed Kim Pine" in e.get("text", "") for e in events))

    def test_remove_falls_back_when_ese_does_not_despawn(self):
        events = []
        with patch("engine.memory.policy.is_event_sourced_context", return_value=True):
            with patch(
                "engine.ese_apply.apply_ese_ops",
                return_value={"applied_ops": [{"type": "despawn_entity", "committed": False}]},
            ):
                handle_command('/remove "Maki Zenin"', self.context, events)
        self.assertEqual([c["name"] for c in self.context["characters"]], [])
        self.assertTrue(any("Removed Maki" in e.get("text", "") for e in events))


if __name__ == "__main__":
    unittest.main()
