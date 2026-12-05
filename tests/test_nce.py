"""
Unit tests for the Narrative Context Engine (Lane A).

Run: python -m unittest tests.test_nce
"""

from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

from engine.nce.activation import (
    activate,
    build_scan_buffer,
    resolve_inclusion_groups,
)
from engine.nce.compiler import (
    _build_adjacency,
    _chunk_entry,
    compile_world,
)
from engine.nce.engine import NceEngine
from engine.nce.models import LoreEntry, NceConfig


WORLDS_ROOT = Path(__file__).resolve().parent.parent / "worlds"


def _make_world(world: str, world_json: dict | None = None, lorebooks: dict | None = None) -> Path:
    wdir = WORLDS_ROOT / world
    if wdir.exists():
        shutil.rmtree(wdir)
    wdir.mkdir(parents=True)
    if world_json is not None:
        (wdir / "world.json").write_text(json.dumps(world_json), encoding="utf-8")
    lb = wdir / "lorebooks"
    lb.mkdir(exist_ok=True)
    for char_key, payload in (lorebooks or {}).items():
        (lb / f"{char_key}.json").write_text(json.dumps(payload), encoding="utf-8")
    return wdir


class TestCompiler(unittest.TestCase):
    def test_chunk_entry_splits_paragraphs(self):
        e = LoreEntry(
            id="x", title="X", keys=["x"],
            content="paragraph one\n\nparagraph two\n\n\npar three",
        )
        chunks = _chunk_entry(e)
        self.assertEqual([c.text for c in chunks], ["paragraph one", "paragraph two", "par three"])
        self.assertEqual(chunks[0].chunk_id, "x#0")
        self.assertGreater(chunks[0].token_count, 0)

    def test_adjacency_graph_links_co_mention(self):
        e1 = LoreEntry(id="castle", title="Castle", keys=["castle"], content="The king sleeps in the keep.")
        e2 = LoreEntry(id="king", title="King", keys=["king", "ruler"], content="A solitary monarch.")
        nodes = _build_adjacency([e1, e2])
        # Castle mentions "king" → edge from castle to king
        targets = {edge.target_id for edge in nodes["castle"].edges}
        self.assertIn("king", targets)
        # King does not mention castle
        self.assertEqual([edge.target_id for edge in nodes["king"].edges], [])

    def test_compile_world_includes_constants_and_lorebooks(self):
        wdir = _make_world(
            "zz_nce_compile",
            world_json={"setting": "An ancient kingdom of perpetual winter."},
            lorebooks={
                "alex": {
                    "character_key": "alex",
                    "entries": [
                        {
                            "keys": ["sword", "blade"],
                            "content": "A jagged blade gifted by a stranger.",
                            "constant": False,
                            "insertion_order": 110,
                        },
                    ],
                },
            },
        )
        try:
            payload = compile_world(wdir)
            entries = payload["entries"]
            # World setting → constant
            const_entries = [e for e in entries if e.get("constant")]
            self.assertTrue(any("Setting" in e["title"] for e in const_entries))
            # Lorebook entry preserved with keys
            lb_entries = [e for e in entries if e["source"].startswith("lorebook:")]
            self.assertEqual(len(lb_entries), 1)
            self.assertIn("sword", lb_entries[0]["keys"])
            self.assertEqual(lb_entries[0]["insertion_order"], 110)
        finally:
            shutil.rmtree(wdir)

    def test_world_fields_activate_on_names_inside_the_text(self):
        wdir = _make_world(
            "zz_nce_name_keys",
            world_json={
                "setting": "The crossing sits under a gray ash sky.",
                "factions": (
                    "1. Free Company - Mira's train crew.\n"
                    "2. Guild Wardens - keep the gate ledger."
                ),
            },
            lorebooks={
                "notes": {
                    "character_key": "notes",
                    "entries": [
                        {
                            "comment": "Ash Rite",
                            "keys": [],
                            "content": "Travelers leave a pinch of salt.",
                        }
                    ],
                },
            },
        )
        try:
            payload = compile_world(wdir)
            self.assertEqual(payload["format_version"], 2)
            setting = next(e for e in payload["entries"] if e["source"] == "world:setting")
            self.assertTrue(setting["constant"])
            factions = next(e for e in payload["entries"] if e["source"] == "world:factions")
            self.assertFalse(factions["constant"])
            keys = [str(k).lower() for k in factions["keys"]]
            self.assertIn("factions", keys)
            self.assertIn("free company", keys)
            self.assertIn("guild wardens", keys)
            ash = next(e for e in payload["entries"] if e["title"] == "Ash Rite")
            self.assertEqual([str(k).lower() for k in ash["keys"]], ["ash rite"])
            entry = LoreEntry(
                id=factions["id"],
                title=factions["title"],
                keys=factions["keys"],
                content=factions["content"],
                enabled=factions["enabled"],
                constant=factions["constant"],
                insertion_order=factions["insertion_order"],
                group=factions["group"],
                source=factions["source"],
            )
            _, hits = activate([entry], "the free company showed up")
            self.assertEqual([hit.id for hit in hits], [entry.id])
            _, misses = activate([entry], "the truck heater rattled")
            self.assertEqual(misses, [])
        finally:
            shutil.rmtree(wdir)


