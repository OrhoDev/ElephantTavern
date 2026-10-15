"""Narrator must not apply mechanics; Python combat vitals own HP on combat turns."""

import json
import unittest
from unittest.mock import AsyncMock, patch

from engine.chat import process_turn
from engine.context import create_context
from engine.state_manager import StateManager


_NARRATION_PAD = " ".join(["The scene holds."] * 18)


def _narrator_llm(text: str) -> tuple:
    prose = f"{text.strip()} {_NARRATION_PAD}".strip()
    body = json.dumps({"narration": prose, "dialogue": []})
    return (body, 100, 20, "ok")


def _opponent():
    return {
        "name": "Maki Zenin",
        "character_id": "maki",
        "state": {
            "stats": {"hp": 100, "energy": 100, "max_hp": 100, "max_energy": 100},
            "cooldowns": {},
            "conditions": [],
            "relationships": {},
        },
    }


def _player():
    return {
        "name": "Jack Doyle",
        "character_id": "jack",
        "type": "persona",
        "is_player": True,
        "state": {
            "stats": {"hp": 100, "energy": 100, "max_hp": 100, "max_energy": 100},
            "cooldowns": {},
            "conditions": [],
        },
    }


class TestNarratorGhostRetired(unittest.TestCase):
    def setUp(self):
        self.sm = StateManager(world_name="standalone")
        self.maki = _opponent()
        self.player = _player()
        self.context = create_context(
            state_manager=self.sm,
            characters=[self.player, self.maki],
            user_character="jack",
            scene="Testing grounds",
            mode="api",
        )
        self.context["systems"] = {
            "rules_validation": False,
            "analyst": False,
            "memory": False,
            "npc_intent": False,
            "techniques": True,
        }

    @patch("engine.pipeline.llm_ask", new_callable=AsyncMock)
    def test_sys_command_in_narration_does_not_change_hp(self, mock_llm_ask):
        mock_llm_ask.return_value = _narrator_llm(
            "Hit! [SYS_COMMAND: /damage 20 maki]",
        )
        initial_hp = self.maki["state"]["stats"]["hp"]
        process_turn("I swing at Maki.", self.context)
        self.assertEqual(self.maki["state"]["stats"]["hp"], initial_hp)

    @patch("engine.pipeline.llm_ask", new_callable=AsyncMock)
    def test_unnamed_attack_does_not_apply_python_vitals_without_combat_signal(self, mock_llm_ask):
        mock_llm_ask.return_value = _narrator_llm("The punch connects.")
        initial_hp = self.maki["state"]["stats"]["hp"]
        result = process_turn("I punch Maki in the jaw.", self.context)
        self.assertEqual(self.maki["state"]["stats"]["hp"], initial_hp)
        diag = result.get("diagnostics") or {}
        py = diag.get("python_vitals") or {}
        self.assertNotIn("ghost_fallback_applied", diag)
        if py:
            self.assertFalse(py.get("applied"))


class TestNarratorCannotSummonViaGhost(unittest.TestCase):
    def setUp(self):
        self.sm = StateManager(world_name="ashfall_crossing")
        player = self.sm.get_character("mira_ashford")
        assert player
        self.mira = dict(player)
        self.mira.setdefault("character_id", "mira_ashford")
        self.context = create_context(
            state_manager=self.sm,
            characters=[self.mira],
            user_character="mira_ashford",
            scene="Crossing Gate",
            mode="api",
        )
        self.context["systems"] = {
            "rules_validation": False,
            "analyst": False,
            "memory": False,
            "npc_intent": False,
        }

    @patch("engine.pipeline.llm_ask", new_callable=AsyncMock)
    def test_narrator_spawn_sys_command_does_not_change_roster(self, mock_llm_ask):
        mock_llm_ask.return_value = _narrator_llm(
            'Jordan arrives. [SYS_COMMAND: /spawn "Jordan Reed"]',
        )
        result = process_turn("look around", self.context)
        self.assertEqual(len(self.context["characters"]), 1)
        self.assertEqual(self.context["characters"][0]["name"], self.mira.get("name"))
        diag = result.get("diagnostics") or {}
        self.assertNotIn("ghost_fallback_applied", diag)


class TestSceneUpdateCanonicalization(unittest.TestCase):
    def setUp(self):
        self.sm = StateManager(world_name="standalone")
        self.context = create_context(
            state_manager=self.sm,
            characters=[_player()],
            user_character="jack",
            scene="Testing grounds",
            mode="api",
        )
        self.context["systems"] = {
            "rules_validation": False,
            "analyst": False,
            "memory": False,
            "npc_intent": False,
        }

    @patch("engine.pipeline.llm_ask", new_callable=AsyncMock)
    def test_invented_scene_update_is_ignored_when_locations_exist(self, mock_llm_ask):
        self.sm.locations = [
            {"id": "testing-grounds", "name": "Testing grounds", "parent": None},
        ]
        pad = " ".join(["The scene holds."] * 18)
        body = json.dumps(
            {
                "narration": f"They walk on. {pad}",
                "dialogue": [],
                "scene_update": "The Moon Palace",
            }
        )
        mock_llm_ask.return_value = (body, 100, 20, "ok")
        process_turn("walk north", self.context)
        self.assertEqual(self.context["scene"], "Testing grounds")

    @patch("engine.pipeline.llm_ask", new_callable=AsyncMock)
    def test_authored_scene_update_is_canonicalized(self, mock_llm_ask):
        self.sm.locations = [
            {"id": "testing-grounds", "name": "Testing grounds", "parent": None},
            {"id": "gatehouse", "name": "The Gatehouse", "parent": None},
        ]
        pad = " ".join(["The scene holds."] * 18)
        body = json.dumps(
            {
                "narration": f"They reach the gate. {pad}",
                "dialogue": [],
                "scene_update": "gatehouse",
            }
        )
        mock_llm_ask.return_value = (body, 100, 20, "ok")
        process_turn("enter the gatehouse", self.context)
        self.assertEqual(self.context["scene"], "The Gatehouse")
