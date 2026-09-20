"""
Retrieve typed memory for narrator prompt injection.

Default episodic ranking is reciprocal rank fusion of BM25 (FTS5) and semantic
(sqlite-vec) candidates. Optional graph relation chains may append leftover slots.
Set ``memory_retrieval_mode: legacy_fill`` to restore BM25-first fill.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from engine.memory.schema import get_db_connection

logger = logging.getLogger(__name__)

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
    return _collapse_same_turn(expand_milestone_hits_to_turns(list(rows or [])))


def fuse_episodic_hits(
    bm25_rows: Sequence[Dict[str, Any]] | None,
    semantic_rows: Sequence[Dict[str, Any]] | None,
    *,
    total_limit: int,
    k: int = DEFAULT_RRF_K,
) -> List[Dict[str, Any]]:
    """
    Merge BM25 and semantic rows on ``(session_id, turn_number)``.

    Pointer expansion must run first so a milestone BM25 hit and a sqlite-vec
    turn hit are the same document. ``source`` is ``fused`` when both lanes
    listed that beat.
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

    fused = reciprocal_rank_fusion([bm25_ids, semantic_ids], k=k)
    out: List[Dict[str, Any]] = []
    for key, score in fused:
        row = dict(by_key[str(key)])
        br = bm25_rank.get(str(key))
        sr = semantic_rank.get(str(key))
        row["fusion_score"] = score
        row["bm25_rank"] = br
        row["semantic_rank"] = sr
        row["fusion_key"] = str(key)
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


# sqlite-vec - optional; degrades gracefully when Ollama / sqlite-vec unavailable
try:
    import sqlite_vec as _sqlite_vec
    _SQLITE_VEC_AVAILABLE = True
except ImportError:
    _sqlite_vec = None
    _SQLITE_VEC_AVAILABLE = False

# Embedding config (see engine.embedding for providers)

from engine.embedding import SQLITE_VEC_DIM, embed_text, embed_text_with_meta

EMBEDDING_DIM = SQLITE_VEC_DIM
OLLAMA_EMBED_MODEL = "nomic-embed-text"
OLLAMA_EMBED_TIMEOUT = 5.0

DEFAULT_MEMORY_DECAY_RATE = 0.05
MEMORY_RETRIEVAL_MODE_RRF = "rrf"
MEMORY_RETRIEVAL_MODE_LEGACY_FILL = "legacy_fill"

# sqlite-vec applies k globally before session/witness filters. Over-fetch so a
# busy engine.db (many saves) does not starve the current playthrough.
SEMANTIC_K_FLOOR = 64
SEMANTIC_K_MULT = 16
SEMANTIC_K_CAP = 512


def semantic_ann_k(limit: int) -> int:
    """How many ANN neighbors to pull before session/witness predicates."""
    want = max(int(limit or 0), 1)
    return min(SEMANTIC_K_CAP, max(SEMANTIC_K_FLOOR, want * SEMANTIC_K_MULT))


def _temporal_order_sql(current_turn: Optional[int], decay_rate: float) -> str:
    if current_turn is None:
        return "rank"
    ct = int(current_turn)
    dr = float(decay_rate)
    return (
        f"CASE WHEN COALESCE(e.memory_tier, 'episodic') = 'core' THEN rank "
        f"ELSE rank / (1.0 + {dr} * MAX(0, {ct} - COALESCE(e.turn_number, 0))) END"
    )


def _sanitize_fts_query(raw: str) -> str:
    import re as _re
    cleaned = _re.sub(r'[^\w\s]', ' ', raw.lower())
    reserved = {'and', 'or', 'not', 'near'}
    tokens = [t for t in cleaned.split() if t not in reserved and len(t) > 2]
    return ' '.join(tokens)


def normalize_session_scope(session_scope: Sequence[Any] | None) -> List[Tuple[int, int, int]]:
    """Coerce a lineage scope to ``(session_event_id, turn_start, turn_end)`` triples.

    Accepts triples, mappings, or ``LineageSegment`` objects so callers do not have
    to convert. Malformed segments are dropped rather than widening the scope.
    """
    out: List[Tuple[int, int, int]] = []
    for seg in session_scope or []:
        if isinstance(seg, dict):
            raw = (seg.get("session_event_id"), seg.get("turn_start"), seg.get("turn_end"))
        elif hasattr(seg, "session_event_id"):
            raw = (seg.session_event_id, seg.turn_start, seg.turn_end)
        else:
            try:
                sid, lo, hi = seg
            except (TypeError, ValueError):
                continue
            raw = (sid, lo, hi)
        try:
            sid_i, lo_i, hi_i = int(raw[0]), int(raw[1]), int(raw[2])
        except (TypeError, ValueError):
            continue
        if sid_i <= 0 or hi_i < lo_i:
            continue
        out.append((sid_i, max(0, lo_i), hi_i))
    return out