class TestActivation(unittest.TestCase):
    def test_constants_always_pass(self):
        e = LoreEntry(id="c", title="C", keys=[], content="c", constant=True)
        constants, hits = activate([e], scan_buffer_lower="totally unrelated")
        self.assertEqual(len(constants), 1)
        self.assertEqual(hits, [])

    def test_keyword_gating_misses_when_absent(self):
        e = LoreEntry(id="kw", title="KW", keys=["specific"], content="x")
        _, hits = activate([e], scan_buffer_lower="generic generic generic")
        self.assertEqual(hits, [])

    def test_keyword_gating_hits_substring(self):
        e = LoreEntry(id="kw", title="KW", keys=["blade"], content="x")
        _, hits = activate([e], scan_buffer_lower="he held many blades")
        self.assertEqual(len(hits), 1)

    def test_keyword_whole_word_blocks_substring(self):
        e = LoreEntry(id="kw", title="KW", keys=["king"], content="x")
        _, hits = activate([e], scan_buffer_lower="kingdom of winter", whole_word=True)
        self.assertEqual(hits, [])

    def test_inclusion_group_keeps_highest_order(self):
        a = LoreEntry(id="a", title="A", keys=["a"], content="a", group="state", insertion_order=100)
        b = LoreEntry(id="b", title="B", keys=["b"], content="b", group="state", insertion_order=200)
        c = LoreEntry(id="c", title="C", keys=["c"], content="c", group="", insertion_order=50)
        winners = resolve_inclusion_groups([a, b, c])
        winner_ids = {w.id for w in winners}
        self.assertIn("c", winner_ids)
        self.assertIn("b", winner_ids)
        self.assertNotIn("a", winner_ids)

    def test_scan_buffer_truncates_to_depth(self):
        history = ["one", "two", "three", "four", "five"]
        buf = build_scan_buffer(history, scan_depth=2, scene="scene")
        self.assertNotIn("one", buf)
        self.assertNotIn("two", buf)
        self.assertIn("four", buf)
        self.assertIn("five", buf)
        self.assertIn("scene", buf)


class TestEngineEndToEnd(unittest.TestCase):
    def setUp(self):
        self.world = "zz_nce_engine"
        self.wdir = _make_world(
            self.world,
            world_json={
                "setting": "An ancient kingdom of perpetual winter.",
                "lore_extra": "Optional flavour.",
            },
            lorebooks={
                "alex": {
                    "character_key": "alex",
                    "entries": [
                        {
                            "keys": ["crimson blade"],
                            "content": (
                                "The Crimson Blade was forged in the second era.\n\n"
                                "Its wielder gains visions of the King."
                            ),
                            "constant": False,
                            "insertion_order": 120,
                        },
                        {
                            "keys": ["king"],
                            "content": "The Goblin King reigns over the volcanic caves.",
                            "constant": False,
                            "insertion_order": 100,
                        },
                    ],
                },
            },
        )

    def tearDown(self):
        if self.wdir.exists():
            shutil.rmtree(self.wdir)

    def test_end_to_end_keyword_then_graph(self):
        engine = NceEngine.load(self.wdir, world_config={"nce": {"scan_depth": 4}})
        self.assertGreaterEqual(len(engine.entries), 3)

        result = engine.run_turn(
            history=["Player: I draw the crimson blade and step forward."],
            scene="A dim chamber",
            extras=[],
        )
        debug = result.debug
        self.assertEqual(debug["reason"], "ok")
        # Direct hit on the crimson-blade entry
        self.assertTrue(any("Blade" in s["title"] for s in debug["selected"]))
        # Constant world setting always shows up
        self.assertTrue(any(s["hit_type"] == "constant" for s in debug["selected"]))
        # Graph hit: blade body mentions "King" → King entry pulled in via 1-hop
        graph_titles = [s["title"] for s in debug["selected"] if s["hit_type"] == "graph"]
        self.assertTrue(graph_titles, "expected a graph-expanded hit on King")

    def test_decay_drops_below_threshold(self):
        engine = NceEngine.load(self.wdir, world_config={"nce": {"decay_rate": 0.1, "min_salience": 0.5}})
        first = engine.run_turn(
            history=["Player: crimson blade"], scene="", extras=[],
        )
        self.assertTrue(first.next_active)

        # Next turn, no keyword present - decay should prune it out.
        second = engine.run_turn(
            history=["Player: I sit quietly."],
            scene="",
            extras=[],
            active_state=first.next_active,
        )
        for ac in second.next_active:
            self.assertGreaterEqual(ac["salience"], 0.5)
        # The blade chunk should have decayed below threshold and disappeared.
        blade_chunks = [ac for ac in second.next_active if "blade" in ac.get("text", "").lower()]
        self.assertEqual(blade_chunks, [])

    def test_budget_truncates_low_salience_first(self):
        engine = NceEngine.load(
            self.wdir,
            world_config={"nce": {"max_token_budget": 30}},
        )
        result = engine.run_turn(
            history=["Player: crimson blade king"],
            scene="",
            extras=[],
        )
        self.assertLessEqual(result.debug["tokens_used"], 30)
        # When budget is tiny, low-salience chunks must be reported as dropped.
        if len(result.debug["selected"]) < 3:
            self.assertTrue(result.debug["dropped_by_budget"])

    def test_run_turn_max_token_budget_override(self):
        """Per-turn override beats the configured `max_token_budget`."""
        engine = NceEngine.load(
            self.wdir,
            world_config={"nce": {"max_token_budget": 9999}},
        )
        result = engine.run_turn(
            history=["Player: crimson blade king"],
            scene="",
            extras=[],
            max_token_budget=20,
        )
        self.assertLessEqual(result.debug["tokens_used"], 20)
        self.assertEqual(result.debug["budget"], 20)

    def test_constants_only_fallback_returns_setting(self):
        engine = NceEngine.load(self.wdir, world_config={})
        text = engine.constants_only_fallback(max_chars=400)
        self.assertIn("ancient kingdom", text.lower())
        self.assertLessEqual(len(text), 400)

    def test_build_referee_world_context_under_budget(self):
        engine = NceEngine.load(self.wdir, world_config={})
        out = engine.build_referee_world_context(
            scene="A dim chamber",
            user_input="I draw the crimson blade.",
            budget_chars=400,
        )
        self.assertTrue(out, "expected referee context to surface at least one entry")
        joined = " ".join(out.values())
        self.assertLessEqual(len(joined), 500)


