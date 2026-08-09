"""spawn_entity / despawn_entity analyst ops and scene roster helpers."""

import unittest
from unittest.mock import patch

from engine.analyst import _normalize_change_item, execute_analyst_pipeline
from engine.context import create_context
from engine.ese_apply import apply_ese_ops
from engine.scene_roster import (
    add_entity_to_active_scene,
    is_entity_in_active_scene,
    remove_entity_from_active_scene,
    resolve_world_entity_key,
)
from engine.state_manager import StateManager


def _scott_char(sm):
    scott = sm.get_character("scott_pilgrim")
    assert scott and isinstance(scott, dict)
    out = dict(scott)
    out.setdefault("character_id", "scott_pilgrim")
    return out


class TestSceneRosterHelpers(unittest.TestCase):
    def setUp(self):
        self.sm = StateManager(world_name="standalone")
        self.scott = _scott_char(self.sm)
        self.context = create_context(
            state_manager=self.sm,
            characters=[self.scott],
            user_character="scott_pilgrim",
            scene="The Wall",
            mode="api",
        )

    def test_resolve_world_entity_key_by_id_and_name(self):
        self.assertEqual(resolve_world_entity_key("ramona_flowers", self.context), "ramona_flowers")
        ramona = self.sm.get_character("ramona_flowers")
        self.assertIsNotNone(ramona)
        self.assertEqual(
            resolve_world_entity_key(str(ramona.get("name")), self.context),
            "ramona_flowers",
        )

    def test_spawn_adds_to_active_roster(self):
        self.assertFalse(is_entity_in_active_scene("ramona_flowers", self.context))
        ok, name = add_entity_to_active_scene("ramona_flowers", self.context)
        self.assertTrue(ok)
        self.assertTrue(name)
        self.assertTrue(is_entity_in_active_scene("ramona_flowers", self.context))
        self.assertEqual(len(self.context["characters"]), 2)

    def test_spawn_idempotent(self):
        add_entity_to_active_scene("ramona_flowers", self.context)
        ok, _ = add_entity_to_active_scene("ramona_flowers", self.context)
        self.assertFalse(ok)
        self.assertEqual(len(self.context["characters"]), 2)

    def test_despawn_removes_npc(self):
        add_entity_to_active_scene("ramona_flowers", self.context)
        ok, name = remove_entity_from_active_scene("ramona_flowers", self.context)
        self.assertTrue(ok)
        self.assertTrue(name)
        self.assertEqual(len(self.context["characters"]), 1)
        self.assertFalse(is_entity_in_active_scene("ramona_flowers", self.context))

    def test_despawn_blocks_player(self):
        ok, _ = remove_entity_from_active_scene("scott_pilgrim", self.context)
        self.assertFalse(ok)
        self.assertEqual(len(self.context["characters"]), 1)


class TestSpawnEseApply(unittest.TestCase):
    def setUp(self):
        self.sm = StateManager(world_name="standalone")
        self.scott = _scott_char(self.sm)
        self.context = create_context(
            state_manager=self.sm,
            characters=[self.scott],
            user_character="scott_pilgrim",
            scene="The Wall",
            mode="api",
        )
        self.context["turn_count"] = 2

    @patch("engine.ese_apply.log_event")
    @patch("engine.memory_store.push_state_to_db")
    def test_apply_spawn_entity(self, mock_push, mock_log):
        changes = [
            {
                "type": "spawn_entity",
                "entity_id": "ramona_flowers",
                "confidence": 0.9,
                "committed": True,
            }
        ]
        out = apply_ese_ops(
            changes,
            self.context,
            session_id=99,
            turn_number=2,
            persist_changes=True,
        )
        self.assertEqual(len(self.context["characters"]), 2)
        self.assertEqual(len(out["applied_ops"]), 1)
        mock_push.assert_called_once()
        spawn_logs = [c for c in mock_log.call_args_list if c.kwargs.get("event_type") == "spawn_entity"]
        self.assertEqual(len(spawn_logs), 1)

    @patch("engine.ese_apply.log_event")
    def test_apply_despawn_entity(self, mock_log):
        add_entity_to_active_scene("ramona_flowers", self.context)
        changes = [
            {
                "type": "despawn_entity",
                "entity_id": "ramona_flowers",
                "confidence": 0.9,
                "committed": True,
            }
        ]
        out = apply_ese_ops(
            changes,
            self.context,
            session_id=99,
            turn_number=2,
            persist_changes=True,
        )
        self.assertEqual(len(self.context["characters"]), 1)
        self.assertEqual(len(out["applied_ops"]), 1)
        despawn_logs = [c for c in mock_log.call_args_list if c.kwargs.get("event_type") == "despawn_entity"]
        self.assertEqual(len(despawn_logs), 1)


def test_normalize_spawn_entity():
    raw = {"type": "spawn_entity", "entity_id": "ramona_flowers", "confidence": 0.88}
    norm = _normalize_change_item(raw)
    assert norm is not None
    assert norm["type"] == "spawn_entity"
    assert norm["entity_id"] == "ramona_flowers"


def test_analyst_pipeline_spawns_ramona():
    sm = StateManager(world_name="standalone")
    scott = _scott_char(sm)
    ctx = create_context(
        state_manager=sm,
        characters=[scott],
        user_character="scott_pilgrim",
        scene="The Wall",
        mode="api",
    )
    ctx["turn_count"] = 4
    ctx["memory_session_id"] = "spawn-test"

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            assert "WORLD ROSTER" in prompt
            assert "ramona_flowers" in prompt
            return (
                '{"changes": [{"type": "spawn_entity", "entity_id": "ramona_flowers", '
                '"evidence": "Ramona pushes through the door.", "confidence": 0.91}]}',
                0,
                0,
                "ACTIVE",
            )
        return ('{"status": "clean"}', 0, 0, "ACTIVE")

    out = execute_analyst_pipeline(
        "Narrator: Ramona pushes through the door and joins Scott.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert len(ctx["characters"]) == 2
    committed = [e for e in out.get("extractions") or [] if e.get("type") == "spawn_entity"]
    assert committed and committed[0].get("committed") is True
    assert is_entity_in_active_scene("ramona_flowers", ctx)


def test_analyst_pipeline_blocks_player_despawn():
    sm = StateManager(world_name="standalone")
    scott = _scott_char(sm)
    ctx = create_context(
        state_manager=sm,
        characters=[scott],
        user_character="scott_pilgrim",
        scene="The Wall",
        mode="api",
    )
    ctx["turn_count"] = 5

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return (
                '{"changes": [{"type": "despawn_entity", "entity_id": "scott_pilgrim", '
                '"confidence": 0.95}]}',
                0,
                0,
                "ACTIVE",
            )
        return ('{"status": "clean"}', 0, 0, "ACTIVE")

    out = execute_analyst_pipeline(
        "Narrator: Scott walks away.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert len(ctx["characters"]) == 1
    blocked = [e for e in out.get("extractions") or [] if e.get("type") == "despawn_entity"]
    assert blocked and blocked[0].get("flag") == "protected_player"