def _session_scope_clause(
    session_id: int | None,
    session_scope: Sequence[Any] | None,
    *,
    alias: str = "e",
) -> Tuple[str, List[Any]]:
    """Build the session predicate for episodic SQL.

    A branch stores only its own post-fork events, so scoping to a single session
    id would hide every turn it inherited. ``session_scope`` supplies the branch
    lineage as turn-disjoint segments; without it the query falls back to one
    unbounded session, and to no predicate at all when both are absent
    (standalone character mode searches everything).
    """
    segments = normalize_session_scope(session_scope)
    if segments:
        terms = [
            f"({alias}.session_id = ? AND COALESCE({alias}.turn_number, 0) BETWEEN ? AND ?)"
            for _ in segments
        ]
        params: List[Any] = []
        for sid, lo, hi in segments:
            params.extend([sid, lo, hi])
        return "AND (" + " OR ".join(terms) + ")", params
    if session_id is not None:
        return f"AND {alias}.session_id = ?", [int(session_id)]
    return "", []


def _has_episodic_scope(
    session_id: int | None,
    session_scope: Sequence[Any] | None,
) -> bool:
    """True when episodic SQL would be limited to one save or a lineage list.

    ``session_id=None`` with no scope historically scanned every row in
    ``events``. That is a cross-save leak from the narrator path. Low-level
    ``search_events_bm25`` still allows it; ``retrieve_memory_context`` does not.
    """
    if session_id is not None:
        try:
            return int(session_id) > 0
        except (TypeError, ValueError):
            return False
    return bool(normalize_session_scope(session_scope))


