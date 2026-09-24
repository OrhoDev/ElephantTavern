"""Adversarial offline retrieval: saturated FTS, fusion, caps, lineage.

Real ``log_event`` FTS rows. Semantic ranks are caller-supplied. No live embedder.
"""

from __future__ import annotations

import json
from datetime import datetime

import pytest

from engine.memory.policy import enable_event_sourced_mode
from engine.memory.replay import episodic_lineage_scope
from engine.memory.retrieval import (
    filter_episodic_hits_for_prompt,
    retrieve_memory_context,
    retrieve_witnessed_episodic,
    search_events_bm25,
)
from engine.memory_store import log_event, normalize_memory_event_id
from engine.session_store import persist_session

from tests.gauntlets.conftest import (
    hit_ids,
    hit_rank,
    offline_embeddings,
    semantic_row,
    stub_semantic_ranks,
)

pytestmark = pytest.mark.gauntlet

QUERY = "What passphrase did I give Ren at the gate?"
NEEDLE = (
    "Jordan leaned close to Ren at the inner wicket and whispered that the "
    "watchword is cinder-nine. Don't write it down."
)
TURN_QUOTE = (
    "Player: I whisper the watchword to Ren at the inner wicket.\n"
    "Narrator: Ren locks cinder-nine behind her teeth."
)
WRONG = {
    "ember-four": "A drunk swore the guild password is ember-four and carved it on a stall.",
    "9-9-9-9": "Someone carved 9-9-9-9 into the tavern table and called it the vault code.",
    "ash-veil-red": "Kesh muttered that the Free Company countersign is ash-veil-red.",
}
WITNESSES = ["Jack Doyle", "Kim Pine"]
CURRENT = 80
CHATTER_N = 22


def _chatter(turn: int) -> str:
    return (
        f"What passphrase did give ren the gate toll scribe chatter again beat {turn}. "
        f"Jordan asked about the ledger, not the watchword."
    )


def _retrieve(query: str, session_id: int, mode: str, k: int = 5, **kwargs) -> list[dict]:
    return retrieve_memory_context(
        query,
        session_id=session_id,
        limit_per_source=k,
        total_limit=k,
        include_graph=False,
        config={"memory_retrieval_mode": mode},
        current_turn=kwargs.pop("current_turn", CURRENT),
        **kwargs,
    )


def _log_chatter(session_id: int, *, count: int = CHATTER_N, start_turn: int = 1) -> list[int]:
    ids = []
    for i in range(count):
        turn = start_turn + i
        ids.append(
            int(log_event(session_id, turn, "turn", _chatter(turn), witnesses=WITNESSES))
        )
    return ids


def test_bm25_saturation_semantic_rescues_paraphrase_needle(fresh_db):
    session_id = 20001
    _log_chatter(session_id, count=CHATTER_N, start_turn=1)
    needle_id = int(log_event(session_id, 47, "turn", NEEDLE, witnesses=WITNESSES))

    bm25 = search_events_bm25(QUERY, session_id, limit=12, current_turn=CURRENT)
    assert len(bm25) >= 12
    assert needle_id not in hit_ids(bm25, 12)

    needle_row = semantic_row(
        needle_id, session_id=session_id, turn_number=47, content=NEEDLE
    )
    with offline_embeddings(), stub_semantic_ranks([needle_row]):
        rrf = _retrieve(QUERY, session_id, "rrf")
        legacy = _retrieve(QUERY, session_id, "legacy_fill")

    assert needle_id in hit_ids(rrf, 5)
    assert needle_id not in hit_ids(legacy, 5)
    assert hit_rank(rrf, needle_id) <= 5


