"""NCE future-sight (intent prefetch) and living lore (session mutes)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from engine.nce.models import LoreEntry, NceConfig
from engine.nce.engine import NceEngine
from engine.nce.intent_prefetch import extract_intent_retrieval_tokens, resolve_forced_nce_entry_ids
from engine.nce.session_overrides import apply_lore_mutes, muted_entry_ids, resolve_lore_mentions

WORLDS_ROOT = Path(__file__).resolve().parent.parent / "worlds"


def _make_world(world: str, lorebooks: dict | None = None) -> Path:
    wdir = WORLDS_ROOT / world
    if wdir.exists():
        shutil.rmtree(wdir)
    wdir.mkdir(parents=True)
    (wdir / "world.json").write_text(
        json.dumps({"setting": "A test kingdom."}),
        encoding="utf-8",
    )
    lb = wdir / "lorebooks"
    lb.mkdir(exist_ok=True)
    for char_key, payload in (lorebooks or {}).items():
        (lb / f"{char_key}.json").write_text(json.dumps(payload), encoding="utf-8")
    return wdir


def test_extract_tokens_from_intent_json():
    parsed = {
        "Kesh": {
            "action": "Draws a vial of ember-salt to cast Ash Veil",
            "beat": "Warn the player with smoke",
            "target": "Player",
        },
        "environment_event": "Wind rises",
    }
    tokens = extract_intent_retrieval_tokens(parsed)
    blob = " ".join(tokens).lower()
    assert "ember-salt" in blob
    assert "ash veil" in blob


def test_resolve_forced_entry_ids():
    engine = NceEngine(
        Path("."),
        entries=[
            LoreEntry(
                id="ash_veil",
                title="Ash Veil",
                keys=["Ash Veil", "ember-salt"],
                content="Ash-Rite smoke blinds foes.",
            ),
            LoreEntry(
                id="unrelated",
                title="Unrelated",
                keys=["banana"],
                content="Nothing here.",
            ),
        ],
        chunks=[],
        graph={},
        config=NceConfig(),
    )
    ids, debug = resolve_forced_nce_entry_ids(engine, ["Ash Veil", "ember-salt"])
    assert "ash_veil" in ids
    assert "unrelated" not in ids
    assert debug["forced_count"] == 1


@pytest.fixture
def intent_forced_world():
    world = "zz_nce_intent_forced"
    wdir = _make_world(
        world,
        lorebooks={
            "test": {
                "character_key": "test",
                "entries": [
                    {
                        "keys": ["Ash Veil", "ember-salt"],
                        "content": "Ash Veil blinds using ember-salt smoke.",
                        "constant": False,
                    },
                    {
                        "keys": ["banana"],
                        "content": "Unrelated fruit lore.",
                        "constant": False,
                    },
                ],
            },
        },
    )
    yield wdir
    if wdir.exists():
        shutil.rmtree(wdir)


@pytest.fixture
def living_lore_world():
    world = "zz_nce_living_lore"
    wdir = _make_world(
        world,
        lorebooks={
            "test": {
                "character_key": "test",
                "entries": [
                    {
                        "keys": ["Crossing Gate", "gate"],
                        "content": "Guards patrol the Crossing Gate at dawn.",
                        "constant": False,
                    },
                    {
                        "keys": ["crimson blade"],
                        "content": "The blade mentions the King.",
                        "constant": False,
                    },
                ],
            },
        },
    )
    yield wdir
    if wdir.exists():
        shutil.rmtree(wdir)


def test_forced_activation_without_player_keyword(intent_forced_world):
    engine = NceEngine.load(intent_forced_world, world_config={"nce": {"scan_depth": 4}})
    ash_ids = [
        e.id for e in engine.entries
        if any("ash veil" in str(k).lower() for k in (e.keys or []))
    ]
    assert ash_ids
    forced_id = ash_ids[0]

    result = engine.run_turn(
        history=["Player: I stand and wait."],
        scene="Guild hall",
        extras=[],
        forced_entry_ids=[forced_id],
    )
    assert result.debug.get("reason") == "ok"
    assert forced_id in (result.debug.get("intent_forced") or [])
    titles = [s.get("title", "") for s in result.debug.get("selected") or []]
    assert any("Ash" in t for t in titles), titles
    hit_types = [s.get("hit_type") for s in result.debug.get("selected") or []]
    assert "intent" in hit_types


def test_muted_entry_excluded_from_turn(living_lore_world):
    engine = NceEngine.load(living_lore_world, world_config={"nce": {"scan_depth": 4}})
    gate_ids = [e.id for e in engine.entries if "Gate" in (e.title or "")]
    assert gate_ids
    gate_id = gate_ids[0]

    result = engine.run_turn(
        history=["Player: I approach the Crossing Gate."],
        scene="Road",
        extras=[],
        muted_entry_ids=[gate_id],
    )
    selected_ids = {s.get("entry_id") for s in result.debug.get("selected") or []}
    assert gate_id not in selected_ids


def test_resolve_mentions_and_apply_session_mute(living_lore_world):
    engine = NceEngine.load(living_lore_world, world_config={"nce": {}})
    resolved = resolve_lore_mentions(engine, ["Crossing Gate"])
    assert resolved
    ctx = {"nce_muted_entries": {}}
    applied = apply_lore_mutes(ctx, resolved, turn=3, reason="Gate destroyed")
    assert applied == resolved
    assert resolved[0] in muted_entry_ids(ctx)