def search_events_bm25(
    query: str,
    session_id: int | None = None,
    limit: int = 5,
    *,
    current_turn: Optional[int] = None,
    decay_rate: float = DEFAULT_MEMORY_DECAY_RATE,
    session_scope: Sequence[Any] | None = None,
) -> list[dict]:
    """
    Search the event log using SQLite FTS5 BM25 ranking.
    session_id=None searches across all sessions (standalone character mode).
    Pass ``session_scope`` to read a branch's inherited ancestor turns as well.
    Returns empty list if query sanitizes to nothing.
    """
    sanitized = _sanitize_fts_query(query)
    if not sanitized:
        return []

    scope_sql, scope_params = _session_scope_clause(session_id, session_scope)
    conn = get_db_connection()
    order_expr = _temporal_order_sql(current_turn, decay_rate)
    try:
        rows = conn.execute(
            f"""
            SELECT
                e.id,
                e.turn_number,
                e.type,
                snippet(events_fts, -1, '**', '**', '...', 64) AS content,
                e.session_id,
                e.memory_tier,
                e.witnesses_json,
                rank
            FROM events_fts
            JOIN events e ON events_fts.rowid = e.id
            WHERE events_fts MATCH ?
              {scope_sql}
            ORDER BY {order_expr}
            LIMIT ?
            """,
            (sanitized, *scope_params, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning(f"BM25 search failed: {e}")
        return []
    finally:
        conn.close()


_WITNESS_FILTER_SQL = """
    AND (
        e.witnesses_json IS NULL
        OR EXISTS (
            SELECT 1 FROM json_each(e.witnesses_json) w
            WHERE lower(trim(w.value)) = lower(trim(?))
        )
    )
"""


def search_events_bm25_witnessed(
    query: str,
    session_id: int | None,
    witness_name: str,
    limit: int = 5,
    *,
    current_turn: Optional[int] = None,
    decay_rate: float = DEFAULT_MEMORY_DECAY_RATE,
    session_scope: Sequence[Any] | None = None,
) -> list[dict]:
    """BM25 episodic search scoped to events the witness attended."""
    sanitized = _sanitize_fts_query(query)
    witness = str(witness_name or "").strip()
    if not sanitized or not witness:
        return []

    scope_sql, scope_params = _session_scope_clause(session_id, session_scope)
    conn = get_db_connection()
    order_expr = _temporal_order_sql(current_turn, decay_rate)
    try:
        rows = conn.execute(
            f"""
            SELECT
                e.id,
                e.turn_number,
                e.type,
                snippet(events_fts, -1, '**', '**', '...', 64) AS content,
                e.session_id,
                e.memory_tier,
                e.witnesses_json,
                rank
            FROM events_fts
            JOIN events e ON events_fts.rowid = e.id
            WHERE events_fts MATCH ?
              {scope_sql}
              {_WITNESS_FILTER_SQL}
            ORDER BY {order_expr}
            LIMIT ?
            """,
            (sanitized, *scope_params, witness, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning(f"Witnessed BM25 search failed: {e}")
        return []
    finally:
        conn.close()


def get_embedding(text: str, config: dict | None = None) -> list[float] | None:
    """Generate embedding via configured provider (Ollama / OpenAI / Gemini / auto)."""
    return embed_text(text, config)


def _event_type_for_id(event_id: int) -> str:
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT type FROM events WHERE id = ?", (int(event_id),)).fetchone()
        return str(row["type"] or "").strip().lower() if row else ""
    except Exception:
        return ""
    finally:
        conn.close()


def _embed_and_store_event(event_id: int, content: str, config: dict | None = None) -> None:
    """
    Embed a canonical turn for sqlite-vec ANN.

    Milestones are BM25 ranking documents (pointer expansion). Embedding them
    duplicates HTTP cost and vec rows that join back to the same turn.
    ``event_embeddings.embedding`` stores float32 (same bytes as event_vec), not
    JSON float arrays.
    """
    if not content or not content.strip():
        return
    if _event_type_for_id(event_id) != "turn":
        return

    embedding, model_key = embed_text_with_meta(content, config)
    if embedding is None:
        logger.warning(
            "Skip embedding event %s: embedder returned no vector (%s)",
            event_id,
            model_key,
        )
        return

    blob = None
    if len(embedding) == EMBEDDING_DIM and _SQLITE_VEC_AVAILABLE and _sqlite_vec is not None:
        blob = _sqlite_vec.serialize_float32(embedding)
    elif len(embedding) != EMBEDDING_DIM:
        logger.warning(
            "Skip event_vec for event %s: dim %s != %s (%s)",
            event_id,
            len(embedding),
            EMBEDDING_DIM,
            model_key,
        )

    conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO event_embeddings
                (event_id, embedding, model, created_at)
            VALUES (?, ?, ?, unixepoch())
            """,
            (event_id, blob if blob is not None else b"", model_key),
        )
        if blob is not None:
            conn.execute(
                """
                INSERT OR IGNORE INTO event_vec (rowid, embedding)
                VALUES (?, ?)
                """,
                (event_id, blob),
            )
        conn.commit()
    except Exception as e:
        logger.warning(f"Failed to store embedding for event {event_id}: {e}")
    finally:
        conn.close()


def _search_events_semantic_rows(
    query: str,
    session_id: int | None,
    limit: int,
    config: dict | None,
    *,
    session_scope: Sequence[Any] | None = None,
    witness_name: str | None = None,
) -> list[dict]:
    """sqlite-vec ANN, then session/witness filters, then the caller's limit."""
    if not _SQLITE_VEC_AVAILABLE or _sqlite_vec is None:
        return []

    query_embedding = get_embedding(query, config)
    if query_embedding is None or len(query_embedding) != EMBEDDING_DIM:
        return []

    witness = str(witness_name or "").strip()
    if witness_name is not None and not witness:
        return []

    query_vec = _sqlite_vec.serialize_float32(query_embedding)
    scope_sql, scope_params = _session_scope_clause(session_id, session_scope, alias="m")
    knn = semantic_ann_k(limit)
    cap = max(int(limit or 0), 1)
    witness_sql = _WITNESS_FILTER_SQL if witness else ""
    params: list[Any] = [query_vec, knn, *scope_params]
    if witness:
        params.append(witness)
    params.append(cap)

    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT
                e.id,
                e.turn_number,
                e.type,
                e.content,
                e.session_id,
                e.witnesses_json,
                v.distance
            FROM event_vec v
            JOIN events m ON v.rowid = m.id
            JOIN events e ON e.session_id = m.session_id
                         AND e.turn_number = m.turn_number
                         AND e.type = 'turn'
            WHERE v.embedding MATCH ?
              AND k = ?
              {scope_sql}
              {witness_sql}
            ORDER BY v.distance
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning("Semantic search failed: %s", e)
        return []
    finally:
        conn.close()


def search_events_semantic(
    query: str,
    session_id: int | None = None,
    limit: int = 5,
    config: dict | None = None,
    *,
    session_scope: Sequence[Any] | None = None,
) -> list[dict]:
    """
    Search event log by semantic similarity via sqlite-vec.
    Returns empty list if the embedder or sqlite-vec is unavailable.

    sqlite-vec applies ``k`` before the session predicate. ``semantic_ann_k``
    over-fetches so other saves in engine.db cannot starve this session.
    """
    return _search_events_semantic_rows(
        query, session_id, limit, config, session_scope=session_scope
    )


def search_events_semantic_witnessed(
    query: str,
    session_id: int | None,
    witness_name: str,
    limit: int = 5,
    config: dict | None = None,
    *,
    session_scope: Sequence[Any] | None = None,
) -> list[dict]:
    """Semantic episodic search scoped to events the witness attended."""
    return _search_events_semantic_rows(
        query,
        session_id,
        limit,
        config,
        session_scope=session_scope,
        witness_name=witness_name,
    )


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
) -> None:
    if not isinstance(out_debug, dict):
        return
    out_debug["mode"] = mode
    out_debug["bm25_candidates"] = len(bm25_rows or [])
    out_debug["semantic_candidates"] = len(semantic_rows or [])
    out_debug["fused_count"] = len(fused_rows or [])


def _append_graph_hits(
    results: list[dict],
    seen_ids: set,
    *,
    active_entity_names: list[str] | None,
    total_limit: int,
) -> list[dict]:
    if not active_entity_names or len(results) >= total_limit:
        return results
    for entity_name in active_entity_names[:2]:
        chains = query_relations_recursive(entity_name, limit_depth=3, max_rows=4)
        for r in chains:
            pseudo_id = (
                f"graph_{r.get('start_name')}_{r.get('end_name')}_"
                f"{r.get('depth')}_{r.get('predicate')}"
            )
            if pseudo_id in seen_ids:
                continue
            strength = float(r.get("compounded_strength") or 0)
            results.append({
                'id': pseudo_id,
                'content': (
                    f"{r.get('chain')} (strength: {strength:.2f}, {r.get('valence', 'neutral')})"
                ),
                'source': 'graph',
                'turn_number': None,
                'type': 'relation',
            })
            seen_ids.add(pseudo_id)
            if len(results) >= total_limit:
                break
        if len(results) >= total_limit:
            break
    return results


def _budget_rag_min_score() -> float:
    try:
        from engine.model_config import load_budget_config

        return max(0.0, float(load_budget_config().rag_min_score or 0))
    except Exception:
        return 0.0


def _filter_semantic(rows: list[dict], min_score: float | None) -> list[dict]:
    threshold = _budget_rag_min_score() if min_score is None else max(0.0, float(min_score))
    return filter_semantic_hits(rows, threshold)


def _search_semantic_safe(
    query: str,
    session_id: int | None,
    *,
    limit: int,
    config: dict | None,
    session_scope: Sequence[Any] | None = None,
) -> list[dict]:
    try:
        return search_events_semantic(
            query,
            session_id,
            limit=limit,
            config=config,
            session_scope=session_scope,
        )
    except Exception as exc:
        logger.warning(f"Semantic retrieval skipped: {exc}")
        return []


def _search_semantic_witnessed_safe(
    query: str,
    session_id: int | None,
    witness_name: str,
    *,
    limit: int,
    config: dict | None,
    session_scope: Sequence[Any] | None = None,
) -> list[dict]:
    try:
        return search_events_semantic_witnessed(
            query,
            session_id,
            witness_name,
            limit=limit,
            config=config,
            session_scope=session_scope,
        )
    except Exception as exc:
        logger.warning(f"Witnessed semantic retrieval skipped: {exc}")
        return []


def _retrieve_witnessed_episodic_legacy_fill(
    query: str,
    session_id: int | None,
    witness_name: str,
    *,
    limit: int,
    config: dict | None,
    out_debug: dict | None,
    session_scope: Sequence[Any] | None = None,
) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    bm25 = _filter_witnessed_rows(
        prepare_episodic_lane(
            search_events_bm25_witnessed(
                query, session_id, witness_name, limit=limit, session_scope=session_scope
            )
        ),
        witness_name,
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
                    ),
                    None,
                )
            ),
            witness_name,
        )
        _absorb("semantic", semantic)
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
) -> list[dict]:
    """Witnessed episodic hits for NPC intent (RRF of BM25 + semantic)."""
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
        )

    pool = candidate_limit(limit_per_source=limit, total_limit=limit)
    bm25 = _filter_witnessed_rows(
        prepare_episodic_lane(
            search_events_bm25_witnessed(
                query, session_id, witness_name, limit=pool, session_scope=session_scope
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
                ),
                None,
            )
        ),
        witness_name,
    )
    fused = fuse_episodic_hits(bm25, semantic, total_limit=limit)
    _record_lane_debug(
        out_debug,
        mode=MEMORY_RETRIEVAL_MODE_RRF,
        bm25_rows=bm25,
        semantic_rows=semantic,
        fused_rows=fused,
    )
    return fused


