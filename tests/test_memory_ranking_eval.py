"""Head-to-head ranking eval: RRF vs legacy_fill, plus NCE lore recall.

This does not claim live-LLM play got better. It measures retrieval:
episodic recall@k / MRR for fused vs fill, and whether Ashfall lore still
activates on paraphrase prompts (NCE, unchanged by RRF).
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from unittest.mock import patch

from engine.embedding import SQLITE_VEC_DIM, embed_text
from engine.memory.retrieval import (
    _embed_and_store_event,
    retrieve_memory_context,
    search_events_semantic,
)
from engine.memory_store import get_db_connection, log_event
from engine.nce.compiler import compile_world, deserialize_entries
from engine.nce.engine import NceEngine
from engine.nce.models import NceConfig

_TOKEN = re.compile(r"[a-z0-9]+")
_ALIASES = {
    "combination": ("code", "vault", "password"),
    "code": ("combination", "password", "vault"),
    "vault": ("steel", "door", "safe", "combination"),
    "steel": ("vault",),
    "door": ("vault", "safe"),
    "password": ("code", "combination"),
    "coughing": ("ash-lung", "ash", "lung"),
    "rites": ("ash-rite", "ash", "ember-salt"),
}


def _tokens(text: str) -> set[str]:
    return {m.group(0) for m in _TOKEN.finditer((text or "").lower()) if len(m.group(0)) > 2}


def _expand(text: str) -> set[str]:
    toks = _tokens(text)
    out = set(toks)
    for tok in toks:
        out.update(_ALIASES.get(tok, ()))
    return out


def _overlap(query: str, content: str) -> float:
    q, d = _expand(query), _expand(content)
    if not q or not d:
        return 0.0
    return len(q & d) / math.sqrt(len(q) * len(d))


def _semantic_standin(query: str, session_id: int | None, limit: int = 5, config=None, **_kwargs):
    """Meaning-aware lexical stand-in for sqlite-vec (no live embedder required)."""
    conn = get_db_connection()
    try:
        if session_id is None:
            rows = conn.execute(
                "SELECT id, turn_number, type, content FROM events"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, turn_number, type, content FROM events WHERE session_id = ?",
                (session_id,),
            ).fetchall()
    finally:
        conn.close()
    ranked = []
    for row in rows:
        item = dict(row)
        score = _overlap(query, str(item.get("content") or ""))
        if score <= 0:
            continue
        item["distance"] = 1.0 - score
        ranked.append(item)
    ranked.sort(key=lambda item: item["distance"])
    return ranked[: max(1, int(limit))]


def _ids_at_k(hits: list[dict], k: int) -> list[int]:
    out: list[int] = []
    for row in hits[:k]:
        try:
            out.append(int(row["id"]))
        except (TypeError, ValueError):
            continue
    return out


def _recall_at_k(hits: list[dict], must_ids: set[int], k: int) -> float:
    if not must_ids:
        return 0.0
    got = set(_ids_at_k(hits, k))
    return len(got & must_ids) / len(must_ids)


def _mrr(hits: list[dict], must_ids: set[int]) -> float:
    for rank, eid in enumerate(_ids_at_k(hits, 20), start=1):
        if eid in must_ids:
            return 1.0 / rank
    return 0.0


def _retrieve(query: str, session_id: int, *, mode: str, k: int = 5) -> list[dict]:
    return retrieve_memory_context(
        query,
        session_id=session_id,
        limit_per_source=k,
        total_limit=k,
        include_graph=False,
        config={"memory_retrieval_mode": mode},
    )


def test_rrf_beats_legacy_fill_on_paraphrase_quota(fresh_db):
    """BM25 can fill with query-token chatter; RRF still surfaces the vault fact."""
    session_id = 501
    for i in range(1, 13):
        log_event(
            session_id,
            i,
            "turn",
            (
                "What was the secret combination for the steel door chatter "
                f"at the tavern weather market number {i}."
            ),
        )
    needle_id = log_event(
        session_id,
        50,
        "turn",
        "The vault code is 4-8-15-16-23-42.",
    )
    query = "What was the secret combination for the steel door?"
    must = {int(needle_id)}
    from engine.memory.retrieval import search_events_bm25

    noise_hits = search_events_bm25(query, session_id, limit=12)
    assert len(noise_hits) >= 5
    needle_row = {
        "id": needle_id,
        "content": "The vault code is 4-8-15-16-23-42.",
        "turn_number": 50,
        "type": "turn",
    }

    with (
        patch("engine.memory.retrieval.search_events_bm25", return_value=noise_hits),
        patch("engine.memory.retrieval.search_events_semantic", return_value=[needle_row]),
    ):
        rrf = _retrieve(query, session_id, mode="rrf")
        legacy = _retrieve(query, session_id, mode="legacy_fill")

    rrf_r5 = _recall_at_k(rrf, must, 5)
    legacy_r5 = _recall_at_k(legacy, must, 5)
    print("\n[episodic paraphrase under BM25 quota]")
    print(f"  RRF        recall@5={rrf_r5:.2f}  mrr={_mrr(rrf, must):.2f}  ids={_ids_at_k(rrf, 5)}")
    print(f"  legacy_fill recall@5={legacy_r5:.2f}  mrr={_mrr(legacy, must):.2f}  ids={_ids_at_k(legacy, 5)}")
    assert rrf_r5 == 1.0
    assert legacy_r5 == 0.0
    assert _mrr(rrf, must) >= 0.2


def test_lexical_needle_recalled_by_both_modes(fresh_db):
    session_id = 502
    for i in range(1, 8):
        log_event(session_id, i, "turn", f"The weather at the market tavern stayed damp number {i}.")
    needle_id = log_event(session_id, 20, "turn", "The vault code is 4-8-15-16-23-42. Keep it safe.")
    query = "vault code"
    must = {int(needle_id)}

    with patch("engine.memory.retrieval.search_events_semantic", side_effect=_semantic_standin):
        rrf = _retrieve(query, session_id, mode="rrf")
        legacy = _retrieve(query, session_id, mode="legacy_fill")

    print("\n[episodic lexical hit]")
    print(f"  RRF         recall@5={_recall_at_k(rrf, must, 5):.2f}  mrr={_mrr(rrf, must):.2f}")
    print(f"  legacy_fill recall@5={_recall_at_k(legacy, must, 5):.2f}  mrr={_mrr(legacy, must):.2f}")
    assert _recall_at_k(rrf, must, 5) == 1.0
    assert _recall_at_k(legacy, must, 5) == 1.0


def test_dual_listed_needle_ranks_ahead_of_single_lane_noise():
    from engine.memory.retrieval import fuse_episodic_hits

    noise = [
        {"id": i, "content": f"tavern weather {i}", "turn_number": i, "type": "turn"}
        for i in range(1, 6)
    ]
    needle = {"id": 99, "content": "vault code 4-8-15-16-23-42", "turn_number": 40, "type": "turn"}
    # Needle is mid-pack lexically but #1 semantically; fillers are BM25-only.
    bm25 = noise[:2] + [needle] + noise[2:]
    semantic = [needle]
    fused = fuse_episodic_hits(bm25, semantic, total_limit=5)
    print("\n[RRF dual-listed vs single-lane]")
    print(f"  fused ids={[row['id'] for row in fused]} sources={[row['source'] for row in fused]}")
    assert fused[0]["id"] == 99
    assert fused[0]["source"] == "fused"


def test_ashfall_nce_lore_paraphrase_recall():
    """Lore/context awareness lives in NCE, not episodic RRF. Confirm it still fires."""
    world = Path("worlds/ashfall_crossing")
    payload = compile_world(world)
    entries, chunks, graph = deserialize_entries(payload)
    engine = NceEngine(world, entries, chunks, graph, NceConfig(scan_depth=6))

    cases = [
        {
            "name": "ash_lung_cough",
            "prompt": "Why is everyone coughing after using the rites?",
            "scene": "Caldera Rim",
            "needles": ("ash-lung", "ash lung", "stamina"),
        },
        {
            "name": "ember_market_salt",
            "prompt": "Where do they sell ember-salt by the pinch?",
            "scene": "Ember Market",
            "needles": ("ember-salt", "pinch", "ember market"),
        },
        {
            "name": "guild_gray_sash",
            "prompt": "Who wears gray sashes and takes the tolls?",
            "scene": "Crossing Gate",
            "needles": ("ash guild", "gray sash", "toll"),
        },
        {
            "name": "crossing_gate_entry",
            "prompt": "Is this the only legal way into town?",
            "scene": "Crossing Gate",
            "needles": ("crossing gate", "legal entry", "toll"),
        },
    ]

    hits = 0
    print("\n[NCE lore paraphrase — Ashfall Crossing]")
    for case in cases:
        result = engine.run_turn(
            history=[f"Player: {case['prompt']}"],
            scene=case["scene"],
            extras=[case["prompt"]],
        )
        blob = " ".join(
            [
                result.world_block or "",
                result.immediate_block or "",
                result.context_block or "",
                " ".join(
                    " ".join(
                        [
                            str(row.get("title") or ""),
                            str(row.get("entry_id") or ""),
                            str(row.get("snippet") or ""),
                        ]
                    )
                    for row in (result.debug or {}).get("selected") or []
                    if isinstance(row, dict)
                ),
            ]
        ).lower()
        found = any(needle in blob for needle in case["needles"])
        titles = [
            str(row.get("title") or row.get("entry_id") or "?")
            for row in (result.debug or {}).get("selected") or []
            if isinstance(row, dict)
        ]
        print(f"  {case['name']}: {'HIT' if found else 'MISS'}  selected={titles[:5]}")
        if found:
            hits += 1

    assert hits >= 3, f"expected Ashfall lore to fire on most paraphrases, got {hits}/4"


def test_ranking_eval_scoreboard(fresh_db):
    """Print a compact RRF vs legacy scoreboard for the three episodic contracts."""
    rows = []

    session_id = 601
    for i in range(1, 13):
        log_event(
            session_id,
            i,
            "turn",
            (
                "What was the secret combination for the steel door chatter "
                f"at the tavern weather market number {i}."
            ),
        )
    paraphrase_id = log_event(session_id, 50, "turn", "The vault code is 4-8-15-16-23-42.")
    from engine.memory.retrieval import search_events_bm25

    noise_hits = search_events_bm25(
        "What was the secret combination for the steel door?", session_id, limit=12
    )
    needle_row = {
        "id": paraphrase_id,
        "content": "The vault code is 4-8-15-16-23-42.",
        "turn_number": 50,
        "type": "turn",
    }
    with (
        patch("engine.memory.retrieval.search_events_bm25", return_value=noise_hits),
        patch("engine.memory.retrieval.search_events_semantic", return_value=[needle_row]),
    ):
        rrf = _retrieve("What was the secret combination for the steel door?", session_id, mode="rrf")
        legacy = _retrieve(
            "What was the secret combination for the steel door?", session_id, mode="legacy_fill"
        )
    rows.append(("paraphrase_under_quota", {int(paraphrase_id)}, rrf, legacy))

    session_id = 602
    for i in range(1, 8):
        log_event(session_id, i, "turn", f"The weather at the market tavern stayed damp number {i}.")
    lexical_id = log_event(session_id, 20, "turn", "The vault code is 4-8-15-16-23-42. Keep it safe.")
    with patch("engine.memory.retrieval.search_events_semantic", side_effect=_semantic_standin):
        rrf = _retrieve("vault code", session_id, mode="rrf")
        legacy = _retrieve("vault code", session_id, mode="legacy_fill")
    rows.append(("lexical_vault_code", {int(lexical_id)}, rrf, legacy))

    print("\n=== Episodic ranking scoreboard (k=5) ===")
    print(f"{'case':<28} {'rrf@5':>6} {'leg@5':>6} {'rrf_mrr':>8} {'leg_mrr':>8}")
    rrf_wins = 0
    ties = 0
    for name, must, rrf_hits, legacy_hits in rows:
        r5 = _recall_at_k(rrf_hits, must, 5)
        l5 = _recall_at_k(legacy_hits, must, 5)
        rm = _mrr(rrf_hits, must)
        lm = _mrr(legacy_hits, must)
        print(f"{name:<28} {r5:6.2f} {l5:6.2f} {rm:8.2f} {lm:8.2f}")
        if r5 > l5 or rm > lm:
            rrf_wins += 1
        elif r5 == l5 and abs(rm - lm) < 1e-9:
            ties += 1
    assert rrf_wins >= 1
    assert ties >= 1


def test_real_sqlite_vec_paraphrase_recall(fresh_db):
    """If a local embedder is up, confirm sqlite-vec can surface a paraphrase needle."""
    probe = embed_text("vault combination")
    if probe is None or len(probe) != SQLITE_VEC_DIM:
        import pytest

        pytest.skip("embedder unavailable or wrong dimension")

    session_id = 701
    for i in range(1, 13):
        text = f"The weather at the market tavern stayed damp number {i}."
        eid = log_event(session_id, i, "turn", text)
        _embed_and_store_event(eid, text)
    needle = "The steel-door password is 4-8-15-16-23-42. Keep it safe."
    needle_id = int(log_event(session_id, 40, "turn", needle))
    _embed_and_store_event(needle_id, needle)

    query = "What was the vault combination?"
    semantic = search_events_semantic(query, session_id, limit=8)
    rrf = _retrieve(query, session_id, mode="rrf")
    legacy = _retrieve(query, session_id, mode="legacy_fill")
    must = {needle_id}

    print("\n[real sqlite-vec paraphrase]")
    print(f"  semantic ids={[row.get('id') for row in semantic]}")
    print(f"  RRF         recall@5={_recall_at_k(rrf, must, 5):.2f}  mrr={_mrr(rrf, must):.2f}  ids={_ids_at_k(rrf, 5)}")
    print(f"  legacy_fill recall@5={_recall_at_k(legacy, must, 5):.2f}  mrr={_mrr(legacy, must):.2f}  ids={_ids_at_k(legacy, 5)}")

    sem_ids = [int(row["id"]) for row in semantic if row.get("id") is not None]
    assert sem_ids, "sqlite-vec returned no rows despite a live embedder"
    assert needle_id in sem_ids
    assert _recall_at_k(rrf, must, 5) == 1.0
    assert _recall_at_k(legacy, must, 5) == 1.0
