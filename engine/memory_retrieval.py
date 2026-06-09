"""
Retrieve typed memory for narrator prompt injection.
Hybrid retrieval: BM25 (FTS5) + Semantic (sqlite-vec) + Graph (relations).
"""

from __future__ import annotations

import json
import logging
import re
import threading
from typing import Any, Dict, List, Optional, Set, Tuple

import httpx

from engine.memory_store import get_db_connection

logger = logging.getLogger(__name__)

# sqlite-vec — optional; degrades gracefully when Ollama / sqlite-vec unavailable
try:
    import sqlite_vec as _sqlite_vec
    _SQLITE_VEC_AVAILABLE = True
except ImportError:
    _sqlite_vec = None
    _SQLITE_VEC_AVAILABLE = False

# ---------------------------------------------------------------------------
# Embedding config
# ---------------------------------------------------------------------------

EMBEDDING_DIM = 768                                   # nomic-embed-text output dimension
OLLAMA_EMBED_MODEL = "nomic-embed-text"
OLLAMA_EMBED_URL = "http://localhost:11434/api/embeddings"
OLLAMA_EMBED_TIMEOUT = 5.0                            # seconds — hard limit, never block the pipeline


# ---------------------------------------------------------------------------
# BM25 / FTS5 layer
# ---------------------------------------------------------------------------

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
                    rank
                FROM events_fts
                JOIN events e ON events_fts.rowid = e.id
                WHERE events_fts MATCH ?
                  AND e.session_id = ?
                ORDER BY rank
                LIMIT ?
                """,
                (sanitized, session_id, limit),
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
                    rank
                FROM events_fts
                JOIN events e ON events_fts.rowid = e.id
                WHERE events_fts MATCH ?
                ORDER BY rank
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


# ---------------------------------------------------------------------------
# Embedding generation (Ollama)
# ---------------------------------------------------------------------------

def get_embedding(text: str) -> list[float] | None:
    """
    Generate embedding via Ollama.
    Returns None on any failure — callers must handle gracefully.
    Never raises. Never blocks more than OLLAMA_EMBED_TIMEOUT seconds.
    """
    try:
        from engine.keys import ollama_url
        resp = httpx.post(
            ollama_url("/api/embeddings"),
            json={"model": OLLAMA_EMBED_MODEL, "prompt": text},
            timeout=OLLAMA_EMBED_TIMEOUT,
        )
        resp.raise_for_status()
        embedding = resp.json().get("embedding")
        if not embedding or len(embedding) != EMBEDDING_DIM:
            logger.warning(
                f"Unexpected embedding dimension from Ollama: "
                f"{len(embedding) if embedding else 0}"
            )
            return None
        return embedding
    except Exception as e:
        logger.warning(f"Embedding generation failed (Ollama may be unavailable): {e}")
        return None


def _embed_and_store_event(event_id: int, content: str) -> None:
    """
    Generate and store an embedding for a completed event.
    Must be called after the turn completes, in a background thread.
    Failures are logged and silently swallowed — never propagated.
    """
    if not content or not content.strip():
        return

    if not _SQLITE_VEC_AVAILABLE or _sqlite_vec is None:
        return

    embedding = get_embedding(content)
    if embedding is None:
        return

    conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO event_embeddings
                (event_id, embedding, model, created_at)
            VALUES (?, ?, ?, unixepoch())
            """,
            (event_id, json.dumps(embedding), OLLAMA_EMBED_MODEL),
        )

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


# ---------------------------------------------------------------------------
# Semantic vector search (sqlite-vec)
# ---------------------------------------------------------------------------

def search_events_semantic(
    query: str,
    session_id: int | None = None,
    limit: int = 5,
) -> list[dict]:
    """
    Search event log by semantic similarity via sqlite-vec.
    Returns empty list if Ollama is unavailable or no embeddings exist yet.
    """
    if not _SQLITE_VEC_AVAILABLE or _sqlite_vec is None:
        return []

    query_embedding = get_embedding(query)
    if query_embedding is None:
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
                JOIN events e ON v.rowid = e.id
                WHERE v.embedding MATCH ?
                  AND k = ?
                  AND e.session_id = ?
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
                JOIN events e ON v.rowid = e.id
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