def query_relations_graph(
    subject_name: str | None = None,
    predicate: str | None = None,
    object_name: str | None = None,
    min_strength: float = 0.0,
    valence: str | None = None,
    limit: int = 10,
) -> list[dict]:
    """
    Query the knowledge graph with optional filters. Any param can be None (wildcard).

    Examples:
        query_relations_graph(subject_name="player")
        query_relations_graph(object_name="player", valence="negative")
        query_relations_graph(predicate="knows_about", object_name="ledger")
    """
    conditions = ["r.superseded_by IS NULL"]
    params: list = []

    if subject_name:
        conditions.append("subject.name = ?")
        params.append(subject_name)
    if predicate:
        conditions.append("r.predicate = ?")
        params.append(predicate)
    if object_name:
        conditions.append("object.name = ?")
        params.append(object_name)
    if valence:
        conditions.append("r.valence = ?")
        params.append(valence)
    if min_strength > 0.0:
        conditions.append("r.strength >= ?")
        params.append(min_strength)

    params.append(limit)
    where_clause = " AND ".join(conditions)

    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT
                subject.name AS subject,
                r.predicate,
                object.name  AS object,
                r.strength,
                r.valence,
                r.memo
            FROM relations r
            JOIN entities subject ON r.subject_id = subject.id
            JOIN entities object  ON r.object_id  = object.id
            WHERE {where_clause}
            ORDER BY r.strength DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning(f"Graph query failed: {e}")
        return []
    finally:
        conn.close()


