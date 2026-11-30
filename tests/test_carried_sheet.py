"""Pocket persists across leave/rejoin. Pools heal over five turns away."""

import unittest

from engine.context import create_context, get_active_character
from engine.god_mode import apply_god_ops
from engine.memory.replay import CHECKPOINT_STATE_KEYS
from engine.presence import add_entity_to_active_scene, remove_entity_from_active_scene
from engine.presence.carried import CARRIED_SHEETS_KEY, RECOVERY_TURNS
from engine.roster_merge import merge_character_roster_from_snapshot
from engine.state_manager import StateManager

PLAYER_ID = "mira_ashford"
SPAWN_ID = "jordan_reed"


def _player(sm):
    player = sm.get_character(PLAYER_ID)
    out = dict(player)
    out.setdefault("character_id", PLAYER_ID)
    return out


def _live(ctx, name):
    return get_active_character(ctx, name)


class TestCarriedSheet(unittest.TestCase):
    def setUp(self):
        self.sm = StateManager(world_name="ashfall_crossing")
        self.ctx = create_context(
            state_manager=self.sm,
            characters=[_player(self.sm)],
            user_character=PLAYER_ID,
            scene="Crossing Gate",
            mode="api",
        )
        self.ctx["turn_count"] = 4
        ok, self.name = add_entity_to_active_scene(SPAWN_ID, self.ctx)
        self.assertTrue(ok)
        row = _live(self.ctx, self.name)
        row["state"]["inventory"] = [{"id": "house_key", "name": "House Key", "qty": 2}]
        row["state"]["stats"]["hp"] = 10
        row["state"]["stats"]["max_hp"] = 100
        row["state"]["cooldowns"] = {"jab": 4}
        row["state"]["status_effects"] = {"bleeding": 3}
        row["state"]["conditions"] = ["winded"]
        row["state"]["unlocked_techniques"] = ["iron_palm"]

    def _depart(self):
        ok, _ = remove_entity_from_active_scene(SPAWN_ID, self.ctx)
        self.assertTrue(ok)

    def _return(self):
        ok, name = add_entity_to_active_scene(SPAWN_ID, self.ctx)
        self.assertTrue(ok)
        return _live(self.ctx, name)

    def test_checkpoint_keeps_the_sheet(self):
        self.assertIn(CARRIED_SHEETS_KEY, CHECKPOINT_STATE_KEYS)

    def test_same_turn_keeps_pocket_and_wounds(self):
        self._depart()
        row = self._return()
        self.assertEqual(row["state"]["inventory"], [{"id": "house_key", "name": "House Key", "qty": 2}])
        self.assertEqual(row["state"]["stats"]["hp"], 10)
        self.assertEqual(row["state"]["cooldowns"], {"jab": 4})
        self.assertEqual(row["state"]["status_effects"], {"bleeding": 3})
        self.assertEqual(row["state"]["conditions"], ["winded"])
        self.assertEqual(row["state"]["unlocked_techniques"], ["iron_palm"])

    def test_partial_recovery_keeps_the_pocket(self):
        self._depart()
        self.ctx["turn_count"] = 4 + 2
        row = self._return()
        self.assertEqual(row["state"]["inventory"][0]["qty"], 2)
        self.assertEqual(row["state"]["stats"]["hp"], 46)
        self.assertEqual(row["state"]["cooldowns"], {"jab": 2})
        self.assertEqual(row["state"]["status_effects"], {"bleeding": 1})
        self.assertEqual(row["state"]["conditions"], ["winded"])
        self.assertEqual(row["state"]["unlocked_techniques"], ["iron_palm"])

    def test_five_turns_recovers_numbers_only(self):
        self._depart()
        self.ctx["turn_count"] = 4 + RECOVERY_TURNS
        row = self._return()
        self.assertEqual(row["state"]["inventory"], [{"id": "house_key", "name": "House Key", "qty": 2}])
        self.assertEqual(row["state"]["stats"]["hp"], 100)
        self.assertEqual(row["state"]["cooldowns"], {})
        self.assertEqual(row["state"]["status_effects"], {})
        self.assertEqual(row["state"]["conditions"], [])
        self.assertEqual(row["state"]["unlocked_techniques"], ["iron_palm"])

    def test_god_mode_overwrites_absent_numbers_and_keeps_pocket(self):
        self._depart()
        result = apply_god_ops(
            self.ctx,
            [{"op": "vitals", "name": self.name, "hp": 4}],
        )
        self.assertEqual(result["errors"], [])
        self.ctx["turn_count"] = 4
        row = self._return()
        self.assertEqual(row["state"]["stats"]["hp"], 4)
        self.assertEqual(row["state"]["inventory"][0]["id"], "house_key")

    def test_merge_publishes_sheets_and_records_a_dropped_body(self):
        row = _live(self.ctx, self.name)
        other = {"name": "Witness", "character_id": "witness", "state": {}}
        live = {
            "turn_count": 3,
            "user_character": "witness",
            "characters": [other, row],
        }
        snap = {"turn_count": 3, "characters": [dict(other)]}
        self.assertTrue(merge_character_roster_from_snapshot(live, snap))
        stored = snap[CARRIED_SHEETS_KEY]
        self.assertTrue(stored)
        self.assertEqual(live[CARRIED_SHEETS_KEY], stored)
        pocket = next(iter(stored.values()))["pocket"]
        self.assertEqual(pocket[0]["id"], "house_key")


if __name__ == "__main__":
    unittest.main()
