"""
Retrieve typed memory for narrator prompt injection.

Default episodic ranking is reciprocal rank fusion of BM25 (FTS5) and semantic
(sqlite-vec) candidates. Optional graph relation chains may append leftover slots.
Set ``memory_retrieval_mode: legacy_fill`` to restore BM25-first fill.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional

from engine.memory_fusion import candidate_limit, fuse_episodic_hits
from engine.memory_store import get_db_connection

logger = logging.getLogger(__name__)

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


def search_events_bm25(
    query: str,
    session_id: int | None = None,
    limit: int = 5,
    *,
    current_turn: Optional[int] = None,
    decay_rate: float = DEFAULT_MEMORY_DECAY_RATE,
) -> list[dict]:
    """
    Search the event log using SQLite FTS5 BM25 ranking.
    session_id=None searches across all sessions (standalone character mode).
    Returns empty list if query sanitizes to nothing.
    """
    sanitized = _sanitize_fts_query(query)
    if not sanitized:
        return []

    conn = get_db_connection()
    order_expr = _temporal_order_sql(current_turn, decay_rate)
    try:
        if session_id is not None:
            rows = conn.execute(
                f"""
                SELECT
                    e.id,
                    e.turn_number,
                    e.type,
                    snippet(events_fts, -1, '**', '**', '...', 64) AS content,
                    e.session_id,
                    e.memory_tier,
                    rank
                FROM events_fts
                JOIN events e ON events_fts.rowid = e.id
                WHERE events_fts MATCH ?
                  AND e.session_id = ?
                ORDER BY {order_expr}
                LIMIT ?
                """,
                (sanitized, session_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                f"""
                SELECT
                    e.id,
                    e.turn_number,
                    e.type,
                    snippet(events_fts, -1, '**', '**', '...', 64) AS content,
                    e.session_id,
                    e.memory_tier,
                    rank
                FROM events_fts
                JOIN events e ON events_fts.rowid = e.id
                WHERE events_fts MATCH ?
                ORDER BY {order_expr}
                LIMIT ?
                """,
                (sanitized, limit),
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
) -> list[dict]:
    """BM25 episodic search scoped to events the witness attended."""
    sanitized = _sanitize_fts_query(query)
    witness = str(witness_name or "").strip()
    if not sanitized or not witness:
        return []

    conn = get_db_connection()
    order_expr = _temporal_order_sql(current_turn, decay_rate)
    try:
        if session_id is not None:
            rows = conn.execute(
                f"""
                SELECT
                    e.id,
                    e.turn_number,
                    e.type,
                    snippet(events_fts, -1, '**', '**', '...', 64) AS content,
                    e.session_id,
                    e.memory_tier,
                    rank
                FROM events_fts
                JOIN events e ON events_fts.rowid = e.id
                WHERE events_fts MATCH ?
                  AND e.session_id = ?
                  {_WITNESS_FILTER_SQL}
                ORDER BY {order_expr}
                LIMIT ?
                """,
                (sanitized, session_id, witness, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                f"""
                SELECT
                    e.id,
                    e.turn_number,
                    e.type,
                    snippet(events_fts, -1, '**', '**', '...', 64) AS content,
                    e.session_id,
                    e.memory_tier,
                    rank
                FROM events_fts
                JOIN events e ON events_fts.rowid = e.id
                WHERE events_fts MATCH ?
                  {_WITNESS_FILTER_SQL}
                ORDER BY {order_expr}
                LIMIT ?
                """,
                (sanitized, witness, limit),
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


def _embed_and_store_event(event_id: int, content: str, config: dict | None = None) -> None:
    """
    Generate and store an embedding for a completed event.
    Must be called after the turn completes, in a background thread.
    Failures are logged and silently swallowed - never propagated.
    """
    if not content or not content.strip():
        return

    if not _SQLITE_VEC_AVAILABLE or _sqlite_vec is None:
        logger.warning("Skip embedding event %s: sqlite-vec is not loaded", event_id)
        return

    embedding, model_key = embed_text_with_meta(content, config)
    if embedding is None:
        logger.warning(
            "Skip embedding event %s: embedder returned no vector (%s)",
            event_id,
            model_key,
        )
        return

    conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO event_embeddings
                (event_id, embedding, model, created_at)
            VALUES (?, ?, ?, unixepoch())
            """,
            (event_id, json.dumps(embedding), model_key),
        )

        if len(embedding) != EMBEDDING_DIM:
            logger.warning(
                "Skip event_vec for event %s: dim %s != %s (%s)",
                event_id,
                len(embedding),
                EMBEDDING_DIM,
                model_key,
            )
        else:
            conn.execute(
                """
                INSERT OR IGNORE INTO event_vec (rowid, embedding)
                VALUES (?, ?)
                """,
                (event_id, _sqlite_vec.serialize_float32(embedding)),
            )

        conn.commit()
    except Exception as e:
        logger.warning(f"Failed to store embedding for event {event_id}: {e}")
    finally:
        conn.close()


