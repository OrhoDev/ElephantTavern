"""NCE future-sight (intent prefetch) and living lore (session mutes)."""

from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

from engine.nce._models import LoreEntry, NceConfig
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


class TestIntentPrefetch(unittest.TestCase):
    def test_extract_tokens_from_intent_json(self):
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
        self.assertIn("ember-salt", blob)
        self.assertIn("ash veil", blob)

    def test_resolve_forced_entry_ids(self):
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
        self.assertIn("ash_veil", ids)
        self.assertNotIn("unrelated", ids)
        self.assertEqual(debug["forced_count"], 1)


class TestIntentForcedNceTurn(unittest.TestCase):
    def setUp(self):
        self.world = "zz_nce_intent_forced"
        self.wdir = _make_world(
            self.world,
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

    def tearDown(self):
        if self.wdir.exists():
            shutil.rmtree(self.wdir)

    def test_forced_activation_without_player_keyword(self):
        engine = NceEngine.load(self.wdir, world_config={"nce": {"scan_depth": 4}})
        ash_ids = [
            e.id for e in engine.entries
            if any("ash veil" in str(k).lower() for k in (e.keys or []))
        ]
        self.assertTrue(ash_ids)
        forced_id = ash_ids[0]

        result = engine.run_turn(
            history=["Player: I stand and wait."],
            scene="Guild hall",
            extras=[],
            forced_entry_ids=[forced_id],
        )
        self.assertEqual(result.debug.get("reason"), "ok")
        self.assertIn(forced_id, result.debug.get("intent_forced") or [])
        titles = [s.get("title", "") for s in result.debug.get("selected") or []]
        self.assertTrue(any("Ash" in t for t in titles), titles)
        hit_types = [s.get("hit_type") for s in result.debug.get("selected") or []]
        self.assertIn("intent", hit_types)


class TestLivingLoreMutes(unittest.TestCase):
    def setUp(self):
        self.world = "zz_nce_living_lore"
        self.wdir = _make_world(
            self.world,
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

    def tearDown(self):
        if self.wdir.exists():
            shutil.rmtree(self.wdir)

    def test_muted_entry_excluded_from_turn(self):
        engine = NceEngine.load(self.wdir, world_config={"nce": {"scan_depth": 4}})
        gate_ids = [e.id for e in engine.entries if "Gate" in (e.title or "")]
        self.assertTrue(gate_ids)
        gate_id = gate_ids[0]

        result = engine.run_turn(
            history=["Player: I approach the Crossing Gate."],
            scene="Road",
            extras=[],
            muted_entry_ids=[gate_id],
        )
        selected_ids = {s.get("entry_id") for s in result.debug.get("selected") or []}
        self.assertNotIn(gate_id, selected_ids)

    def test_resolve_mentions_and_apply_session_mute(self):
        engine = NceEngine.load(self.wdir, world_config={"nce": {}})
        resolved = resolve_lore_mentions(engine, ["Crossing Gate"])
        self.assertTrue(resolved)
        ctx = {"nce_muted_entries": {}}
        applied = apply_lore_mutes(ctx, resolved, turn=3, reason="Gate destroyed")
        self.assertEqual(applied, resolved)
        self.assertIn(resolved[0], muted_entry_ids(ctx))


if __name__ == "__main__":
    unittest.main()
