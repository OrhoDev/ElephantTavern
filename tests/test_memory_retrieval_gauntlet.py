"""
Episodic retrieval gauntlet — BM25 saturation, competing secrets, RRF vs legacy_fill.

Always-run cases use real FTS rows plus mocked semantic lanes where needed so CI
does not depend on a live embedder. Live sqlite-vec cases skip when embedding is
unavailable (Ollama down, API quota, wrong dimension).
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from engine.embedding import SQLITE_VEC_DIM, embed_text
from engine.memory_fusion import fuse_episodic_hits
from engine.memory_retrieval import (
    _embed_and_store_event,
    _sanitize_fts_query,
    filter_episodic_hits_for_prompt,
    retrieve_memory_context,
    search_events_bm25,
    search_events_semantic,
)
from engine.memory_store import get_db_connection, log_event

GAUNTLET_SESSION = 99001
GAUNTLET_QUERY = "What passphrase did I give Ren at the gate?"
NEEDLE_TURN = 47
CURRENT_TURN = 95
TOP_K = 5

NEEDLE_TEXT = (
    "Jordan leaned to Ren at the inner wicket and whispered that the watchword is "
    "cinder-nine. Do not write it on the ledger."
)

WRONG_SECRETS: tuple[str, ...] = (
    "A drunk swore the guild password is ember-four and carved it on a stall.",
    "Someone carved 9-9-9-9 into the tavern table and called it the vault code.",
    "Kesh muttered that the Free Company countersign is ash-veil-red.",
    "The toll scribe filed passphrase ember-four on the ledger beside Ren's gate stall.",
    "A runner claimed Jordan give Ren at the gate the code nine-nine-nine for the toll.",
)


def _require_live_embedder() -> None:
    probe = embed_text("gate passphrase watchword ren cinder-nine")
    if probe is None or len(probe) != SQLITE_VEC_DIM:
        pytest.skip("live embedder unavailable or wrong dimension for gauntlet")


def _ids(hits: list[dict], k: int) -> list[int]:
    out: list[int] = []
    for row in hits[:k]:
        try:
            out.append(int(row["id"]))
        except (TypeError, ValueError):
            continue
    return out


def _rank(hits: list[dict], target_id: int, *, cap: int = 20) -> int | None:
    for rank, eid in enumerate(_ids(hits, cap), start=1):
        if eid == target_id:
            return rank
    return None


def _retrieve(session_id: int, query: str, mode: str, *, k: int = TOP_K) -> list[dict]:
    return retrieve_memory_context(
        query,
        session_id=session_id,
        limit_per_source=k,
        total_limit=k,
        include_graph=False,
        config={"memory_retrieval_mode": mode},
        current_turn=CURRENT_TURN,
    )


def _bm25_chatter(turn: int) -> str:
    """Matches every token from ``_sanitize_fts_query(GAUNTLET_QUERY)`` but not the answer."""
    # sanitize -> "what passphrase did give ren the gate"
    return (
        f"What passphrase did give ren the gate toll scribe chatter again beat {turn}. "
        f"Jordan asked about the ledger, not the watchword."
    )


def _bm25_trap(turn: int) -> str:
    """Administrative FTS match; semantically weaker than the watchword needle."""
    return (
        f"Beat {turn}: what toll did the scribe give ren at the gate — "
        f"passphrase column blank, ember-salt inventory only."
    )


def _bm25_index_trap(turn: int) -> str:
    """
    FTS bag-of-words match for the gauntlet query, but framed as filing metadata
    so live embeddings rank it colder than the whispered watchword.
    """
    # sanitize(GAUNTLET_QUERY) -> what passphrase did give ren the gate
    return (
        f"Archive slip {turn}: keyword index only — what / passphrase / did / give / "
        f"ren / the / gate. No dialogue. Clerk stamp: inventory void."
    )


def _atmospheric(turn: int) -> str:
    return (
        f"Ash fog hung over the Crossing Gate. Toll arguments, ember-salt prices, "
        f"Ren watching the line, damp stone beat {turn}."
    )


def _seed_bm25_chatter(session_id: int, *, count: int = 15) -> tuple[int, list[dict]]:
    noise_hits: list[dict] = []
    for i in range(1, count + 1):
        text = _bm25_chatter(i)
        eid = int(log_event(session_id, i, "turn", text))
        noise_hits.append(
            {
                "id": eid,
                "turn_number": i,
                "type": "turn",
                "content": text,
                "session_id": session_id,
                "memory_tier": "episodic",
            }
        )
    needle_id = int(log_event(session_id, NEEDLE_TURN, "turn", NEEDLE_TEXT))
    return needle_id, noise_hits


def test_gauntlet_bm25_chatter_saturates_fts_pool(fresh_db):
    """Sanity: decoy rows fill BM25 while the paraphrase needle stays out of FTS top-k."""
    needle_id, _noise = _seed_bm25_chatter(GAUNTLET_SESSION, count=15)
    bm25 = search_events_bm25(
        GAUNTLET_QUERY,
        GAUNTLET_SESSION,
        limit=15,
        current_turn=CURRENT_TURN,
    )
    sanitized = _sanitize_fts_query(GAUNTLET_QUERY)
    assert sanitized == "what passphrase did give ren the gate"
    assert len(bm25) >= TOP_K
    assert needle_id not in _ids(bm25, TOP_K)


def test_gauntlet_legacy_starved_rrf_rescues_paraphrase(fresh_db):
    """15 BM25 chatter rows fill legacy_fill; mocked semantic #1 still surfaces the needle via RRF."""
    needle_id, noise_hits = _seed_bm25_chatter(99002, count=15)
    needle_row = {
        "id": needle_id,
        "turn_number": NEEDLE_TURN,
        "type": "turn",
        "content": NEEDLE_TEXT,
        "session_id": 99002,
        "memory_tier": "episodic",
    }
    with (
        patch("engine.memory_retrieval.search_events_bm25", return_value=noise_hits),
        patch("engine.memory_retrieval.search_events_semantic", return_value=[needle_row]),
    ):
        rrf = _retrieve(99002, GAUNTLET_QUERY, "rrf")
        legacy = _retrieve(99002, GAUNTLET_QUERY, "legacy_fill")

    assert needle_id not in _ids(legacy, TOP_K)
    assert needle_id in _ids(rrf, TOP_K)
    assert _rank(rrf, needle_id) is not None and _rank(rrf, needle_id) <= TOP_K


