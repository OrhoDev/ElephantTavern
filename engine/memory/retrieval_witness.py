"""Witnessed episodic retrieval: RRF and BM25-first legacy fill."""

from __future__ import annotations

from typing import Any, Optional, Sequence

from engine.memory.retrieval_bm25 import _has_episodic_scope, cap_hits_to_current_turn
from engine.memory.retrieval_fuse import (
    candidate_limit,
    fuse_episodic_hits,
    prepare_episodic_lane,
    rerank_episodic_shortlist,
    shortlist_limit,
    _episodic_fuse_id,
)
from engine.memory.retrieval_semantic import (
    _filter_semantic,
    _search_semantic_witnessed_safe,
)

MEMORY_RETRIEVAL_MODE_RRF = "rrf"
MEMORY_RETRIEVAL_MODE_LEGACY_FILL = "legacy_fill"


def _memory_retrieval_mode(config: dict | None) -> str:
    cfg = config if isinstance(config, dict) else {}
    raw = cfg.get("memory_retrieval_mode")
    if not raw:
        te = cfg.get("token_economy")
        if isinstance(te, dict):
            raw = te.get("memory_retrieval_mode")
        if not raw:
            runtime = cfg.get("system_runtime")
            if isinstance(runtime, dict):
                nested = runtime.get("token_economy")
                if isinstance(nested, dict):
                    raw = nested.get("memory_retrieval_mode")
    mode = str(raw or MEMORY_RETRIEVAL_MODE_RRF).strip().lower()
    if mode in {MEMORY_RETRIEVAL_MODE_LEGACY_FILL, "legacy", "fill"}:
        return MEMORY_RETRIEVAL_MODE_LEGACY_FILL
    return MEMORY_RETRIEVAL_MODE_RRF


def _record_lane_debug(
    out_debug: dict | None,
    *,
    mode: str,
    bm25_rows: list[dict],
    semantic_rows: list[dict],
    fused_rows: list[dict],
    bm25_pre_filter: int | None = None,
    semantic_pre_filter: int | None = None,
    witness_dropped: int | None = None,
) -> None:
    if not isinstance(out_debug, dict):
        return
    out_debug["mode"] = mode
    out_debug["bm25_candidates"] = len(bm25_rows or [])
    out_debug["semantic_candidates"] = len(semantic_rows or [])
    out_debug["fused_count"] = len(fused_rows or [])
    if bm25_pre_filter is not None:
        out_debug["bm25_pre_filter"] = int(bm25_pre_filter)
    if semantic_pre_filter is not None:
        out_debug["semantic_pre_filter"] = int(semantic_pre_filter)
    if witness_dropped is not None:
        out_debug["witness_dropped"] = int(witness_dropped)


def _filter_witnessed_rows(
    rows: list[dict] | None,
    witness_name: str,
) -> list[dict]:
    """Re-check the pointed-to turn after milestone expansion.

    Witnessed BM25 SQL filters the ranking document. A milestone can list an NPC
    who is absent from the turn row; injection must follow the turn.
    """
    from engine.witness_utils import event_is_witnessed_by

    name = str(witness_name or "").strip()
    if not name:
        return []
    return [
        r
        for r in (rows or [])
        if isinstance(r, dict) and event_is_witnessed_by(r.get("witnesses_json"), name)
    ]


def _retrieve_witnessed_episodic_legacy_fill(
    query: str,
    session_id: int | None,
    witness_name: str,
    *,
    limit: int,
    config: dict | None,
    out_debug: dict | None,
    session_scope: Sequence[Any] | None = None,
    current_turn: Optional[int] = None,
) -> list[dict]:
    from engine.memory.retrieval import search_events_bm25_witnessed

    seen: set[str] = set()
    out: list[dict] = []
    bm25 = cap_hits_to_current_turn(
        _filter_witnessed_rows(
            prepare_episodic_lane(
                search_events_bm25_witnessed(
                    query,
                    session_id,
                    witness_name,
                    limit=limit,
                    current_turn=current_turn,
                    session_scope=session_scope,
                )
            ),
            witness_name,
        ),
        current_turn,
    )
    semantic: list[dict] = []

    def _absorb(src: str, rows: list[dict]) -> None:
        for row in rows:
            key = _episodic_fuse_id(row)
            if key is None or key in seen:
                continue
            seen.add(key)
            tagged = dict(row)
            tagged["source"] = src
            out.append(tagged)
            if len(out) >= limit:
                return

    _absorb("bm25", bm25)
    if len(out) < limit:
        semantic = _filter_witnessed_rows(
            prepare_episodic_lane(
                _filter_semantic(
                    _search_semantic_witnessed_safe(
                        query,
                        session_id,
                        witness_name,
                        limit=limit,
                        config=config,
                        session_scope=session_scope,
                        current_turn=current_turn,
                    ),
                    None,
                )
            ),
            witness_name,
        )
        _absorb("semantic", semantic)
    out = cap_hits_to_current_turn(out, current_turn)
    _record_lane_debug(
        out_debug,
        mode=MEMORY_RETRIEVAL_MODE_LEGACY_FILL,
        bm25_rows=bm25,
        semantic_rows=semantic,
        fused_rows=out,
    )
    return out


def retrieve_witnessed_episodic(
    query: str,
    session_id: int | None,
    witness_name: str,
    *,
    limit: int = 3,
    config: dict | None = None,
    out_debug: dict | None = None,
    session_scope: Sequence[Any] | None = None,
    current_turn: Optional[int] = None,
) -> list[dict]:
    """Witnessed episodic hits for NPC intent (RRF of BM25 + semantic)."""
    from engine.memory.retrieval import search_events_bm25_witnessed

    if not _has_episodic_scope(session_id, session_scope):
        _record_lane_debug(
            out_debug,
            mode=_memory_retrieval_mode(config),
            bm25_rows=[],
            semantic_rows=[],
            fused_rows=[],
        )
        return []
    if _memory_retrieval_mode(config) == MEMORY_RETRIEVAL_MODE_LEGACY_FILL:
        return _retrieve_witnessed_episodic_legacy_fill(
            query,
            session_id,
            witness_name,
            limit=limit,
            config=config,
            out_debug=out_debug,
            session_scope=session_scope,
            current_turn=current_turn,
        )

    pool = candidate_limit(limit_per_source=limit, total_limit=limit)
    bm25 = _filter_witnessed_rows(
        prepare_episodic_lane(
            search_events_bm25_witnessed(
                query,
                session_id,
                witness_name,
                limit=pool,
                current_turn=current_turn,
                session_scope=session_scope,
            )
        ),
        witness_name,
    )
    semantic = _filter_witnessed_rows(
        prepare_episodic_lane(
            _filter_semantic(
                _search_semantic_witnessed_safe(
                    query,
                    session_id,
                    witness_name,
                    limit=pool,
                    config=config,
                    session_scope=session_scope,
                    current_turn=current_turn,
                ),
                None,
            )
        ),
        witness_name,
    )
    fused = fuse_episodic_hits(
        bm25,
        semantic,
        total_limit=shortlist_limit(limit),
        semantic_only_cap=1,
    )
    fused = cap_hits_to_current_turn(fused, current_turn)
    fused = rerank_episodic_shortlist(query, fused, total_limit=limit)
    bm25 = cap_hits_to_current_turn(bm25, current_turn)
    semantic = cap_hits_to_current_turn(semantic, current_turn)
    _record_lane_debug(
        out_debug,
        mode=MEMORY_RETRIEVAL_MODE_RRF,
        bm25_rows=bm25,
        semantic_rows=semantic,
        fused_rows=fused,
    )
    return fused