def test_semantic_distractors_do_not_flood_rrf_quota(fresh_db):
    """Needle is semantic #1; wrongs occupy semantic 2–4. RRF must not promote them."""
    session_id = 20002
    _log_chatter(session_id, count=CHATTER_N, start_turn=1)
    wrong_ids: list[int] = []
    turn = 40
    for text in WRONG.values():
        wrong_ids.append(int(log_event(session_id, turn, "turn", text, witnesses=WITNESSES)))
        turn += 1
    needle_id = int(log_event(session_id, 47, "turn", NEEDLE, witnesses=WITNESSES))
    pointer = (
        "What passphrase did I give Ren at the gate? core pointer cinder-nine "
        "watchword beat 47."
    )
    log_event(
        session_id,
        47,
        "milestone",
        pointer,
        is_milestone=True,
        witnesses=WITNESSES,
    )

    bm25 = search_events_bm25(QUERY, session_id, limit=12, current_turn=CURRENT)
    assert needle_id not in hit_ids(bm25, 12)

    sem = [
        semantic_row(needle_id, session_id=session_id, turn_number=47, content=NEEDLE),
        *[
            semantic_row(eid, session_id=session_id, turn_number=40 + i, content=text)
            for i, (eid, text) in enumerate(zip(wrong_ids, WRONG.values()))
        ],
    ]
    with offline_embeddings(), stub_semantic_ranks(sem):
        rrf = _retrieve(QUERY, session_id, "rrf")

    rrf_ids = hit_ids(rrf, 5)
    assert rrf_ids, "RRF returned no hits"
    assert rrf_ids[0] == needle_id
    wrong_in_top5 = [eid for eid in rrf_ids if eid in set(wrong_ids)]
    assert len(wrong_in_top5) <= 1, f"wrong secrets flooded top-5: {wrong_in_top5}"


def test_milestone_pointer_collapses_to_turn_quote(fresh_db):
    session_id = 20003
    _log_chatter(session_id, count=8, start_turn=1)
    turn_id = int(log_event(session_id, 47, "turn", TURN_QUOTE, witnesses=WITNESSES))
    mile_body = (
        "What passphrase did I give Ren at the gate? core pointer cinder-nine "
        "watchword — do not quote this milestone body."
    )
    mile_id = int(
        log_event(
            session_id,
            47,
            "milestone",
            mile_body,
            is_milestone=True,
            witnesses=WITNESSES,
        )
    )
    turn_row = semantic_row(
        turn_id, session_id=session_id, turn_number=47, content=TURN_QUOTE
    )
    with offline_embeddings(), stub_semantic_ranks([turn_row]):
        hits = _retrieve(QUERY, session_id, "rrf", k=5)
        injectable = filter_episodic_hits_for_prompt(hits)

    assert mile_id not in hit_ids(hits, 20)
    assert all(str(h.get("type") or "") != "milestone" for h in hits)
    assert 47 in injectable
    body = str(injectable[47].get("content") or "")
    assert "cinder-nine" in body
    assert "do not quote this milestone body" not in body
    assert injectable[47].get("type") == "turn"
    assert int(injectable[47].get("id") or 0) == turn_id


def test_current_turn_cap_drops_future_even_if_semantic_rank_one(fresh_db):
    session_id = 20004
    past_id = int(
        log_event(session_id, 20, "turn", _chatter(20), witnesses=WITNESSES)
    )
    future_id = int(
        log_event(
            session_id,
            99,
            "turn",
            "What passphrase did give ren the gate — future draft cinder-nine.",
            witnesses=WITNESSES,
        )
    )
    future_row = semantic_row(
        future_id,
        session_id=session_id,
        turn_number=99,
        content="future draft cinder-nine",
    )
    past_row = semantic_row(
        past_id, session_id=session_id, turn_number=20, content=_chatter(20)
    )
    with offline_embeddings(), stub_semantic_ranks([future_row, past_row]):
        rrf = _retrieve(QUERY, session_id, "rrf", current_turn=50)
        legacy = _retrieve(QUERY, session_id, "legacy_fill", current_turn=50)

    assert future_id not in hit_ids(rrf, 20)
    assert future_id not in hit_ids(legacy, 20)
    assert all(int(h.get("turn_number") or 0) <= 50 for h in rrf)
    assert all(int(h.get("turn_number") or 0) <= 50 for h in legacy)