def query_relations_recursive(
    start_entity: str,
    limit_depth: int = 3,
    max_rows: int = 8,
) -> list[dict]:
    """
    N-hop relation traversal via WITH RECURSIVE.
    Returns human-readable chains with compounded strength (product, capped at 1.0).
    """
    start = str(start_entity or "").strip()
    if not start:
        return []
    depth = max(1, min(int(limit_depth or 3), 5))
    cap = max(1, int(max_rows or 8))

    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            WITH RECURSIVE chain AS (
                SELECT
                    s.name AS start_name,
                    o.name AS end_name,
                    r.predicate AS predicate,
                    r.valence AS valence,
                    1 AS depth,
                    s.name || ' --' || r.predicate || '--> ' || o.name AS chain,
                    r.strength AS compounded_strength,
                    '|' || s.name || '|' || o.name || '|' AS visited
                FROM relations r
                JOIN entities s ON r.subject_id = s.id
                JOIN entities o ON r.object_id = o.id
                WHERE s.name = ?
                  AND r.superseded_by IS NULL
                  
                UNION ALL
                
                SELECT
                    o.name AS start_name,
                    s.name AS end_name,
                    '<' || r.predicate || '--' AS predicate,
                    r.valence AS valence,
                    1 AS depth,
                    o.name || ' <--' || r.predicate || '-- ' || s.name AS chain,
                    r.strength AS compounded_strength,
                    '|' || o.name || '|' || s.name || '|' AS visited
                FROM relations r
                JOIN entities s ON r.subject_id = s.id
                JOIN entities o ON r.object_id = o.id
                WHERE o.name = ?
                  AND r.superseded_by IS NULL

                UNION ALL

                SELECT
                    c.start_name,
                    o.name AS end_name,
                    r.predicate,
                    r.valence,
                    c.depth + 1,
                    c.chain || ' --' || r.predicate || '--> ' || o.name,
                    CASE
                        WHEN (c.compounded_strength * r.strength) > 1.0 THEN 1.0
                        ELSE c.compounded_strength * r.strength
                    END,
                    c.visited || o.name || '|'
                FROM chain c
                JOIN entities mid ON mid.name = c.end_name
                JOIN relations r ON r.subject_id = mid.id AND r.superseded_by IS NULL
                JOIN entities o ON r.object_id = o.id
                WHERE c.depth < ?
                  AND instr(c.visited, '|' || o.name || '|') = 0

                UNION ALL

                SELECT
                    c.start_name,
                    s.name AS end_name,
                    '<' || r.predicate || '--' AS predicate,
                    r.valence,
                    c.depth + 1,
                    c.chain || ' <--' || r.predicate || '-- ' || s.name,
                    CASE
                        WHEN (c.compounded_strength * r.strength) > 1.0 THEN 1.0
                        ELSE c.compounded_strength * r.strength
                    END,
                    c.visited || s.name || '|'
                FROM chain c
                JOIN entities mid ON mid.name = c.end_name
                JOIN relations r ON r.object_id = mid.id AND r.superseded_by IS NULL
                JOIN entities s ON r.subject_id = s.id
                WHERE c.depth < ?
                  AND instr(c.visited, '|' || s.name || '|') = 0
            )
            SELECT start_name, end_name, predicate, valence, depth, chain, compounded_strength
            FROM chain
            ORDER BY compounded_strength DESC, depth ASC
            LIMIT ?
            """,
            (start, start, depth, depth, cap),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning(f"Recursive graph query failed: {e}")
        return []
    finally:
        conn.close()


def _lookup_turn_events(pairs: List[Tuple[Any, int]]) -> Dict[Tuple[int, int], Dict[str, Any]]:
    """Canonical ``type='turn'`` rows for milestone pointers. One query, not N."""
    from engine.memory.identity import coerce_scoped_session_id

    wanted: List[Tuple[int, int]] = []
    seen: set[Tuple[int, int]] = set()
    for session_id, turn_number in pairs:
        sid = coerce_scoped_session_id(session_id)
        if sid is None or turn_number <= 0:
            continue
        key = (int(sid), int(turn_number))
        if key in seen:
            continue
        seen.add(key)
        wanted.append(key)
    if not wanted:
        return {}
    placeholders = ",".join(["(?,?)"] * len(wanted))
    params: List[Any] = [item for pair in wanted for item in pair]
    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT e.id, e.turn_number, e.type, e.content, e.session_id, e.witnesses_json
            FROM events e
            INNER JOIN (
                SELECT session_id, turn_number, MAX(id) AS id
                FROM events
                WHERE type = 'turn'
                  AND (session_id, turn_number) IN ({placeholders})
                GROUP BY session_id, turn_number
            ) latest ON latest.id = e.id
            """,
            params,
        ).fetchall()
        return {(int(r["session_id"]), int(r["turn_number"])): dict(r) for r in rows}
    except Exception as exc:
        logger.warning("Turn pointer lookup failed: %s", exc)
        return {}
    finally:
        conn.close()


