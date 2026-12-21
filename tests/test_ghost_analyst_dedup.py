"""Narrator must not apply mechanics; Python combat vitals own HP on combat turns."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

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
        "name": "Guild Officer Kesh",
        "character_id": "guild_officer_kesh",
        "state": {
            "stats": {"hp": 100, "energy": 100, "max_hp": 100, "max_energy": 100},
            "cooldowns": {},
            "conditions": [],
            "relationships": {},
        },
    }


def _player():
    return {
        "name": "Jordan Reed",
        "character_id": "jordan",
        "type": "persona",
        "is_player": True,
        "state": {
            "stats": {"hp": 100, "energy": 100, "max_hp": 100, "max_energy": 100},
            "cooldowns": {},
            "conditions": [],
        },
    }


@pytest.fixture()
def ghost_scene():
    sm = StateManager(world_name="standalone")
    guild_officer_kesh = _opponent()
    player = _player()
    context = create_context(
        state_manager=sm,
        characters=[player, guild_officer_kesh],
        user_character="jordan",
        scene="Testing grounds",
        mode="api",
    )
    context["systems"] = {
        "rules_validation": False,
        "analyst": False,
        "memory": False,
        "npc_intent": False,
        "techniques": True,
    }
    return SimpleNamespace(sm=sm, guild_officer_kesh=guild_officer_kesh, player=player, context=context)


def test_sys_command_in_narration_does_not_change_hp(ghost_scene):
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_llm_ask:
        mock_llm_ask.return_value = _narrator_llm(
            "Hit! [SYS_COMMAND: /damage 20 guild_officer_kesh]",
        )
        initial_hp = ghost_scene.guild_officer_kesh["state"]["stats"]["hp"]
        process_turn("I look at Kesh.", ghost_scene.context)
        assert ghost_scene.guild_officer_kesh["state"]["stats"]["hp"] == initial_hp


def test_unnamed_punch_does_not_apply_python_vitals(ghost_scene):
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_llm_ask:
        mock_llm_ask.return_value = _narrator_llm("The punch connects.")
        initial_hp = ghost_scene.guild_officer_kesh["state"]["stats"]["hp"]
        result = process_turn("I punch Kesh in the jaw.", ghost_scene.context)
        assert ghost_scene.guild_officer_kesh["state"]["stats"]["hp"] == initial_hp
        diag = result.get("diagnostics") or {}
        py = diag.get("python_vitals") or {}
        assert "ghost_fallback_applied" not in diag
        assert not py.get("applied")


@pytest.fixture()
def summon_scene():
    sm = StateManager(world_name="ashfall_crossing")
    player = sm.get_character("mira_ashford")
    assert player
    mira = dict(player)
    mira.setdefault("character_id", "mira_ashford")
    context = create_context(
        state_manager=sm,
        characters=[mira],
        user_character="mira_ashford",
        scene="Crossing Gate",
        mode="api",
    )
    context["systems"] = {
        "rules_validation": False,
        "analyst": False,
        "memory": False,
        "npc_intent": False,
        "encounters": False,
    }
    return SimpleNamespace(sm=sm, mira=mira, context=context)


def test_narrator_spawn_sys_command_does_not_change_roster(summon_scene):
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_llm_ask:
        mock_llm_ask.return_value = _narrator_llm(
            'Jordan arrives. [SYS_COMMAND: /spawn "Jordan Reed"]',
        )
        result = process_turn("look around", summon_scene.context)
        assert len(summon_scene.context["characters"]) == 1
        assert summon_scene.context["characters"][0]["name"] == summon_scene.mira.get("name")
        diag = result.get("diagnostics") or {}
        assert "ghost_fallback_applied" not in diag


@pytest.fixture()
def scene_update():
    sm = StateManager(world_name="standalone")
    context = create_context(
        state_manager=sm,
        characters=[_player()],
        user_character="jordan",
        scene="Testing grounds",
        mode="api",
    )
    context["systems"] = {
        "rules_validation": False,
        "analyst": False,
        "memory": False,
        "npc_intent": False,
    }
    return SimpleNamespace(sm=sm, context=context)


def test_named_scene_update_commits_when_locations_exist(scene_update):
    from tests.narrator_stub import stub_narrator_body

    scene_update.sm.locations = [
        {"id": "testing-grounds", "name": "Testing grounds", "parent": None},
    ]
    body = stub_narrator_body("They walk on.", scene_update="The Moon Palace")
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_llm_ask:
        mock_llm_ask.return_value = (body, 100, 20, "ok")
        process_turn("walk north", scene_update.context)
    assert scene_update.context["scene"] == "The Moon Palace"


def test_authored_scene_update_is_canonicalized(scene_update):
    from tests.narrator_stub import stub_narrator_body

    scene_update.sm.locations = [
        {"id": "testing-grounds", "name": "Testing grounds", "parent": None},
        {"id": "gatehouse", "name": "The Gatehouse", "parent": None},
    ]
    body = stub_narrator_body("They reach the gate.", scene_update="gatehouse")
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_llm_ask:
        mock_llm_ask.return_value = (body, 100, 20, "ok")
        process_turn("enter the gatehouse", scene_update.context)
    assert scene_update.context["scene"] == "The Gatehouse"