def test_poisoned_semantic_pool_cannot_break_witness_firewall(fresh_db):
    session_id = 20005
    private = (
        "Kim whispered the watchword cinder-nine at the inner wicket. "
        "Scott was not in the kitchen."
    )
    public = "Kim and Scott bought Ethiopian blend at the apartment table."
    private_id = int(log_event(session_id, 4, "turn", private, witnesses=["Kim"]))
    public_id = int(
        log_event(
            session_id,
            5,
            "turn",
            public,
            witnesses=["Kim", "Scott Pilgrim", "Jack Doyle"],
        )
    )
    poison = semantic_row(
        private_id,
        session_id=session_id,
        turn_number=4,
        content=private,
        witnesses_json=json.dumps(["Kim"]),
    )
    public_row = semantic_row(
        public_id,
        session_id=session_id,
        turn_number=5,
        content=public,
        witnesses_json=json.dumps(["Kim", "Scott Pilgrim", "Jack Doyle"]),
    )
    with offline_embeddings(), stub_semantic_ranks([poison, public_row]):
        scott = retrieve_witnessed_episodic(
            "cinder-nine watchword wicket",
            session_id,
            "Scott Pilgrim",
            limit=8,
        )
        scene = retrieve_memory_context(
            "cinder-nine watchword wicket",
            session_id=session_id,
            include_graph=False,
            total_limit=8,
            limit_per_source=8,
            scene_names=["Kim", "Scott Pilgrim"],
            current_turn=10,
        )

    assert private_id not in hit_ids(scott, 20)
    assert private_id not in hit_ids(scene, 20)


def _persist_branch(session_id: str, parent_id: str | None, fork_turn: int, turn_count: int) -> None:
    ctx = {
        "memory_session_id": session_id,
        "memory_mode": "event_sourced",
        "turn_count": turn_count,
        "characters": [],
        "scene": "test",
    }
    enable_event_sourced_mode(ctx)
    persist_session(
        {
            "metadata": {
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
            },
            "context": ctx,
            "turn_log": [],
        }
    )


def test_branch_retrieve_sees_ancestors_not_sibling_future(fresh_db):
    parent_ctx = {
        "memory_session_id": "gauntlet-parent",
        "memory_mode": "event_sourced",
        "turn_count": 3,
    }
    branch_ctx = {
        "memory_session_id": "gauntlet-branch",
        "memory_mode": "event_sourced",
        "turn_count": 3,
    }
    enable_event_sourced_mode(parent_ctx)
    enable_event_sourced_mode(branch_ctx)
    parent_eid = normalize_memory_event_id("gauntlet-parent", parent_ctx)
    branch_eid = normalize_memory_event_id("gauntlet-branch", branch_ctx)

    ancestor_id = int(
        log_event(
            parent_eid,
            1,
            "turn",
            "Mira drew the obsidian lantern and whispered cinder-nine.",
            witnesses=["Mira"],
        )
    )
    log_event(
        parent_eid,
        2,
        "turn",
        "Mira buried the obsidian lantern.",
        witnesses=["Mira"],
    )
    sibling_id = int(
        log_event(
            parent_eid,
            3,
            "turn",
            "Mira sold the obsidian lantern after the fork.",
            witnesses=["Mira"],
        )
    )
    own_id = int(
        log_event(
            branch_eid,
            3,
            "turn",
            "Mira smashed the obsidian lantern on this branch.",
            witnesses=["Mira"],
        )
    )
    _persist_branch("gauntlet-parent", None, 0, 3)
    _persist_branch("gauntlet-branch", "gauntlet-parent", 2, 3)

    scope = episodic_lineage_scope("gauntlet-branch", branch_ctx)
    assert scope, "branch lineage scope must resolve ancestor segments"

    with offline_embeddings(), stub_semantic_ranks([]):
        hits = retrieve_memory_context(
            "obsidian lantern",
            session_id=branch_eid,
            include_graph=False,
            total_limit=8,
            limit_per_source=8,
            session_scope=scope,
            current_turn=5,
        )

    got = set(hit_ids(hits, 20))
    blob = " ".join(str(h.get("content") or "") for h in hits)
    assert ancestor_id in got
    assert own_id in got
    assert sibling_id not in got
    assert "smashed" in blob
    assert "sold" not in blob
    assert "cinder-nine" in blob