def expand_milestone_hits_to_turns(hits: List[Dict[str, Any]] | None) -> List[Dict[str, Any]]:
    """Replace ranking hits with the canonical ``type=turn`` quote, or drop them.

    Milestones are ranking documents only. BM25 turn hits are FTS snippets.
    Injection always uses the pointed-to ``events`` row. A missing turn
    (provisional / purged regen) drops a milestone and leaves a non-milestone
    row unchanged.
    """
    rows = [r for r in (hits or []) if isinstance(r, dict)]
    pairs: List[Tuple[Any, int]] = []
    for row in rows:
        try:
            turn_no = int(row.get("turn_number") or 0)
        except (TypeError, ValueError):
            continue
        if turn_no > 0:
            pairs.append((row.get("session_id"), turn_no))
    turns = _lookup_turn_events(pairs) if pairs else {}
    from engine.memory.identity import coerce_scoped_session_id

    out: List[Dict[str, Any]] = []
    for row in rows:
        kind = str(row.get("type") or "").strip().lower()
        try:
            turn_no = int(row.get("turn_number") or 0)
        except (TypeError, ValueError):
            turn_no = 0
        sid = coerce_scoped_session_id(row.get("session_id"))
        turn = turns.get((int(sid), turn_no)) if sid is not None and turn_no > 0 else None
        if turn:
            content = str(turn.get("content") or "").strip()
            if not content:
                if kind == "milestone":
                    continue
                out.append(row)
                continue
            expanded = dict(row)
            expanded["id"] = turn.get("id")
            expanded["type"] = "turn"
            expanded["content"] = content
            expanded["witnesses_json"] = turn.get("witnesses_json")
            expanded["session_id"] = turn.get("session_id", sid)
            expanded["turn_number"] = turn_no
            out.append(expanded)
            continue
        if kind == "milestone":
            continue
        out.append(row)
    return out


def _filter_scene_public_rows(
    rows: list[dict] | None,
    scene_names: list[str] | None,
) -> list[dict]:
    """Drop private episodic hits when a scene roster is supplied."""
    if scene_names is None:
        return list(rows or [])
    from engine.witness_utils import event_is_scene_public

    return [
        r
        for r in (rows or [])
        if event_is_scene_public(r.get("witnesses_json"), scene_names)
    ]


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


def scene_public_turn_numbers(
    turn_numbers: Sequence[Any] | None,
    *,
    session_id: int | None = None,
    session_scope: Sequence[Any] | None = None,
    scene_names: list[str] | None = None,
) -> set[int]:
    """Subset of ``turn_numbers`` the current scene is allowed to be reminded of.

    Session recall searches ``session_turns``, which stores narration text with no
    witness data, so the witness set is read back from the canonical ``events`` row
    for each turn. A turn with no event row is dropped when a scene roster is
    supplied: missing witness data must not become a public side channel. A turn
    with several rows is public only if all of them are. Query failure drops
    every turn: epistemic isolation fails closed.
    """
    wanted = set()
    for raw in turn_numbers or []:
        try:
            turn_no = int(raw)
        except (TypeError, ValueError):
            continue
        if turn_no > 0:
            wanted.add(turn_no)
    if not wanted or scene_names is None:
        return wanted

    scope_sql, scope_params = _session_scope_clause(session_id, session_scope)
    placeholders = ",".join("?" * len(wanted))
    ordered = sorted(wanted)
    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT e.turn_number, e.witnesses_json
            FROM events e
            WHERE e.type = 'turn'
              AND e.turn_number IN ({placeholders})
              {scope_sql}
            """,
            (*ordered, *scope_params),
        ).fetchall()
    except Exception as exc:
        logger.warning(f"Scene-public recall filter failed: {exc}")
        return set()
    finally:
        conn.close()

    from engine.witness_utils import event_is_scene_public

    verdict: Dict[int, bool] = {}
    for row in rows:
        try:
            turn_no = int(row["turn_number"] or 0)
        except (TypeError, ValueError):
            continue
        allowed = event_is_scene_public(row["witnesses_json"], scene_names)
        verdict[turn_no] = verdict.get(turn_no, True) and allowed
    return {turn_no for turn_no in wanted if verdict.get(turn_no, False)}


def enrich_session_recall_hits(
    save_session_id: str,
    rows: Sequence[Dict[str, Any]] | None,
) -> List[Dict[str, Any]]:
    """Replace FTS snippets with the canonical ``events`` turn quote when present.

    Session recall searches ``session_turns``. Lane B searches ``events``. The
    pointed-to turn row is the same quote both lanes should inject.
    """
    from engine.memory.identity import coerce_scoped_session_id, normalize_memory_event_id

    sid = coerce_scoped_session_id(normalize_memory_event_id(save_session_id))
    parsed: List[Tuple[Dict[str, Any], int]] = []
    pairs: List[Tuple[Any, int]] = []
    for raw in rows or []:
        if not isinstance(raw, dict):
            continue
        try:
            turn_no = int(raw.get("turn_no") or raw.get("turn_number") or 0)
        except (TypeError, ValueError):
            turn_no = 0
        parsed.append((dict(raw), turn_no))
        if sid is not None and turn_no > 0:
            pairs.append((sid, turn_no))
    turns = _lookup_turn_events(pairs) if pairs and sid is not None else {}
    out: List[Dict[str, Any]] = []
    for row, turn_no in parsed:
        tagged = dict(row)
        turn = turns.get((int(sid), turn_no)) if sid is not None and turn_no > 0 else None
        if turn:
            content = str(turn.get("content") or "").strip().replace("\n", " ")
            if content:
                tagged["snippet"] = content[:260]
            tagged["witnesses_json"] = turn.get("witnesses_json")
            tagged["event_id"] = turn.get("id")
            tagged["source"] = "session_recall+events"
        out.append(tagged)
    return out


def recall_hits_for_prompt(
    save_session_id: str,
    query: str,
    *,
    memory_session_id: int | None = None,
    scene_names: list[str] | None = None,
    session_scope: Sequence[Any] | None = None,
    injectable_turns: Iterable[Any] | None = None,
    limit: int = 3,
) -> List[Dict[str, Any]]:
    """Session-recall gap fill that shares Lane B's turn quote and witness rule."""
    from engine.session_store import search_session_turns

    cap = max(0, int(limit or 0))
    if cap <= 0:
        return []
    skip: set[int] = set()
    for raw in injectable_turns or []:
        try:
            turn_no = int(raw)
        except (TypeError, ValueError):
            continue
        if turn_no > 0:
            skip.add(turn_no)
    hits = search_session_turns(
        save_session_id,
        query,
        limit=cap + len(skip),
        exclude_turn_nos=skip or None,
    )
    if skip:
        hits = [h for h in hits if int(h.get("turn_no") or 0) not in skip]
    if scene_names is not None:
        allowed = scene_public_turn_numbers(
            [h.get("turn_no") for h in hits],
            session_id=memory_session_id,
            session_scope=session_scope,
            scene_names=scene_names,
        )
        hits = [h for h in hits if int(h.get("turn_no") or 0) in allowed]
    return hits[:cap]