def search_events_semantic(
    query: str,
    session_id: int | None = None,
    limit: int = 5,
    config: dict | None = None,
) -> list[dict]:
    """
    Search event log by semantic similarity via sqlite-vec.
    Returns empty list if Ollama is unavailable or no embeddings exist yet.
    """
    if not _SQLITE_VEC_AVAILABLE or _sqlite_vec is None:
        return []

    query_embedding = get_embedding(query, config)
    if query_embedding is None or len(query_embedding) != EMBEDDING_DIM:
        return []

    query_vec = _sqlite_vec.serialize_float32(query_embedding)

    conn = get_db_connection()
    try:
        if session_id is not None:
            rows = conn.execute(
                """
                SELECT
                    e.id,
                    e.turn_number,
                    e.type,
                    e.content,
                    e.session_id,
                    v.distance
                FROM event_vec v
                JOIN events m ON v.rowid = m.id
                JOIN events e ON e.session_id = m.session_id
                             AND e.turn_number = m.turn_number
                             AND e.type = 'turn'
                WHERE v.embedding MATCH ?
                  AND k = ?
                  AND m.session_id = ?
                ORDER BY v.distance
                """,
                (query_vec, limit, session_id),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT
                    e.id,
                    e.turn_number,
                    e.type,
                    e.content,
                    e.session_id,
                    v.distance
                FROM event_vec v
                JOIN events m ON v.rowid = m.id
                JOIN events e ON e.session_id = m.session_id
                             AND e.turn_number = m.turn_number
                             AND e.type = 'turn'
                WHERE v.embedding MATCH ?
                  AND k = ?
                ORDER BY v.distance
                """,
                (query_vec, limit),
            ).fetchall()

        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning(f"Semantic search failed: {e}")
        return []
    finally:
        conn.close()


def search_events_semantic_witnessed(
    query: str,
    session_id: int | None,
    witness_name: str,
    limit: int = 5,
    config: dict | None = None,
) -> list[dict]:
    """Semantic episodic search scoped to events the witness attended."""
    if not _SQLITE_VEC_AVAILABLE or _sqlite_vec is None:
        return []

    witness = str(witness_name or "").strip()
    query_embedding = get_embedding(query, config)
    if query_embedding is None or len(query_embedding) != EMBEDDING_DIM or not witness:
        return []

    query_vec = _sqlite_vec.serialize_float32(query_embedding)
    conn = get_db_connection()
    try:
        if session_id is not None:
            rows = conn.execute(
                f"""
                SELECT
                    e.id,
                    e.turn_number,
                    e.type,
                    e.content,
                    e.session_id,
                    v.distance
                FROM event_vec v
                JOIN events m ON v.rowid = m.id
                JOIN events e ON e.session_id = m.session_id
                             AND e.turn_number = m.turn_number
                             AND e.type = 'turn'
                WHERE v.embedding MATCH ?
                  AND k = ?
                  AND m.session_id = ?
                  {_WITNESS_FILTER_SQL}
                ORDER BY v.distance
                """,
                (query_vec, limit, session_id, witness),
            ).fetchall()
        else:
            rows = conn.execute(
                f"""
                SELECT
                    e.id,
                    e.turn_number,
                    e.type,
                    e.content,
                    e.session_id,
                    v.distance
                FROM event_vec v
                JOIN events m ON v.rowid = m.id
                JOIN events e ON e.session_id = m.session_id
                             AND e.turn_number = m.turn_number
                             AND e.type = 'turn'
                WHERE v.embedding MATCH ?
                  AND k = ?
                  {_WITNESS_FILTER_SQL}
                ORDER BY v.distance
                """,
                (query_vec, limit, witness),
            ).fetchall()
        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning(f"Witnessed semantic search failed: {e}")
        return []
    finally:
        conn.close()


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


def _search_semantic_safe(
    query: str,
    session_id: int | None,
    *,
    limit: int,
    config: dict | None,
) -> list[dict]:
    try:
        return search_events_semantic(
            query,
            session_id,
            limit=limit,
            config=config,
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
) -> list[dict]:
    try:
        return search_events_semantic_witnessed(
            query, session_id, witness_name, limit=limit, config=config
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
) -> list[dict]:
    seen: set[int] = set()
    out: list[dict] = []
    bm25 = search_events_bm25_witnessed(query, session_id, witness_name, limit=limit)
    semantic: list[dict] = []

    def _absorb(src: str, rows: list[dict]) -> None:
        for row in rows:
            eid = row.get("id")
            if eid in seen:
                continue
            seen.add(eid)
            tagged = dict(row)
            tagged["source"] = src
            out.append(tagged)
            if len(out) >= limit:
                return

    _absorb("bm25", bm25)
    if len(out) < limit:
        semantic = _search_semantic_witnessed_safe(
            query, session_id, witness_name, limit=limit, config=config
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
) -> list[dict]:
    """Witnessed episodic hits for NPC intent (RRF of BM25 + semantic)."""
    if _memory_retrieval_mode(config) == MEMORY_RETRIEVAL_MODE_LEGACY_FILL:
        return _retrieve_witnessed_episodic_legacy_fill(
            query,
            session_id,
            witness_name,
            limit=limit,
            config=config,
            out_debug=out_debug,
        )

    pool = candidate_limit(limit_per_source=limit, total_limit=limit)
    bm25 = search_events_bm25_witnessed(query, session_id, witness_name, limit=pool)
    semantic = _search_semantic_witnessed_safe(
        query, session_id, witness_name, limit=pool, config=config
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
) -> list[dict]:
    results: list[dict] = []
    seen_ids: set = set()
    semantic: list[dict] = []

    bm25 = search_events_bm25(
        query,
        session_id,
        limit=limit_per_source,
        current_turn=current_turn,
        decay_rate=decay_rate,
    )
    for r in bm25:
        if r['id'] not in seen_ids:
            r['source'] = 'bm25'
            results.append(r)
            seen_ids.add(r['id'])

    if len(results) < total_limit:
        semantic = _search_semantic_safe(
            query, session_id, limit=limit_per_source, config=config
        )
        for r in semantic:
            if r['id'] not in seen_ids:
                r['source'] = 'semantic'
                results.append(r)
                seen_ids.add(r['id'])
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
) -> list[dict]:
    """
    Rank-fused episodic retrieval: always-run BM25 + semantic, then optional graph.

    Reciprocal rank fusion orders integer event ids from both lanes. Graph relation
    chains append only when ``include_graph`` is set and slots remain.

    Pass `include_graph=False` when the caller already injects an authoritative
    relations block (e.g. `[3] ACTIVE RELATIONS` in the narrator prompt) to
    avoid duplicating the same edges in `<memory_context>`.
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
        )

    pool = candidate_limit(limit_per_source=limit_per_source, total_limit=total_limit)
    bm25 = search_events_bm25(
        query,
        session_id,
        limit=pool,
        current_turn=current_turn,
        decay_rate=decay_rate,
    )
    semantic = _search_semantic_safe(query, session_id, limit=pool, config=config)
    results = fuse_episodic_hits(bm25, semantic, total_limit=total_limit)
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
    for r in hits or []:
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