class TestMultiHopGraph(unittest.TestCase):
    """A -> B -> C chain: C is only reachable with max_graph_depth >= 2."""

    def setUp(self):
        self.wdir = _make_world(
            "zz_nce_multihop",
            world_json={"setting": "A chain of linked places."},
            lorebooks={
                "chain": {
                    "character_key": "chain",
                    "entries": [
                        {
                            "keys": ["lantern"],
                            "content": "The lantern was forged in the Ashfall Foundry.",
                            "constant": False,
                            "insertion_order": 100,
                        },
                        {
                            "keys": ["Ashfall Foundry", "foundry"],
                            "content": "The foundry is powered by the Deepwell Reactor.",
                            "constant": False,
                            "insertion_order": 100,
                        },
                        {
                            "keys": ["Deepwell Reactor", "reactor"],
                            "content": "A humming core buried beneath the mountain.",
                            "constant": False,
                            "insertion_order": 100,
                        },
                    ],
                },
            },
        )

    def tearDown(self):
        if self.wdir.exists():
            shutil.rmtree(self.wdir)

    def _titles_by_hit_type(self, result, hit_type):
        return [s["title"] for s in result.debug["selected"] if s["hit_type"] == hit_type]

    def test_depth_one_stops_at_first_neighbour(self):
        engine = NceEngine.load(self.wdir, world_config={"nce": {"max_graph_depth": 1}})
        result = engine.run_turn(history=["Player: I raise the lantern."], scene="", extras=[])

        graph_titles = " ".join(self._titles_by_hit_type(result, "graph")).lower()
        self.assertIn("foundry", graph_titles)
        self.assertNotIn("deepwell", graph_titles)

    def test_depth_two_reaches_the_second_hop(self):
        engine = NceEngine.load(self.wdir, world_config={"nce": {"max_graph_depth": 2}})
        result = engine.run_turn(history=["Player: I raise the lantern."], scene="", extras=[])

        graph_titles = " ".join(self._titles_by_hit_type(result, "graph")).lower()
        self.assertIn("foundry", graph_titles)
        self.assertIn("deepwell", graph_titles)

    def test_second_hop_scores_below_the_first(self):
        engine = NceEngine.load(self.wdir, world_config={"nce": {"max_graph_depth": 2}})
        result = engine.run_turn(history=["Player: I raise the lantern."], scene="", extras=[])

        factors = result.debug["graph_factors"]
        titles = {eid: engine._entries_by_id[eid].title.lower() for eid in factors}
        foundry = next(eid for eid, t in titles.items() if "foundry" in t)
        reactor = next(eid for eid, t in titles.items() if "reactor" in t or "deepwell" in t)
        self.assertLess(factors[reactor], factors[foundry])

    def test_depth_zero_disables_expansion(self):
        engine = NceEngine.load(self.wdir, world_config={"nce": {"max_graph_depth": 0}})
        result = engine.run_turn(history=["Player: I raise the lantern."], scene="", extras=[])

        self.assertEqual(result.debug["graph_hits"], [])

    def test_node_cap_bounds_expansion(self):
        engine = NceEngine.load(
            self.wdir,
            world_config={"nce": {"max_graph_depth": 3, "max_graph_nodes": 1}},
        )
        result = engine.run_turn(history=["Player: I raise the lantern."], scene="", extras=[])

        self.assertLessEqual(len(result.debug["graph_hits"]), 1)


if __name__ == "__main__":
    unittest.main()
