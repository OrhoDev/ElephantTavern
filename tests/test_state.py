"""StateManager world + character loading against a self-owned fixture world."""

import json
import shutil
from pathlib import Path

import pytest

from engine.state_manager import StateManager

WORLDS_ROOT = Path(__file__).resolve().parent.parent / "worlds"
FIXTURE_WORLD = "zz_state_fixture"


@pytest.fixture(scope="module")
def fixture_world():
    """Owns its world fixture so the suite never depends on mutable user worlds."""
    wdir = WORLDS_ROOT / FIXTURE_WORLD
    if wdir.exists():
        shutil.rmtree(wdir)
    (wdir / "characters").mkdir(parents=True)
    (wdir / "world.json").write_text(
        json.dumps({
            "setting": "Ashfall Crossing on a dead caldera.",
            "physics": "Ash-rites draw heat from ember-salt.",
        }),
        encoding="utf-8",
    )
    (wdir / "config.json").write_text(json.dumps({"lore": True}), encoding="utf-8")
    (wdir / "characters" / "guild_officer_kesh.json").write_text(
        json.dumps({
            "name": "Guild Officer Kesh",
            "personality": "Blunt.",
            "is_override": True,
        }),
        encoding="utf-8",
    )
    yield wdir
    if wdir.exists():
        shutil.rmtree(wdir)


def test_load_world_rules_from_world_json(fixture_world):
    sm = StateManager(world_name=FIXTURE_WORLD, enable_retriever=False)
    assert sm.world_name == FIXTURE_WORLD
    assert "physics" in sm.world_rules
    assert "setting" in sm.world_rules


def test_character_loading_from_per_file_storage(fixture_world):
    sm = StateManager(world_name=FIXTURE_WORLD, enable_retriever=False)
    guild_officer_kesh = sm.get_character("guild_officer_kesh")
    assert guild_officer_kesh is not None
    assert guild_officer_kesh["name"] == "Guild Officer Kesh"


def test_nonexistent_character(fixture_world):
    sm = StateManager(world_name=FIXTURE_WORLD, enable_retriever=False)
    assert sm.get_character("nonexistent_hero_123") is None
