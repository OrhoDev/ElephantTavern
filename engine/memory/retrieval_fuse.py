"""Episodic RRF helpers: candidate pooling, rank fusion, and beat collapse."""

from __future__ import annotations

import re
from itertools import zip_longest
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

DEFAULT_RRF_K = 60


def candidate_limit(*, limit_per_source: int, total_limit: int) -> int:
    """How many rows to pull from each lane before fusion."""
    per = max(0, int(limit_per_source or 0))
    total = max(0, int(total_limit or 0))
    return max(per * 2, total * 3, 12)


def shortlist_limit(total_limit: int) -> int:
    """Over-fetch size for RRF before local shortlist rerank."""
    total = max(0, int(total_limit or 0))
    return max(total * 3, 16)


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


def _episodic_fuse_id(row: Dict[str, Any] | None) -> Optional[str]:
    """Canonical RRF key: one play beat, not one events row.

    BM25 may rank a milestone while sqlite-vec ranks the pointed-to turn. Those
    are different ``events.id`` values for the same ``(session_id, turn_number)``.
    """
    if not isinstance(row, dict):
        return None
    from engine.memory.identity import coerce_scoped_session_id

    sid = coerce_scoped_session_id(row.get("session_id"))
    try:
        turn = int(row.get("turn_number") or 0)
    except (TypeError, ValueError):
        turn = 0
    if sid is not None and turn > 0:
        return f"t:{int(sid)}:{turn}"
    eid = _row_event_id(row)
    if eid is None:
        return None
    return f"e:{eid}"


def _episodic_payload_rank(row: Dict[str, Any]) -> Tuple[int, int, int]:
    kind = str(row.get("type") or "").strip().lower()
    type_score = 2 if kind in {"turn", "action"} else 0
    content = str(row.get("content") or "")
    snippet_penalty = 1 if "**" in content else 0
    return (type_score, -snippet_penalty, len(content.strip()))


def _prefer_episodic_row(current: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, Any]:
    """Keep ranking metadata from both lanes; prefer the verbatim turn quote."""
    if _episodic_payload_rank(incoming) > _episodic_payload_rank(current):
        out = dict(current)
        out.update(incoming)
        return out
    return current


def _collapse_same_turn(rows: Sequence[Dict[str, Any]] | None) -> List[Dict[str, Any]]:
    """One BM25/semantic list entry per play beat (best rank wins)."""
    seen: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        key = _episodic_fuse_id(row)
        if key is None:
            continue
        if key not in seen:
            seen[key] = dict(row)
            order.append(key)
        else:
            seen[key] = _prefer_episodic_row(seen[key], row)
    return [seen[key] for key in order]


def prepare_episodic_lane(rows: Sequence[Dict[str, Any]] | None) -> List[Dict[str, Any]]:
    """Expand milestone pointers, then collapse duplicate beats in one ranked list."""
    from engine.memory.retrieval_prompt import expand_milestone_hits_to_turns

    return _collapse_same_turn(expand_milestone_hits_to_turns(list(rows or [])))


