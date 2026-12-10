"""Branch lineage in episodic retrieval, and witness filtering for session recall.

A branch persists only its own post-fork events. Retrieval scoped to a single
session id therefore reads a forked playthrough as a session with no past, and
session recall reads `session_turns`, which carries no witness data at all.
"""

from datetime import datetime

import pytest

from engine.memory.policy import enable_event_sourced_mode
from engine.memory.replay import episodic_lineage_scope, episodic_retrieval_scope
from engine.memory.retrieval import (
    normalize_session_scope,
    scene_public_turn_numbers,
    search_events_bm25,
)
from engine.memory_store import log_event, normalize_memory_event_id
from engine.session_store import persist_session


def _persist(session_id: str, parent_id: str | None, fork_turn: int, turn_count: int) -> None:
    ctx = {
        "memory_session_id": session_id,
        "memory_mode": "event_sourced",
        "turn_count": turn_count,
        "characters": [],
        "scene": "test",
    }
    enable_event_sourced_mode(ctx)
    meta = {
        "session_id": session_id,
        "world": "test",
        "memory_mode": "event_sourced",
        "parent_session_id": parent_id,
        "fork_turn_number": fork_turn if parent_id else None,
        "branch_point_turn": fork_turn if parent_id else None,
        "turn_count": turn_count,
        "label": session_id,
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
    }
    persist_session({"metadata": meta, "context": ctx, "turn_log": []})


def _branch_context(session_id: str, turn_count: int) -> dict:
    ctx = {
        "memory_session_id": session_id,
        "memory_mode": "event_sourced",
        "turn_count": turn_count,
    }
    enable_event_sourced_mode(ctx)
    return ctx


@pytest.fixture()
def forked_world():
    """Parent turns 1-3, branch forked at turn 2 with its own turn 3."""
    parent_ctx = _branch_context("parent", 3)
    branch_ctx = _branch_context("branch", 3)
    parent_eid = normalize_memory_event_id("parent", parent_ctx)
    branch_eid = normalize_memory_event_id("branch", branch_ctx)

    log_event(parent_eid, 1, "turn", "Mira drew the obsidian lantern", witnesses=["Mira"])
    log_event(parent_eid, 2, "turn", "Mira buried the obsidian lantern", witnesses=["Mira"])
    log_event(parent_eid, 3, "turn", "Mira sold the obsidian lantern", witnesses=["Mira"])
    log_event(branch_eid, 3, "turn", "Mira smashed the obsidian lantern", witnesses=["Mira"])

    _persist("parent", None, 0, 3)
    _persist("branch", "parent", 2, 3)
    return {
        "parent_ctx": parent_ctx,
        "branch_ctx": branch_ctx,
        "parent_eid": parent_eid,
        "branch_eid": branch_eid,
    }


def test_branch_without_scope_has_no_pre_fork_memory(forked_world):
    """Regression guard: this is the behaviour the lineage scope exists to fix."""
    hits = search_events_bm25("obsidian lantern", forked_world["branch_eid"], limit=10)
    assert [h["turn_number"] for h in hits] == [3]


def test_branch_scope_reads_inherited_turns_and_stops_at_the_fork(forked_world):
    scope = episodic_lineage_scope("branch", forked_world["branch_ctx"])
    hits = search_events_bm25(
        "obsidian lantern",
        forked_world["branch_eid"],
        limit=10,
        session_scope=scope,
    )

    contents = {h["turn_number"]: h["content"] for h in hits}
    # Inherited turns 1-2 from the parent, own turn 3.
    assert sorted(contents) == [1, 2, 3]
    assert "smashed" in contents[3]
    # The parent kept playing past the fork; that future is not this branch's past.
    assert all("sold" not in c for c in contents.values())


def test_retrieval_scope_follows_the_save_when_context_lost_the_fork(forked_world):
    """Replay inherits pre-fork turns from save_sessions even if the context forgot the fork."""
    ctx = dict(forked_world["branch_ctx"])
    assert int(ctx.get("fork_turn_number") or 0) == 0
    assert not ctx.get("parent_session_id")

    scope = episodic_retrieval_scope("branch", ctx)
    hits = search_events_bm25(
        "obsidian lantern",
        forked_world["branch_eid"],
        limit=10,
        session_scope=scope,
    )
    contents = {h["turn_number"]: h["content"] for h in hits}
    assert sorted(contents) == [1, 2, 3]
    assert "smashed" in contents[3]
    assert all("sold" not in c for c in contents.values())
    assert episodic_retrieval_scope("parent", forked_world["parent_ctx"]) == []


def test_unforked_session_scope_is_a_single_unbounded_segment(forked_world):
    scope = episodic_lineage_scope("parent", forked_world["parent_ctx"])
    assert len(scope) == 1
    session_event_id, turn_start, _ = scope[0]
    assert session_event_id == forked_world["parent_eid"]
    assert turn_start == 0  # world bootstrap writes turn 0 rows

    hits = search_events_bm25("obsidian lantern", None, limit=10, session_scope=scope)
    assert sorted(h["turn_number"] for h in hits) == [1, 2, 3]


def test_normalize_session_scope_drops_malformed_segments():
    assert normalize_session_scope([(5, 1, 9)]) == [(5, 1, 9)]
    assert normalize_session_scope([(0, 1, 9)]) == []  # no session id
    assert normalize_session_scope([(5, 9, 1)]) == []  # inverted range
    assert normalize_session_scope([("x", 1, 9)]) == []
    assert normalize_session_scope(None) == []


def test_recall_turns_require_full_scene_witnesses():
    ctx = _branch_context("solo", 3)
    eid = normalize_memory_event_id("solo", ctx)
    log_event(eid, 1, "turn", "Jordan and Mira argued openly", witnesses=["Jordan", "Mira"])
    log_event(eid, 2, "turn", "Jordan whispered to the smuggler", witnesses=["Jordan"])
    log_event(eid, 3, "turn", "Mira alone elsewhere", witnesses=["Mira"])

    # Full-scene chapel stays; Jordan-only aside drops while Mira is present.
    allowed = scene_public_turn_numbers(
        [1, 2, 3], session_id=eid, scene_names=["Jordan", "Mira"]
    )
    assert allowed == {1}

    # Mira-only event when Mira is absent stays out.
    assert 3 not in allowed


def test_recall_turns_without_an_event_row_are_dropped():
    ctx = _branch_context("solo", 3)
    eid = normalize_memory_event_id("solo", ctx)

    allowed = scene_public_turn_numbers([7], session_id=eid, scene_names=["Jordan"])

    assert allowed == set()


def test_recall_witness_filter_is_inert_without_a_scene_roster():
    ctx = _branch_context("solo", 3)
    eid = normalize_memory_event_id("solo", ctx)
    log_event(eid, 1, "turn", "Jordan whispered to the smuggler", witnesses=["Jordan"])

    assert scene_public_turn_numbers([1], session_id=eid, scene_names=None) == {1}


def test_recall_filter_follows_branch_lineage(forked_world):
    scope = episodic_lineage_scope("branch", forked_world["branch_ctx"])

    allowed = scene_public_turn_numbers(
        [1, 2, 3],
        session_id=forked_world["branch_eid"],
        session_scope=scope,
        scene_names=["Mira"],
    )

    assert allowed == {1, 2, 3}