# ---------------------------------------------------------------------------
# Graph traversal (relations table)
# ---------------------------------------------------------------------------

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


def query_relations_two_hop(
    start_entity: str,
    first_predicate: str,
    second_predicate: str,
    limit: int = 10,
) -> list[dict]:
    """
    Two-hop graph traversal.
    Example: start="player", first="allied_with", second="hostile_to"
    Returns entities that the player's allies are hostile to.
    """
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                e1.name  AS start,
                e2.name  AS intermediate,
                e3.name  AS end,
                r1.strength AS first_strength,
                r2.strength AS second_strength
            FROM relations r1
            JOIN entities e1 ON r1.subject_id = e1.id
            JOIN entities e2 ON r1.object_id  = e2.id
            JOIN relations r2 ON r2.subject_id = e2.id
            JOIN entities e3 ON r2.object_id  = e3.id
            WHERE e1.name = ?
              AND r1.predicate = ?
              AND r2.predicate = ?
              AND r1.superseded_by IS NULL
              AND r2.superseded_by IS NULL
            ORDER BY (r1.strength * r2.strength) DESC
            LIMIT ?
            """,
            (start_entity, first_predicate, second_predicate, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning(f"Two-hop graph query failed: {e}")
        return []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Hybrid retrieval (BM25 + semantic + graph)
# ---------------------------------------------------------------------------

def retrieve_memory_context(
    query: str,
    session_id: int | None = None,
    active_entity_names: list[str] | None = None,
    limit_per_source: int = 3,
    total_limit: int = 5,
    include_graph: bool = True,
) -> list[dict]:
    """
    Hybrid retrieval: semantic (if available) + BM25 + graph relations.
    Semantic results ranked first; BM25 fills remaining slots; graph appended last.

    Pass `include_graph=False` when the caller already injects an authoritative
    relations block (e.g. `[3] ACTIVE RELATIONS` in the narrator prompt) to
    avoid duplicating the same edges in `<memory_context>`.
    """
    results: list[dict] = []
    seen_ids: set = set()

    # Semantic (sqlite-vec + Ollama)
    semantic = search_events_semantic(query, session_id, limit=limit_per_source)
    for r in semantic:
        if r['id'] not in seen_ids:
            r['source'] = 'semantic'
            results.append(r)
            seen_ids.add(r['id'])

    # BM25
    bm25 = search_events_bm25(query, session_id, limit=limit_per_source)
    for r in bm25:
        if r['id'] not in seen_ids:
            r['source'] = 'bm25'
            results.append(r)
            seen_ids.add(r['id'])

    # Graph relations for active entities
    # (graph results use string IDs, not integer rowids, so no collision with seen_ids)
    if include_graph and active_entity_names:
        for entity_name in active_entity_names[:2]:
            graph = query_relations_graph(subject_name=entity_name, limit=2)
            for r in graph:
                pseudo_id = f"graph_{r['subject']}_{r['predicate']}_{r['object']}"
                if pseudo_id not in seen_ids:
                    results.append({
                        'id': pseudo_id,
                        'content': (
                            f"{r['subject']} {r['predicate']} {r['object']} "
                            f"(strength: {r['strength']:.2f}, {r['valence']})"
                        ),
                        'source': 'graph',
                        'turn_number': None,
                        'type': 'relation',
                    })
                    seen_ids.add(pseudo_id)

    return results[:total_limit]


# ---------------------------------------------------------------------------
# Backfill existing events
# ---------------------------------------------------------------------------

def backfill_embeddings(batch_size: int = 50) -> None:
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
        _embed_and_store_event(row['id'], row['content'])
        if (i + 1) % batch_size == 0:
            logger.info(f"  {i + 1}/{total} complete")

    logger.info("Backfill complete.")
