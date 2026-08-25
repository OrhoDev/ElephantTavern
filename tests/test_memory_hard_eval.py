"""Harder episodic ranking: competing secrets, shared-vocabulary noise, live embeddings."""

from __future__ import annotations

import pytest

from engine.embedding import SQLITE_VEC_DIM, embed_text
from engine.memory_retrieval import (
    _embed_and_store_event,
    retrieve_memory_context,
    search_events_bm25,
    search_events_semantic,
)
from engine.memory_store import log_event

NEEDLE = (
    "Jordan leaned close to Ren at the inner wicket and whispered that the "
    "watchword is cinder-nine. Don't write it down."
)
QUERY = "What passphrase did I give Ren at the gate?"
WRONG = {
    "ember-four": "A drunk swore the guild password is ember-four and carved it on a stall.",
    "9-9-9-9": "Someone carved 9-9-9-9 into the tavern table and called it the vault code.",
    "ash-veil-red": "Kesh muttered that the Free Company countersign is ash-veil-red.",
}


def _ids(hits: list[dict], k: int = 8) -> list[int]:
    out: list[int] = []
    for row in hits[:k]:
        try:
            out.append(int(row["id"]))
        except (TypeError, ValueError):
            continue
    return out


def _rank(hits: list[dict], needle_id: int) -> int | None:
    for i, eid in enumerate(_ids(hits, 20), start=1):
        if eid == needle_id:
            return i
    return None


def _retrieve(query: str, session_id: int, mode: str, k: int = 5) -> list[dict]:
    return retrieve_memory_context(
        query,
        session_id=session_id,
        limit_per_source=k,
        total_limit=k,
        include_graph=False,
        config={"memory_retrieval_mode": mode},
        current_turn=80,
    )


def test_competing_secrets_real_embeddings(fresh_db):
    probe = embed_text("watchword passphrase cinder")
    if probe is None or len(probe) != SQLITE_VEC_DIM:
        pytest.skip("embedder unavailable or wrong dimension")

    session_id = 8801
    texts: list[tuple[int, str]] = []
    for i in range(1, 31):
        text = (
            f"Ash fog hung over the Crossing Gate. Toll arguments, ember-salt prices, "
            f"Ren watching the line, damp stone beat {i}."
        )
        eid = int(log_event(session_id, i, "turn", text))
        texts.append((eid, text))
    wrong_ids: dict[str, int] = {}
    turn = 40
    for token, content in WRONG.items():
        eid = int(log_event(session_id, turn, "turn", content))
        wrong_ids[token] = eid
        texts.append((eid, content))
        turn += 1
    needle_id = int(log_event(session_id, 70, "turn", NEEDLE))
    texts.append((needle_id, NEEDLE))

    for eid, text in texts:
        _embed_and_store_event(eid, text)

    bm25 = search_events_bm25(QUERY, session_id, limit=12, current_turn=80)
    semantic = search_events_semantic(QUERY, session_id, limit=12)
    rrf = _retrieve(QUERY, session_id, "rrf", k=5)
    legacy = _retrieve(QUERY, session_id, "legacy_fill", k=5)

    bm25_rank = _rank(bm25, needle_id)
    sem_rank = _rank(semantic, needle_id)
    rrf_rank = _rank(rrf, needle_id)
    legacy_rank = _rank(legacy, needle_id)
    rrf_ids = _ids(rrf, 5)
    legacy_ids = _ids(legacy, 5)
    wrong_in_rrf = [tok for tok, eid in wrong_ids.items() if eid in rrf_ids]
    wrong_in_legacy = [tok for tok, eid in wrong_ids.items() if eid in legacy_ids]

    print("\n=== Hard competing-secrets eval (real sqlite-vec) ===")
    print(f"  query: {QUERY}")
    print(f"  needle_id={needle_id}")
    print(f"  BM25 ranks (top 8)={_ids(bm25, 8)}  needle_rank={bm25_rank}")
    print(f"  semantic ranks     ={_ids(semantic, 8)}  needle_rank={sem_rank}")
    print(f"  RRF top5           ={rrf_ids}  needle_rank={rrf_rank}  wrong={wrong_in_rrf}")
    print(f"  legacy_fill top5   ={legacy_ids}  needle_rank={legacy_rank}  wrong={wrong_in_legacy}")

    assert sem_rank is not None, "semantic lane missed the watchword among distractors"
    assert sem_rank <= 3, f"semantic ranked needle at {sem_rank}, expected top 3"
    assert rrf_rank is not None, "RRF missed the watchword"
    assert rrf_rank <= 5
    assert "cinder-nine" not in "".join(
        str(row.get("content") or "") for row in bm25[:5]
    ) or rrf_rank <= (bm25_rank or 99)
    # Do not retrieve a competing secret as rank 1.
    assert rrf_ids[0] not in wrong_ids.values()