def _retrieve_memory_context_legacy_fill(
    query: str,
    session_id: int | None,
    active_entity_names: list[str] | None,
    limit_per_source: int,
    total_limit: int,
    include_graph: bool,
    config: dict | None,
    *,
    current_turn: Optional[int],
    decay_rate: float,
    out_debug: dict | None,
    scene_names: list[str] | None = None,
    session_scope: Sequence[Any] | None = None,
) -> list[dict]:
    results: list[dict] = []
    seen_ids: set = set()
    semantic: list[dict] = []
    bm25: list[dict] = []

    if _has_episodic_scope(session_id, session_scope):
        bm25 = _filter_scene_public_rows(
            prepare_episodic_lane(
                search_events_bm25(
                    query,
                    session_id,
                    limit=limit_per_source,
                    current_turn=current_turn,
                    decay_rate=decay_rate,
                    session_scope=session_scope,
                )
            ),
            scene_names,
        )
        for r in bm25:
            key = _episodic_fuse_id(r)
            if key is None or key in seen_ids:
                continue
            r['source'] = 'bm25'
            results.append(r)
            seen_ids.add(key)

        if len(results) < total_limit:
            semantic = _filter_scene_public_rows(
                prepare_episodic_lane(
                    _filter_semantic(
                        _search_semantic_safe(
                            query,
                            session_id,
                            limit=limit_per_source,
                            config=config,
                            session_scope=session_scope,
                        ),
                        None,
                    )
                ),
                scene_names,
            )
            for r in semantic:
                key = _episodic_fuse_id(r)
                if key is None or key in seen_ids:
                    continue
                r['source'] = 'semantic'
                results.append(r)
                seen_ids.add(key)
                if len(results) >= total_limit:
                    break

    episodic = list(results)
    if include_graph:
        results = _append_graph_hits(
            results,
            seen_ids,
            active_entity_names=active_entity_names,
            total_limit=total_limit,
        )
    _record_lane_debug(
        out_debug,
        mode=MEMORY_RETRIEVAL_MODE_LEGACY_FILL,
        bm25_rows=bm25,
        semantic_rows=semantic,
        fused_rows=episodic,
    )
    return results[:total_limit]


