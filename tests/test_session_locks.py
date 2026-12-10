"""Session pins block automatic time/location writers, not slash or commit_scene_move."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from engine.analyst import apply_explicit_time_skip_to_context, commit_clock_set, commit_time_skip
from engine.chat import handle_command
from engine.context import create_context
from engine.ese_apply import apply_ese_ops
from engine.location import commit_scene_move, resolve_turn_scene_move
from engine.session_locks import set_location_locked, set_time_locked
from engine.state_manager import StateManager


def _ctx():
    sm = StateManager(world_name="standalone")
    ctx = create_context(
        state_manager=sm,
        characters=[{
            "name": "Player",
            "character_id": "pc",
            "location": {"current": "Cafe"},
            "state": {"stats": {"hp": 100, "max_hp": 100}, "conditions": []},
        }],
        user_character="pc",
        scene="Cafe",
        mode="api",
    )
    ctx["turn_count"] = 2
    ctx.setdefault("chrono", {})["minutes"] = 600
    ctx.setdefault("chrono", {})["day"] = 1
    ctx.setdefault("session_prefs", {})
    return ctx


class TestSessionLocks(unittest.TestCase):
    def test_narration_skip_blocked_when_time_locked(self):
        ctx = _ctx()
        set_time_locked(ctx, True)
        before = int(ctx["chrono"]["minutes"])
        out = apply_explicit_time_skip_to_context(
            ctx,
            user_input="",
            narration="Two hours later they were still talking.",
        )
        self.assertIsNone(out)
        self.assertEqual(ctx["chrono"]["minutes"], before)

    def test_pass_and_clock_set_work_when_time_locked(self):
        ctx = _ctx()
        set_time_locked(ctx, True)
        before = int(ctx["chrono"]["minutes"])
        info = commit_time_skip(ctx, 60, source="slash_pass")
        self.assertIsNotNone(info)
        self.assertGreater(int(ctx["chrono"]["minutes"]), before)
        ctx["chrono"]["minutes"] = 100
        commit_clock_set(ctx, 720, source="slash_time")
        self.assertEqual(ctx["chrono"]["minutes"], 720)

    def test_ese_time_skip_flagged_when_locked(self):
        ctx = _ctx()
        set_time_locked(ctx, True)
        changes = [{
            "type": "time_skip",
            "minutes_passed": 120,
            "committed": True,
            "confidence": 0.95,
        }]
        with patch("engine.ese_apply.memory_transaction") as txn:
            txn.return_value.__enter__.return_value = None
            txn.return_value.__exit__.return_value = False
            with patch("engine.ese_apply.log_event"):
                apply_ese_ops(changes, ctx, session_id=1, turn_number=2, persist_changes=False)
        self.assertEqual(changes[0].get("flag"), "time_locked")
        self.assertFalse(changes[0].get("committed"))

    def test_travel_language_does_not_move_the_scene(self):
        ctx = _ctx()
        set_location_locked(ctx, True)
        locked = resolve_turn_scene_move(ctx, user_input="We walk to the market.")
        self.assertIsNone(locked["winner"])
        self.assertEqual(ctx["scene"], "Cafe")
        set_location_locked(ctx, False)
        open_line = resolve_turn_scene_move(ctx, user_input="We walk to the market.")
        self.assertIsNone(open_line["winner"])
        self.assertEqual(ctx["scene"], "Cafe")

    def test_commit_scene_move_works_when_location_locked(self):
        ctx = _ctx()
        set_location_locked(ctx, True)
        info = commit_scene_move(ctx, "Market")
        self.assertIsNotNone(info)
        self.assertEqual(ctx["scene"], "Market")

    def test_ese_location_flagged_when_locked(self):
        ctx = _ctx()
        set_location_locked(ctx, True)
        changes = [{
            "type": "attribute",
            "entity": "Player",
            "attribute": "location.current",
            "new_value": "Harbor",
            "committed": True,
            "confidence": 0.9,
        }]
        with patch("engine.ese_apply.get_entity_id_by_name", return_value="pc"):
            with patch("engine.ese_apply.memory_transaction") as txn:
                txn.return_value.__enter__.return_value = None
                txn.return_value.__exit__.return_value = False
                with patch("engine.ese_apply.log_event"):
                    with patch("engine.ese_apply.bulk_set_attributes"):
                        apply_ese_ops(changes, ctx, session_id=1, turn_number=2, persist_changes=False)
        self.assertEqual(changes[0].get("flag"), "location_locked")
        self.assertEqual(ctx["scene"], "Cafe")

    def test_lock_slash_commands(self):
        ctx = _ctx()
        events = []
        handle_command("/lock time", ctx, events)
        self.assertTrue(ctx["session_prefs"]["lock_time"])
        handle_command("/lock", ctx, events)
        self.assertTrue(any("Time pin:" in e.get("text", "") for e in events))
        handle_command("/unlock time", ctx, events)
        self.assertFalse(ctx["session_prefs"]["lock_time"])


class TestPlayPrefsLocks(unittest.TestCase):
    def test_play_prefs_round_trip_fields(self):
        from api.routers.session_prefs import (
            SessionPlayPrefsBody,
            _apply_play_prefs_patch,
            _default_session_prefs,
            _play_prefs_from_context,
        )

        ctx = _ctx()
        ctx["session_prefs"] = _default_session_prefs()
        body = SessionPlayPrefsBody(lock_time=True, lock_location=True)
        _apply_play_prefs_patch(ctx, body)
        prefs = _play_prefs_from_context(ctx)
        self.assertTrue(prefs["lock_time"])
        self.assertTrue(prefs["lock_location"])

    def test_play_prefs_day_mirrors_world_clock(self):
        from api.routers.session_prefs import SessionPlayPrefsBody, _apply_play_prefs_patch
        from engine.memory_store import get_world_time

        ctx = _ctx()
        ctx["chrono"]["minutes"] = 60
        _apply_play_prefs_patch(ctx, SessionPlayPrefsBody(day=5))
        self.assertEqual(ctx["chrono"]["day"], 5)
        self.assertEqual(ctx["chrono"]["minutes"], 60)
        ticks, _ = get_world_time()
        self.assertEqual(ticks, 4 * 1440 + 60)

    def test_advance_chrono_phase_via_play_prefs(self):
        from api.routers.session_prefs import (
            SessionPlayPrefsBody,
            _apply_play_prefs_patch,
        )
        from engine.chrono_bands import band_for_minutes

        ctx = _ctx()
        ctx["chrono"] = {
            "enabled": True,
            "day": 2,
            "minutes": 900,
            "start_weekday": 0,
        }
        _apply_play_prefs_patch(ctx, SessionPlayPrefsBody(advance_chrono_phase=True))
        self.assertEqual(ctx["chrono"]["day"], 2)
        self.assertEqual(band_for_minutes(ctx["chrono"]["minutes"]), "Dusk")
        ctx["chrono"]["minutes"] = 1300
        _apply_play_prefs_patch(ctx, SessionPlayPrefsBody(advance_chrono_phase=True))
        self.assertEqual(ctx["chrono"]["day"], 3)
        self.assertEqual(band_for_minutes(ctx["chrono"]["minutes"]), "Morning")


if __name__ == "__main__":
    unittest.main()