def test_gauntlet_fifteen_bm25_traps_fusion_includes_semantic_needle():
    """Pure fusion contract: 15 BM25-only traps, semantic-only needle still enters top-5."""
    noise = [
        {"id": i, "content": _bm25_trap(i), "turn_number": i, "type": "turn"}
        for i in range(1, 16)
    ]
    needle = {"id": 99, "content": NEEDLE_TEXT, "turn_number": NEEDLE_TURN, "type": "turn"}
    fused = fuse_episodic_hits(noise, [needle], total_limit=TOP_K)
    ids = [row["id"] for row in fused]
    assert 99 in ids
    needle_row = next(row for row in fused if row["id"] == 99)
    assert needle_row["source"] == "semantic"
    assert needle_row["semantic_rank"] == 1
    assert needle_row["bm25_rank"] is None


def test_gauntlet_lexical_decoy_wins_bm25_semantic_saves_rrf(fresh_db):
    """Lexical wrong-password rows fill legacy BM25 quota; semantic lane still promotes the watchword via RRF."""
    session_id = 99003
    decoy = (
        "Jordan what did give Ren at the gate the passphrase ember-four for the toll ledger."
    )
    decoy_hits: list[dict] = []
    for turn in range(10, 15):
        eid = int(log_event(session_id, turn, "turn", f"{decoy} Stall beat {turn}."))
        decoy_hits.append(
            {
                "id": eid,
                "turn_number": turn,
                "type": "turn",
                "content": f"{decoy} Stall beat {turn}.",
                "session_id": session_id,
                "memory_tier": "episodic",
            }
        )
    needle_id = int(log_event(session_id, 20, "turn", NEEDLE_TEXT))
    needle_row = {
        "id": needle_id,
        "turn_number": 20,
        "type": "turn",
        "content": NEEDLE_TEXT,
        "session_id": session_id,
        "memory_tier": "episodic",
    }
    with (
        patch("engine.memory_retrieval.search_events_bm25", return_value=decoy_hits),
        patch("engine.memory_retrieval.search_events_semantic", return_value=[needle_row]),
    ):
        rrf = _retrieve(session_id, GAUNTLET_QUERY, "rrf", k=3)
        legacy = _retrieve(session_id, GAUNTLET_QUERY, "legacy_fill", k=3)

    assert len(decoy_hits) >= 3
    assert needle_id in _ids(rrf, 3)
    assert needle_id not in _ids(legacy, 3)
    needle_row_out = next(row for row in rrf if int(row["id"]) == needle_id)
    assert needle_row_out.get("semantic_rank") == 1


