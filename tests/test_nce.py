"""Unit tests for the Narrative Context Engine (Lane A)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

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


def test_chunk_entry_splits_paragraphs():
    e = LoreEntry(
        id="x", title="X", keys=["x"],
        content="paragraph one\n\nparagraph two\n\n\npar three",
    )
    chunks = _chunk_entry(e)
    assert [c.text for c in chunks] == ["paragraph one", "paragraph two", "par three"]
    assert chunks[0].chunk_id == "x#0"
    assert chunks[0].token_count > 0


def test_adjacency_graph_links_co_mention():
    e1 = LoreEntry(id="castle", title="Castle", keys=["castle"], content="The king sleeps in the keep.")
    e2 = LoreEntry(id="king", title="King", keys=["king", "ruler"], content="A solitary monarch.")
    nodes = _build_adjacency([e1, e2])
    # Castle mentions "king" → edge from castle to king
    targets = {edge.target_id for edge in nodes["castle"].edges}
    assert "king" in targets
    # King does not mention castle
    assert [edge.target_id for edge in nodes["king"].edges] == []


def test_compile_world_includes_constants_and_lorebooks():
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
        assert any("Setting" in e["title"] for e in const_entries)
        # Lorebook entry preserved with keys
        lb_entries = [e for e in entries if e["source"].startswith("lorebook:")]
        assert len(lb_entries) == 1
        assert "sword" in lb_entries[0]["keys"]
        assert lb_entries[0]["insertion_order"] == 110
    finally:
        shutil.rmtree(wdir)


def test_world_fields_activate_on_names_inside_the_text():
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
        assert payload["format_version"] == 2
        setting = next(e for e in payload["entries"] if e["source"] == "world:setting")
        assert setting["constant"]
        factions = next(e for e in payload["entries"] if e["source"] == "world:factions")
        assert not factions["constant"]
        keys = [str(k).lower() for k in factions["keys"]]
        assert "factions" in keys
        assert "free company" in keys
        assert "guild wardens" in keys
        ash = next(e for e in payload["entries"] if e["title"] == "Ash Rite")
        assert [str(k).lower() for k in ash["keys"]] == ["ash rite"]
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
        assert [hit.id for hit in hits] == [entry.id]
        _, misses = activate([entry], "the truck heater rattled")
        assert misses == []
    finally:
        shutil.rmtree(wdir)


def test_constants_always_pass():
    e = LoreEntry(id="c", title="C", keys=[], content="c", constant=True)
    constants, hits = activate([e], scan_buffer_lower="totally unrelated")
    assert len(constants) == 1
    assert hits == []


def test_keyword_gating_misses_when_absent():
    e = LoreEntry(id="kw", title="KW", keys=["specific"], content="x")
    _, hits = activate([e], scan_buffer_lower="generic generic generic")
    assert hits == []


def test_keyword_gating_hits_substring():
    e = LoreEntry(id="kw", title="KW", keys=["blade"], content="x")
    _, hits = activate([e], scan_buffer_lower="he held many blades")
    assert len(hits) == 1


def test_keyword_whole_word_blocks_substring():
    e = LoreEntry(id="kw", title="KW", keys=["king"], content="x")
    _, hits = activate([e], scan_buffer_lower="kingdom of winter", whole_word=True)
    assert hits == []


def test_inclusion_group_keeps_highest_order():
    a = LoreEntry(id="a", title="A", keys=["a"], content="a", group="state", insertion_order=100)
    b = LoreEntry(id="b", title="B", keys=["b"], content="b", group="state", insertion_order=200)
    c = LoreEntry(id="c", title="C", keys=["c"], content="c", group="", insertion_order=50)
    winners = resolve_inclusion_groups([a, b, c])
    winner_ids = {w.id for w in winners}
    assert "c" in winner_ids
    assert "b" in winner_ids
    assert "a" not in winner_ids


def test_scan_buffer_truncates_to_depth():
    history = ["one", "two", "three", "four", "five"]
    buf = build_scan_buffer(history, scan_depth=2, scene="scene")
    assert "one" not in buf
    assert "two" not in buf
    assert "four" in buf
    assert "five" in buf
    assert "scene" in buf


@pytest.fixture()
def nce_engine_dir():
    wdir = _make_world(
        "zz_nce_engine",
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
    try:
        yield wdir
    finally:
        if wdir.exists():
            shutil.rmtree(wdir)


def test_end_to_end_keyword_then_graph(nce_engine_dir):
    engine = NceEngine.load(nce_engine_dir, world_config={"nce": {"scan_depth": 4}})
    assert len(engine.entries) >= 3

    result = engine.run_turn(
        history=["Player: I draw the crimson blade and step forward."],
        scene="A dim chamber",
        extras=[],
    )
    debug = result.debug
    assert debug["reason"] == "ok"
    # Direct hit on the crimson-blade entry
    assert any("Blade" in s["title"] for s in debug["selected"])
    # Constant world setting always shows up
    assert any(s["hit_type"] == "constant" for s in debug["selected"])
    # Graph hit: blade body mentions "King" → King entry pulled in via 1-hop
    graph_titles = [s["title"] for s in debug["selected"] if s["hit_type"] == "graph"]
    assert graph_titles, "expected a graph-expanded hit on King"


def test_decay_drops_below_threshold(nce_engine_dir):
    engine = NceEngine.load(nce_engine_dir, world_config={"nce": {"decay_rate": 0.1, "min_salience": 0.5}})
    first = engine.run_turn(
        history=["Player: crimson blade"], scene="", extras=[],
    )
    assert first.next_active

    # Next turn, no keyword present - decay should prune it out.
    second = engine.run_turn(
        history=["Player: I sit quietly."],
        scene="",
        extras=[],
        active_state=first.next_active,
    )
    for ac in second.next_active:
        assert ac["salience"] >= 0.5
    # The blade chunk should have decayed below threshold and disappeared.
    blade_chunks = [ac for ac in second.next_active if "blade" in ac.get("text", "").lower()]
    assert blade_chunks == []


def test_budget_truncates_low_salience_first(nce_engine_dir):
    engine = NceEngine.load(
        nce_engine_dir,
        world_config={"nce": {"max_token_budget": 30}},
    )
    result = engine.run_turn(
        history=["Player: crimson blade king"],
        scene="",
        extras=[],
    )
    assert result.debug["tokens_used"] <= 30
    # When budget is tiny, low-salience chunks must be reported as dropped.
    if len(result.debug["selected"]) < 3:
        assert result.debug["dropped_by_budget"]


def test_run_turn_max_token_budget_override(nce_engine_dir):
    """Per-turn override beats the configured `max_token_budget`."""
    engine = NceEngine.load(
        nce_engine_dir,
        world_config={"nce": {"max_token_budget": 9999}},
    )
    result = engine.run_turn(
        history=["Player: crimson blade king"],
        scene="",
        extras=[],
        max_token_budget=20,
    )
    assert result.debug["tokens_used"] <= 20
    assert result.debug["budget"] == 20


def test_constants_only_fallback_returns_setting(nce_engine_dir):
    engine = NceEngine.load(nce_engine_dir, world_config={})
    text = engine.constants_only_fallback(max_chars=400)
    assert "ancient kingdom" in text.lower()
    assert len(text) <= 400


def test_build_referee_world_context_under_budget(nce_engine_dir):
    engine = NceEngine.load(nce_engine_dir, world_config={})
    out = engine.build_referee_world_context(
        scene="A dim chamber",
        user_input="I draw the crimson blade.",
        budget_chars=400,
    )
    assert out, "expected referee context to surface at least one entry"
    joined = " ".join(out.values())
    assert len(joined) <= 500


def _titles_by_hit_type(result, hit_type):
    return [s["title"] for s in result.debug["selected"] if s["hit_type"] == hit_type]


@pytest.fixture()
def nce_multihop_dir():
    """A -> B -> C chain: C is only reachable with max_graph_depth >= 2."""
    wdir = _make_world(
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
    try:
        yield wdir
    finally:
        if wdir.exists():
            shutil.rmtree(wdir)


def test_depth_one_stops_at_first_neighbour(nce_multihop_dir):
    engine = NceEngine.load(nce_multihop_dir, world_config={"nce": {"max_graph_depth": 1}})
    result = engine.run_turn(history=["Player: I raise the lantern."], scene="", extras=[])

    graph_titles = " ".join(_titles_by_hit_type(result, "graph")).lower()
    assert "foundry" in graph_titles
    assert "deepwell" not in graph_titles


def test_depth_two_reaches_the_second_hop(nce_multihop_dir):
    engine = NceEngine.load(nce_multihop_dir, world_config={"nce": {"max_graph_depth": 2}})
    result = engine.run_turn(history=["Player: I raise the lantern."], scene="", extras=[])

    graph_titles = " ".join(_titles_by_hit_type(result, "graph")).lower()
    assert "foundry" in graph_titles
    assert "deepwell" in graph_titles


def test_second_hop_scores_below_the_first(nce_multihop_dir):
    engine = NceEngine.load(nce_multihop_dir, world_config={"nce": {"max_graph_depth": 2}})
    result = engine.run_turn(history=["Player: I raise the lantern."], scene="", extras=[])

    factors = result.debug["graph_factors"]
    titles = {eid: engine._entries_by_id[eid].title.lower() for eid in factors}
    foundry = next(eid for eid, t in titles.items() if "foundry" in t)
    reactor = next(eid for eid, t in titles.items() if "reactor" in t or "deepwell" in t)
    assert factors[reactor] < factors[foundry]


def test_depth_zero_disables_expansion(nce_multihop_dir):
    engine = NceEngine.load(nce_multihop_dir, world_config={"nce": {"max_graph_depth": 0}})
    result = engine.run_turn(history=["Player: I raise the lantern."], scene="", extras=[])

    assert result.debug["graph_hits"] == []


def test_node_cap_bounds_expansion(nce_multihop_dir):
    engine = NceEngine.load(
        nce_multihop_dir,
        world_config={"nce": {"max_graph_depth": 3, "max_graph_nodes": 1}},
    )
    result = engine.run_turn(history=["Player: I raise the lantern."], scene="", extras=[])

    assert len(result.debug["graph_hits"]) <= 1