def retrieve_memory_context(
    query: str,
    session_id: int | None = None,
    active_entity_names: list[str] | None = None,
    limit_per_source: int = 3,
    total_limit: int = 5,
    include_graph: bool = True,
    config: dict | None = None,
    *,
    current_turn: Optional[int] = None,
    decay_rate: float = DEFAULT_MEMORY_DECAY_RATE,
    out_debug: dict | None = None,
    min_score: float | None = None,
    scene_names: list[str] | None = None,
    session_scope: Sequence[Any] | None = None,
) -> list[dict]:
    """
    Rank-fused episodic retrieval: always-run BM25 + semantic, then optional graph.

    Reciprocal rank fusion orders canonical play beats ``(session_id, turn_number)``
    so a BM25 milestone pointer and a sqlite-vec turn hit collapse to one quote.
    Graph relation chains append only when ``include_graph`` is set and slots remain.

    Pass `include_graph=False` when the caller already injects an authoritative
    relations block (e.g. `[3] ACTIVE RELATIONS` in the narrator prompt) to
    avoid duplicating the same edges in `<memory_context>`.

    ``scene_names`` restricts episodic hits to scene-public rows (legacy NULL
    witnesses, or every current scene member listed). Graph hits are unfiltered.

    ``session_scope`` carries branch lineage so a forked playthrough still reads
    the ancestor turns it inherited; without it only ``session_id`` is searched.
    Episodic lanes are skipped when both are missing so a failed session resolve
    cannot dump every save into the narrator prompt. Graph fill still runs.
    """
    if _memory_retrieval_mode(config) == MEMORY_RETRIEVAL_MODE_LEGACY_FILL:
        return _retrieve_memory_context_legacy_fill(
            query,
            session_id,
            active_entity_names,
            limit_per_source,
            total_limit,
            include_graph,
            config,
            current_turn=current_turn,
            decay_rate=decay_rate,
            out_debug=out_debug,
            scene_names=scene_names,
            session_scope=session_scope,
        )

    pool = candidate_limit(limit_per_source=limit_per_source, total_limit=total_limit)
    if _has_episodic_scope(session_id, session_scope):
        bm25 = _filter_scene_public_rows(
            prepare_episodic_lane(
                search_events_bm25(
                    query,
                    session_id,
                    limit=pool,
                    current_turn=current_turn,
                    decay_rate=decay_rate,
                    session_scope=session_scope,
                )
            ),
            scene_names,
        )
        semantic = _filter_scene_public_rows(
            prepare_episodic_lane(
                _filter_semantic(
                    _search_semantic_safe(
                        query, session_id, limit=pool, config=config, session_scope=session_scope
                    ),
                    min_score,
                )
            ),
            scene_names,
        )
        results = fuse_episodic_hits(bm25, semantic, total_limit=total_limit)
    else:
        bm25 = []
        semantic = []
        results = []
    _record_lane_debug(
        out_debug,
        mode=MEMORY_RETRIEVAL_MODE_RRF,
        bm25_rows=bm25,
        semantic_rows=semantic,
        fused_rows=results,
    )

    if include_graph:
        seen_ids = {r.get("id") for r in results}
        results = _append_graph_hits(
            results,
            seen_ids,
            active_entity_names=active_entity_names,
            total_limit=total_limit,
        )
    return results[:total_limit]


def broaden_memory_query(plan: Dict[str, Any]) -> str:
    """Pick a broader query for a single corrective re-retrieve.

    Prefer ``recall_query`` when it differs from ``memory_query`` (drops history
    tail noise). Else fall back to ``primary_query``. Empty string = no broaden.
    """
    if not isinstance(plan, dict):
        return ""
    memory_q = str(plan.get("memory_query") or "").strip()
    recall_q = str(plan.get("recall_query") or "").strip()
    primary_q = str(plan.get("primary_query") or "").strip()
    if recall_q and recall_q != memory_q:
        return recall_q
    if primary_q and primary_q != memory_q:
        return primary_q
    return ""


def filter_episodic_hits_for_prompt(hits: List[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """Keep injectable episodic rows (same filter as ``<memory_context>`` assembly)."""
    by_turn: Dict[int, Dict[str, Any]] = {}
    for r in prepare_episodic_lane(hits):
        if not isinstance(r, dict):
            continue
        if str(r.get("source") or "") == "graph":
            continue
        if str(r.get("type") or "").strip().lower() not in {"", "turn", "action"}:
            continue
        turn_no = int(r.get("turn_number") or 0)
        if turn_no <= 0:
            continue
        content = str(r.get("content") or "").strip().replace("\n", " ")
        if not content or content.endswith("(No narration block returned.)"):
            continue
        prev = by_turn.get(turn_no)
        rid = int(r.get("id") or 0)
        prev_id = int((prev or {}).get("id") or 0)
        if prev is None or rid >= prev_id:
            by_turn[turn_no] = {**r, "content": content}
    return by_turn


def backfill_embeddings(batch_size: int = 50, config: dict | None = None) -> None:
    """
    Generate embeddings for all events that don't have one.
    Run once after deployment. Safe to run multiple times.
    """
    conn = get_db_connection()
    try:
        unembedded = conn.execute(
            """
            SELECT e.id, e.content
            FROM events e
            LEFT JOIN event_embeddings ee ON ee.event_id = e.id
            WHERE ee.id IS NULL
              AND e.type = 'turn'
              AND e.content IS NOT NULL
              AND trim(e.content) != ''
            """
        ).fetchall()
    finally:
        conn.close()

    total = len(unembedded)
    if total == 0:
        logger.info("No events to backfill.")
        return

    logger.info(f"Backfilling embeddings for {total} events...")
    for i, row in enumerate(unembedded):
        _embed_and_store_event(row['id'], row['content'], config)
        if (i + 1) % batch_size == 0:
            logger.info(f"  {i + 1}/{total} complete")

    logger.info("Backfill complete.")