def _seed_live_haystack(session_id: int) -> tuple[int, set[int], list[tuple[int, str]]]:
    """
    Live haystack: embed atmospheric noise + wrong passwords + needle.

    BM25 traps are logged for FTS saturation but intentionally not embedded so they
    stay lexical-only decoys. That matches the production case of FTS-indexed turns
    whose vec write failed/queued, and keeps the live embedder free to rank the
    paraphrase needle (dual-listed query-echo traps otherwise dominate Gemini).
    """
    pairs: list[tuple[int, str]] = []
    bait_ids: set[int] = set()

    for i in range(1, 31):
        text = _atmospheric(i)
        pairs.append((int(log_event(session_id, i, "turn", text)), text))

    turn = 40
    for text in WRONG_SECRETS[:3]:
        eid = int(log_event(session_id, turn, "turn", text))
        bait_ids.add(eid)
        pairs.append((eid, text))
        turn += 1

    for i in range(1, 6):
        # FTS-only: do not append to ``pairs`` (no embed).
        log_event(session_id, 100 + i, "turn", _bm25_index_trap(100 + i))

    needle_id = int(log_event(session_id, NEEDLE_TURN, "turn", NEEDLE_TEXT))
    pairs.append((needle_id, NEEDLE_TEXT))

    for i in range(51, 76):
        if i == NEEDLE_TURN:
            continue
        text = _atmospheric(i)
        pairs.append((int(log_event(session_id, i, "turn", text)), text))

    return needle_id, bait_ids, pairs


def _embed_all(pairs: list[tuple[int, str]]) -> None:
    for eid, text in pairs:
        _embed_and_store_event(eid, text)


def _vec_count() -> int:
    conn = get_db_connection()
    try:
        return int(conn.execute("SELECT COUNT(*) AS n FROM event_vec").fetchone()["n"])
    except Exception:
        return 0
    finally:
        conn.close()


@pytest.mark.slow
def test_gauntlet_live_haystack_rrf_beats_legacy_under_bm25_traps(fresh_db):
    """
    Live embedder: paraphrase needle among atmospheric noise + wrong passwords.

    Five FTS-only BM25 traps saturate legacy_fill without polluting sqlite-vec, so
    RRF can still promote the semantic watchword while legacy stays on lexical decoys.
    """
    _require_live_embedder()
    needle_id, bait_ids, pairs = _seed_live_haystack(GAUNTLET_SESSION)
    _embed_all(pairs)

    assert _vec_count() >= len(pairs) - 2

    bm25 = search_events_bm25(
        GAUNTLET_QUERY,
        GAUNTLET_SESSION,
        limit=15,
        current_turn=CURRENT_TURN,
    )
    semantic = search_events_semantic(GAUNTLET_QUERY, GAUNTLET_SESSION, limit=15)
    rrf = _retrieve(GAUNTLET_SESSION, GAUNTLET_QUERY, "rrf")
    legacy = _retrieve(GAUNTLET_SESSION, GAUNTLET_QUERY, "legacy_fill")

    bm25_top5 = _ids(bm25, TOP_K)
    rrf_top5 = _ids(rrf, TOP_K)
    legacy_top5 = _ids(legacy, TOP_K)
    sem_needle_rank = _rank(semantic, needle_id)
    rrf_needle_rank = _rank(rrf, needle_id)
    legacy_needle_rank = _rank(legacy, needle_id)

    print("\n=== Episodic retrieval gauntlet (live sqlite-vec) ===")
    print(f"  events embedded: {len(pairs)}  event_vec rows: {_vec_count()}")
    print(f"  query: {GAUNTLET_QUERY}")
    print(f"  needle_id={needle_id} turn={NEEDLE_TURN}")
    print(f"  BM25 top5={bm25_top5}  needle_rank={_rank(bm25, needle_id)}  pool={len(bm25)}")
    print(f"  semantic top5={_ids(semantic, TOP_K)}  needle_rank={sem_needle_rank}")
    print(f"  RRF top5={rrf_top5}  needle_rank={rrf_needle_rank}")
    print(f"  legacy top5={legacy_top5}  needle_rank={legacy_needle_rank}")

    assert len(bm25) >= TOP_K, "BM25 trap rows must saturate the lexical pool"
    assert needle_id not in bm25_top5, "needle must stay out of BM25 top-k (paraphrase wording)"
    assert sem_needle_rank is not None and sem_needle_rank <= 3, (
        f"semantic must rank watchword in top 3 among live distractors, got {sem_needle_rank}"
    )
    assert rrf_needle_rank is not None and rrf_needle_rank <= TOP_K
    assert needle_id in rrf_top5
    assert legacy_needle_rank is None or needle_id not in legacy_top5, (
        "legacy_fill must miss the needle when BM25 traps already fill the quota"
    )
    if rrf_top5[0] != needle_id:
        assert rrf_top5[0] not in bait_ids, "rank-1 must not be a competing wrong password"

    injectable = filter_episodic_hits_for_prompt(rrf)
    assert NEEDLE_TURN in injectable
    assert "cinder-nine" in injectable[NEEDLE_TURN]["content"]
