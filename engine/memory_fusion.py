"""
Reciprocal rank fusion for episodic BM25 + semantic lists.

Ranks (not raw BM25 scores or cosine distances) are combined so lexical FTS and
sqlite-vec can vote without pretending those scores share a scale. This is not a
vector database; it is two SQLite indexes fused into one ordered candidate list.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

DEFAULT_RRF_K = 60


def candidate_limit(*, limit_per_source: int, total_limit: int) -> int:
    """How many rows to pull from each lane before fusion."""
    per = max(0, int(limit_per_source or 0))
    total = max(0, int(total_limit or 0))
    return max(per * 2, total * 3, 12)


def _stable_id(value: Any) -> Optional[Any]:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    raw = str(value).strip()
    if not raw:
        return None
    if raw.isdigit():
        n = int(raw)
        return n if n > 0 else None
    return raw


def reciprocal_rank_fusion(
    lists: Sequence[Iterable[Any]],
    *,
    k: int = DEFAULT_RRF_K,
) -> List[Tuple[Any, float]]:
    """
    Standard RRF: score(d) = Σ 1 / (k + rank) across ranked lists.

    ``rank`` is 1-based. Ties keep first-seen order. Empty lists contribute nothing.
    """
    k = max(1, int(k or DEFAULT_RRF_K))
    scores: Dict[Any, float] = {}
    first_seen: Dict[Any, int] = {}
    order = 0
    for ranked in lists:
        for rank, raw_id in enumerate(ranked, start=1):
            doc_id = _stable_id(raw_id)
            if doc_id is None:
                continue
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank)
            if doc_id not in first_seen:
                first_seen[doc_id] = order
            order += 1
    return sorted(scores.items(), key=lambda item: (-item[1], first_seen[item[0]]))


def _row_event_id(row: Dict[str, Any]) -> Optional[int]:
    try:
        n = int(row.get("id"))
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def fuse_episodic_hits(
    bm25_rows: Sequence[Dict[str, Any]] | None,
    semantic_rows: Sequence[Dict[str, Any]] | None,
    *,
    total_limit: int,
    k: int = DEFAULT_RRF_K,
) -> List[Dict[str, Any]]:
    """
    Merge BM25 and semantic event rows on integer ``id``.

    ``source`` is ``fused`` when both lanes listed the event, otherwise the lane name.
    """
    cap = max(0, int(total_limit or 0))
    if cap <= 0:
        return []

    by_id: Dict[int, Dict[str, Any]] = {}
    bm25_ids: List[int] = []
    bm25_rank: Dict[int, int] = {}
    for rank, row in enumerate(bm25_rows or [], start=1):
        if not isinstance(row, dict):
            continue
        eid = _row_event_id(row)
        if eid is None:
            continue
        if eid not in by_id:
            by_id[eid] = dict(row)
        if eid not in bm25_rank:
            bm25_rank[eid] = rank
            bm25_ids.append(eid)

    semantic_ids: List[int] = []
    semantic_rank: Dict[int, int] = {}
    for rank, row in enumerate(semantic_rows or [], start=1):
        if not isinstance(row, dict):
            continue
        eid = _row_event_id(row)
        if eid is None:
            continue
        if eid not in by_id:
            by_id[eid] = dict(row)
        if eid not in semantic_rank:
            semantic_rank[eid] = rank
            semantic_ids.append(eid)

    fused = reciprocal_rank_fusion([bm25_ids, semantic_ids], k=k)
    out: List[Dict[str, Any]] = []
    for eid, score in fused:
        if not isinstance(eid, int):
            continue
        row = dict(by_id[eid])
        br = bm25_rank.get(eid)
        sr = semantic_rank.get(eid)
        row["fusion_score"] = score
        row["bm25_rank"] = br
        row["semantic_rank"] = sr
        if br is not None and sr is not None:
            row["source"] = "fused"
        elif br is not None:
            row["source"] = "bm25"
        else:
            row["source"] = "semantic"
        out.append(row)
        if len(out) >= cap:
            break
    return out


def semantic_relevance(row: Dict[str, Any] | None) -> Optional[float]:
    """Map a semantic hit to 0-1 relevance. sqlite-vec MATCH distance is lower-better."""
    if not isinstance(row, dict):
        return None
    raw_score = row.get("score")
    if raw_score is not None and row.get("distance") is None:
        try:
            return float(raw_score)
        except (TypeError, ValueError):
            return None
    dist = row.get("distance")
    if dist is None:
        return None
    try:
        d = float(dist)
    except (TypeError, ValueError):
        return None
    if d < 0:
        return None
    return 1.0 / (1.0 + d)


def filter_semantic_hits(
    rows: Sequence[Dict[str, Any]] | None,
    min_score: float,
) -> List[Dict[str, Any]]:
    """Drop semantic hits below ``rag_min_score``. Rows without a score pass through."""
    threshold = float(min_score or 0)
    out: List[Dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        rel = semantic_relevance(row)
        if rel is None or threshold <= 0 or rel >= threshold:
            out.append(row)
    return out