def fuse_episodic_hits(
    bm25_rows: Sequence[Dict[str, Any]] | None,
    semantic_rows: Sequence[Dict[str, Any]] | None,
    *,
    total_limit: int,
    k: int = DEFAULT_RRF_K,
    semantic_only_cap: Optional[int] = None,
    entity_rows: Sequence[Dict[str, Any]] | None = None,
    entity_only_cap: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    Merge BM25 and semantic rows on ``(session_id, turn_number)``.

    Pointer expansion must run first so a milestone BM25 hit and a sqlite-vec
    turn hit are the same document. ``source`` is ``fused`` when both lanes
    listed that beat. Semantic-only rows are capped when BM25 already has
    candidates (paraphrase rescue without distractor flood). Default cap is 1;
    callers may override via ``semantic_only_cap``. ``entity_rows`` are a third
    mention list; entity-only hits use the same one-slot cap.
    """
    cap = max(0, int(total_limit or 0))
    if cap <= 0:
        return []

    by_key: Dict[str, Dict[str, Any]] = {}
    bm25_ids: List[str] = []
    bm25_rank: Dict[str, int] = {}
    for rank, row in enumerate(bm25_rows or [], start=1):
        if not isinstance(row, dict):
            continue
        key = _episodic_fuse_id(row)
        if key is None:
            continue
        if key not in by_key:
            by_key[key] = dict(row)
        else:
            by_key[key] = _prefer_episodic_row(by_key[key], row)
        if key not in bm25_rank:
            bm25_rank[key] = rank
            bm25_ids.append(key)

    semantic_ids: List[str] = []
    semantic_rank: Dict[str, int] = {}
    for rank, row in enumerate(semantic_rows or [], start=1):
        if not isinstance(row, dict):
            continue
        key = _episodic_fuse_id(row)
        if key is None:
            continue
        if key not in by_key:
            by_key[key] = dict(row)
        else:
            by_key[key] = _prefer_episodic_row(by_key[key], row)
        if key not in semantic_rank:
            semantic_rank[key] = rank
            semantic_ids.append(key)

    entity_ids: List[str] = []
    entity_rank: Dict[str, int] = {}
    for rank, row in enumerate(entity_rows or [], start=1):
        if not isinstance(row, dict):
            continue
        key = _episodic_fuse_id(row)
        if key is None:
            continue
        if key not in by_key:
            by_key[key] = dict(row)
        else:
            by_key[key] = _prefer_episodic_row(by_key[key], row)
        if key not in entity_rank:
            entity_rank[key] = rank
            entity_ids.append(key)

    fused = reciprocal_rank_fusion([bm25_ids, semantic_ids, entity_ids], k=k)
    # Semantic-only slots are paraphrase rescue. Extra rows that tie BM25 chatter
    # would otherwise flood top-k with distractors; shortlist rerank truncates later.
    if semantic_only_cap is None:
        only_cap = 1 if bm25_ids else cap
    else:
        only_cap = max(0, int(semantic_only_cap))
        if not bm25_ids:
            only_cap = cap
    semantic_only_kept = 0
    entity_only_kept = 0
    out: List[Dict[str, Any]] = []
    for key, score in fused:
        row = dict(by_key[str(key)])
        br = bm25_rank.get(str(key))
        sr = semantic_rank.get(str(key))
        row["fusion_score"] = score
        er = entity_rank.get(str(key))
        row["bm25_rank"] = br
        row["semantic_rank"] = sr
        row["entity_rank"] = er
        row["fusion_key"] = str(key)
        lanes = sum(1 for rank in (br, sr, er) if rank is not None)
        if lanes >= 2:
            row["source"] = "fused"
        elif br is not None:
            row["source"] = "bm25"
        elif sr is not None:
            row["source"] = "semantic"
        else:
            row["source"] = "entity"
        if row["source"] == "semantic":
            if semantic_only_kept >= only_cap:
                continue
            semantic_only_kept += 1
        if row["source"] == "entity":
            if entity_only_cap is None:
                ent_cap = 1 if (bm25_ids or semantic_ids) else cap
            else:
                ent_cap = max(0, int(entity_only_cap))
                if not bm25_ids and not semantic_ids:
                    ent_cap = cap
            if entity_only_kept >= ent_cap:
                continue
            entity_only_kept += 1
        out.append(row)
        if len(out) >= cap:
            break
    return out


_RERANK_FUSION_W = 0.45
_RERANK_SEMANTIC_W = 0.35
_RERANK_OVERLAP_W = 0.20


def _query_content_overlap(query: str, content: str) -> float:
    q = re.sub(r"\s+", " ", str(query or "").strip().lower())
    c = re.sub(r"\s+", " ", str(content or "").strip().lower())
    return _snippet_overlap(q, c)


def rerank_episodic_shortlist(
    query: str,
    rows: Sequence[Dict[str, Any]] | None,
    *,
    total_limit: int,
) -> List[Dict[str, Any]]:
    """Blend fusion + semantic relevance + query overlap; cut to ``total_limit``.

    Dependency-free local rerank on the RRF shortlist. Not simulation truth —
    only prompt ranking. Empty / already-short lists pass through.
    """
    cap = max(0, int(total_limit or 0))
    if cap <= 0:
        return []
    items = [dict(r) for r in (rows or []) if isinstance(r, dict)]
    if not items:
        return []
    if len(items) <= cap:
        # Still stamp scores for diagnostics when already within budget.
        pass

    from engine.memory.retrieval_semantic import semantic_relevance

    fusion_vals: List[float] = []
    for row in items:
        try:
            fusion_vals.append(float(row.get("fusion_score") or 0.0))
        except (TypeError, ValueError):
            fusion_vals.append(0.0)
    f_min = min(fusion_vals) if fusion_vals else 0.0
    f_max = max(fusion_vals) if fusion_vals else 0.0
    f_span = f_max - f_min

    scored: List[Tuple[float, int, Dict[str, Any]]] = []
    for idx, row in enumerate(items):
        if f_span > 1e-12:
            fusion_n = (fusion_vals[idx] - f_min) / f_span
        else:
            fusion_n = 1.0 if fusion_vals else 0.0
        rel = semantic_relevance(row)
        semantic_n = float(rel) if rel is not None else 0.0
        if semantic_n < 0.0:
            semantic_n = 0.0
        elif semantic_n > 1.0:
            semantic_n = 1.0
        overlap_n = _query_content_overlap(query, str(row.get("content") or ""))
        score = (
            _RERANK_FUSION_W * fusion_n
            + _RERANK_SEMANTIC_W * semantic_n
            + _RERANK_OVERLAP_W * overlap_n
        )
        out = dict(row)
        out["rerank_score"] = score
        scored.append((score, idx, out))

    scored.sort(key=lambda t: (-t[0], t[1]))
    return [row for _, _, row in scored[:cap]]


def add_meaning_matches(
    results: Sequence[Dict[str, Any]],
    semantic_rows: Sequence[Dict[str, Any]] | None,
    extra: int,
    note_rows: Sequence[Dict[str, Any]] | None = None,
) -> List[Dict[str, Any]]:
    """Add the ``extra`` closest scenes by meaning that the cut left out.

    Half of them come from notes about single facts, the rest from whole scenes. They
    alternate with the scenes that were kept, so neither kind goes first when the
    prompt has no room for all of them.

    Any shared word outranks a scene that only means the same thing, so a question
    asked in other words lost the right scene after the search had found it.
    """
    kept = list(results or [])
    have = {_episodic_fuse_id(row) for row in kept}
    out: List[Dict[str, Any]] = []
    target = max(0, int(extra or 0))
    for rows, stop in ((note_rows, target - target // 2), (semantic_rows, target)):
        for row in rows or []:
            if len(out) >= stop:
                break
            key = _episodic_fuse_id(row)
            if key is None or key in have:
                continue
            have.add(key)
            out.append({**row, "source": "semantic"})
    return [row for pair in zip_longest(kept, out) for row in pair if row is not None]


def _window_row_key(row: Dict[str, Any]) -> str:
    turn = row.get("turn_number")
    if turn is not None and str(turn).strip() != "":
        return f"turn:{row.get('session_id')}:{turn}"
    ident = row.get("id")
    if ident is not None and str(ident).strip() != "":
        return f"id:{ident}"
    return f"content:{_snippet_norm(row)}"


def _snippet_norm(row: Dict[str, Any]) -> str:
    return re.sub(r"\s+", " ", str(row.get("content") or "").strip().lower())


def _snippet_overlap(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 1.0
    left = set(a.split())
    right = set(b.split())
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def merge_retrieval_windows(
    current_rows: Sequence[Dict[str, Any]] | None,
    recent_rows: Sequence[Dict[str, Any]] | None,
    *,
    total_limit: int,
    overlap_threshold: float = 0.72,
) -> List[Dict[str, Any]]:
    """Current-window hits fill the budget. Recent hits only take leftover slots.

    One row per turn. A recent snippet that restates a kept beat is dropped.
    """
    cap = max(0, int(total_limit or 0))
    if cap <= 0:
        return []
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()

    def _consider(row: Dict[str, Any], *, filler: bool) -> None:
        key = _window_row_key(row)
        if key in seen:
            return
        snippet = _snippet_norm(row)
        if filler and snippet:
            for kept in out:
                if _snippet_overlap(snippet, _snippet_norm(kept)) >= overlap_threshold:
                    return
        seen.add(key)
        marked = dict(row)
        marked["retrieval_window"] = "recent" if filler else "current"
        out.append(marked)

    for row in current_rows or []:
        if len(out) >= cap:
            break
        if isinstance(row, dict):
            _consider(row, filler=False)
    for row in recent_rows or []:
        if len(out) >= cap:
            break
        if isinstance(row, dict):
            _consider(row, filler=True)
    return out
