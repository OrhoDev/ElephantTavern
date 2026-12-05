"""Slash-command behaviours that the live QA gauntlet caught drifting."""

import unittest
from contextlib import contextmanager
from unittest.mock import patch

from engine.chat import handle_command
from engine.context import create_context
from engine.state_manager import StateManager


@contextmanager
def _god_writes():
    """Keep canon slash tests off saves/engine.db. Live cards still update."""
    def _eid(name, **_kwargs):
        return {"guild officer kesh": 1, "ren carver": 2}.get(str(name).lower(), 3)

    with patch("engine.god_mode.set_attribute") as set_attribute, \
         patch("engine.god_mode.set_relation") as set_relation, \
         patch("engine.god_mode.get_entity_id_by_name", side_effect=_eid), \
         patch("engine.god_mode.create_entity", return_value=9), \
         patch("engine.god_mode.ensure_memory_event_id", return_value=None):
        yield set_attribute, set_relation


def _char(name="Guild Officer Kesh", char_id="maki"):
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
        for cmd in ("/damage", "/inv", "/condition", "/weather", "/chapter", "/pass", "/mood", "/rel", "/place", "/combat"):
            self.assertIn(cmd, text)

    def test_condition_dual_writes_status_and_conditions(self):
        events = []
        handle_command('/condition "Stunned" 2 Kesh', self.context, events)
        state = self.maki["state"]
        self.assertEqual(state["status_effects"]["Stunned"], 2)
        self.assertIn("Stunned", state["conditions"])

    def test_condition_does_not_duplicate_existing_condition(self):
        self.maki["state"]["conditions"].append("stunned")
        handle_command('/condition "Stunned" 2 Kesh', self.context, [])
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
        # Empty authored + empty world pool: force_encounter must not invent cast.
        self.sm.characters = {}
        events = []
        handle_command("/encounter", self.context, events)
        self.assertEqual(len(events), 1)
        text = events[0]["text"]
        self.assertTrue(
            "Nobody is invented" in text or "empty_pool" in text or "Encounter skipped" in text,
            text,
        )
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
        kim = _char(name="Ren Carver", char_id="ren_carver")
        self.context["characters"].append(kim)
        events = []
        handle_command('/remove Ren "Ren Carver"', self.context, events)
        names = [c["name"] for c in self.context["characters"]]
        self.assertEqual(names, ["Guild Officer Kesh"])
        self.assertTrue(any("Removed Ren Carver" in e.get("text", "") for e in events))

    def test_remove_falls_back_when_ese_does_not_despawn(self):
        events = []
        with patch("engine.memory.policy.is_event_sourced_context", return_value=True):
            with patch(
                "engine.ese_apply.apply_ese_ops",
                return_value={"applied_ops": [{"type": "despawn_entity", "committed": False}]},
            ):
                handle_command('/remove "Guild Officer Kesh"', self.context, events)
        self.assertEqual([c["name"] for c in self.context["characters"]], [])
        self.assertTrue(any("Removed Guild Officer Kesh" in e.get("text", "") for e in events))

    def test_mood_command_does_not_store_a_stat(self):
        events = []
        handle_command('/mood "Guild Officer Kesh" Annoyed', self.context, events)
        self.assertNotIn("mood", (self.maki.get("state") or {}).get("status") or {})
        self.assertTrue(any("not stored" in e.get("text", "") for e in events))

    def test_mood_rejects_someone_not_in_scene(self):
        events = []
        with _god_writes() as (set_attribute, _set_relation):
            handle_command('/mood "Nobody" annoyed', self.context, events)
        set_attribute.assert_not_called()
        self.assertNotIn("_canon_override_applied", self.context)
        self.assertIn("not stored", events[0]["text"])

    def test_rel_records_stance_on_the_live_card(self):
        kim = _char(name="Ren Carver", char_id="ren_carver")
        self.context["characters"].append(kim)
        events = []
        with _god_writes() as (_set_attribute, set_relation):
            handle_command(
                '/rel "Guild Officer Kesh" "Ren Carver" trusts shared the stall',
                self.context,
                events,
            )
        args, kwargs = set_relation.call_args
        self.assertEqual(args[0], 1)
        self.assertEqual(args[1], "trusts")
        self.assertEqual(args[2], 2)
        self.assertEqual(kwargs.get("valence"), "neutral")
        self.assertEqual(kwargs.get("memo"), "shared the stall")
        self.assertEqual(kwargs.get("source"), "god")
        self.assertEqual(self.maki["state"]["relationships"]["Ren Carver"], "trusts")
        self.assertTrue(self.context.get("_canon_override_applied"))
        self.assertIn("shared the stall", events[0]["text"])

    def test_place_sets_character_location_without_renaming_the_scene(self):
        kim = _char(name="Ren Carver", char_id="ren_carver")
        self.context["characters"].append(kim)
        events = []
        with _god_writes() as (set_attribute, _set_relation):
            with patch("engine.presence.boundary.commit_scene_with_side_effects") as scene_writer:
                handle_command('/place "Guild Officer Kesh" back room', self.context, events)
                scene_writer.assert_not_called()
        self.assertEqual(self.context["scene"], "Training hall")
        self.assertEqual(self.maki["location"]["current"], "back room")
        self.assertIsNone(kim.get("location"))
        loc_calls = [
            call for call in set_attribute.call_args_list
            if len(call.args) > 2 and call.args[1] == "location.current"
        ]
        self.assertEqual(len(loc_calls), 1)
        self.assertEqual(loc_calls[0].args[2], "back room")
        self.assertTrue(self.context.get("_canon_override_applied"))
        self.assertTrue(any("back room" in e.get("text", "") for e in events))

    def test_combat_on_off_uses_the_god_flag(self):
        events = []
        with _god_writes():
            handle_command("/combat on", self.context, events)
            self.assertTrue(self.context.get("combat_active"))
            self.assertTrue(self.context.get("_combat_manual"))
            handle_command("/combat off", self.context, events)
        self.assertFalse(self.context.get("combat_active"))
        self.assertNotIn("_combat_manual", self.context)
        self.assertTrue(any(e.get("text") == "Combat off." for e in events))

    def test_damage_missing_target_names_them(self):
        events = []
        handle_command('/damage 15 "Gate Rival"', self.context, events)
        self.assertTrue(any("Gate Rival" in e.get("text", "") for e in events))
        self.assertEqual(self.maki["state"]["stats"]["hp"], 100)

    def test_spawn_sets_canon_flag(self):
        self.sm.characters["matthew_patel"] = _char(name="Gate Rival", char_id="matthew_patel")
        events = []
        with patch("engine.memory.policy.is_event_sourced_context", return_value=False):
            handle_command('/spawn "Gate Rival"', self.context, events)
        names = [c["name"] for c in self.context["characters"]]
        self.assertIn("Gate Rival", names)
        self.assertTrue(self.context.get("_canon_override_applied"))
        self.assertIn("gate rival", self.context.get("_turn_allowed_spawns") or [])


if __name__ == "__main__":
    unittest.main()
