"""Semantic (sqlite-vec) episodic search, embeddings, and score filters."""

from __future__ import annotations

import logging
import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from engine.embedding import SQLITE_VEC_DIM, embed_text, embed_text_with_meta
from engine.memory.retrieval_bm25 import (
    _WITNESS_FILTER_SQL,
    _session_scope_clause,
    _turn_cap_clause,
)
from engine.memory.schema import get_db_connection

logger = logging.getLogger("engine.memory.retrieval")

try:
    import sqlite_vec as _sqlite_vec
    _SQLITE_VEC_AVAILABLE = True
except ImportError:
    _sqlite_vec = None
    _SQLITE_VEC_AVAILABLE = False

EMBEDDING_DIM = SQLITE_VEC_DIM
OLLAMA_EMBED_MODEL = "nomic-embed-text"
OLLAMA_EMBED_TIMEOUT = 5.0

# Several vectors can belong to one turn, and an SQLite before 3.38 applies k to every
# save before the session filter, so ask for more than needed.
SEMANTIC_K_FLOOR = 64
SEMANTIC_K_MULT = 16
SEMANTIC_K_CAP = 512


def semantic_ann_k(limit: int) -> int:
    """How many ANN neighbors to pull before session/witness predicates."""
    want = max(int(limit or 0), 1)
    return min(SEMANTIC_K_CAP, max(SEMANTIC_K_FLOOR, want * SEMANTIC_K_MULT))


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


def _embed_and_store_event(event_id: int, content: str, config: dict | None = None) -> Optional[bool]:
    """
    Embed a canonical turn for sqlite-vec ANN.

    Milestones are BM25 ranking documents (pointer expansion). Embedding them
    duplicates HTTP cost and vec rows that join back to the same turn.
    ``event_embeddings.embedding`` stores float32 (same bytes as event_vec), not
    JSON float arrays. Returns False when the embedder gave no vector.
    """
    from engine.memory.retrieval import (
        _SQLITE_VEC_AVAILABLE as _vec_ok,
        embed_text_with_meta as _embed_text_with_meta,
    )

    if not content or not content.strip() or not _vec_ok:
        return
    if _event_type_for_id(event_id) != "turn":
        return

    embedding, model_key = _embed_text_with_meta(content, config, purpose="document")
    if embedding is None:
        logger.warning(
            "Skip embedding event %s: embedder returned no vector (%s)",
            event_id,
            model_key,
        )
        return False

    from engine.memory.vec_index import note_vector, pack_f32

    blob = pack_f32(embedding) if embedding else b""
    conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT INTO event_embeddings
                (event_id, embedding, model, created_at)
            VALUES (?, ?, ?, unixepoch())
            ON CONFLICT(event_id, model) DO UPDATE SET
                embedding = excluded.embedding
            WHERE length(event_embeddings.embedding) != length(excluded.embedding)
            """,
            (event_id, blob, model_key),
        )
        conn.commit()
    except sqlite3.IntegrityError as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        gone = "foreign key" in str(exc).lower()
        if gone:
            try:
                gone = conn.execute(
                    "SELECT 1 FROM events WHERE id = ?",
                    (int(event_id),),
                ).fetchone() is None
            except Exception:
                gone = True
        if gone:
            logger.debug(
                "Skip embedding event %s: episodic row already replaced",
                event_id,
            )
            return
        logger.warning("Failed to store embedding for event %s: %s", event_id, exc)
        return
    except Exception as e:
        logger.warning(f"Failed to store embedding for event {event_id}: {e}")
        return
    finally:
        conn.close()

    action = note_vector(str(model_key or ""), len(embedding), config)
    if action != "insert" or not blob:
        return
    conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO event_vec (rowid, embedding)
            VALUES (?, ?)
            """,
            (event_id, blob),
        )
        conn.commit()
    except Exception as e:
        logger.warning(f"Failed to index embedding for event {event_id}: {e}")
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
    current_turn: Optional[int] = None,
    allow_embed: bool = True,
) -> list[dict]:
    """sqlite-vec ANN, then session/witness/turn-cap filters, then the caller's limit."""
    from engine.memory.retrieval import (
        _SQLITE_VEC_AVAILABLE as _vec_ok,
        _sqlite_vec as _vec,
        get_embedding as _get_embedding,
    )
    from engine.memory.vec_index import table_width

    if not _vec_ok or _vec is None:
        return []

    if allow_embed:
        query_embedding = _get_embedding(query, config)
    else:
        from engine.embedding import cached_embedding

        query_embedding = cached_embedding(query, config)
    probe = get_db_connection()
    try:
        live_width = table_width(probe)
    finally:
        probe.close()
    if query_embedding is None or not live_width or len(query_embedding) != live_width:
        return []

    witness = str(witness_name or "").strip()
    if witness_name is not None and not witness:
        return []

    query_vec = _vec.serialize_float32(query_embedding)
    scope_sql, scope_params = _session_scope_clause(session_id, session_scope, alias="m")
    cap_sql, cap_params = _turn_cap_clause(current_turn)
    knn = semantic_ann_k(limit)
    cap = max(int(limit or 0), 1)
    witness_sql = _WITNESS_FILTER_SQL if witness else ""
    params: list[Any] = [query_vec, knn, *scope_params, *cap_params]
    if witness:
        params.append(witness)
    params.append(cap)

    conn = get_db_connection()
    # The nearest scenes of *this* story, or other chats and branches fill the list.
    own_sql = ""
    if sqlite3.sqlite_version_info >= (3, 38):
        own_sql = f"""
              AND v.rowid IN (
                SELECT m.id
                FROM events m
                JOIN events e ON e.session_id = m.session_id
                             AND e.turn_number = m.turn_number
                             AND e.type = 'turn'
                WHERE 1 = 1 {scope_sql} {cap_sql} {witness_sql}
              )"""
        own = [*scope_params, *cap_params, *([witness] if witness else [])]
        params[2:2] = own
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
              {own_sql}
              {scope_sql}
              {cap_sql}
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
    current_turn: Optional[int] = None,
    allow_embed: bool = True,
) -> list[dict]:
    """
    Search event log by semantic similarity via sqlite-vec.
    Returns empty list if the embedder or sqlite-vec is unavailable.

    sqlite-vec picks the ``k`` nearest among this story's own turns. An SQLite too old
    for that picks among all saves; ``semantic_ann_k`` over-fetches to make up for it.
    """
    return _search_events_semantic_rows(
        query,
        session_id,
        limit,
        config,
        session_scope=session_scope,
        current_turn=current_turn,
        allow_embed=allow_embed,
    )


def search_events_semantic_witnessed(
    query: str,
    session_id: int | None,
    witness_name: str,
    limit: int = 5,
    config: dict | None = None,
    *,
    session_scope: Sequence[Any] | None = None,
    current_turn: Optional[int] = None,
) -> list[dict]:
    """Semantic episodic search scoped to events the witness attended."""
    return _search_events_semantic_rows(
        query,
        session_id,
        limit,
        config,
        session_scope=session_scope,
        witness_name=witness_name,
        current_turn=current_turn,
    )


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
    current_turn: Optional[int] = None,
    allow_embed: bool = True,
) -> list[dict]:
    from engine.memory.retrieval import search_events_semantic as _search

    try:
        return _search(
            query,
            session_id,
            limit=limit,
            config=config,
            session_scope=session_scope,
            current_turn=current_turn,
            allow_embed=allow_embed,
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
    current_turn: Optional[int] = None,
) -> list[dict]:
    from engine.memory.retrieval import search_events_semantic_witnessed as _search

    try:
        return _search(
            query,
            session_id,
            witness_name,
            limit=limit,
            config=config,
            session_scope=session_scope,
            current_turn=current_turn,
        )
    except Exception as exc:
        logger.warning(f"Witnessed semantic retrieval skipped: {exc}")
        return []


def backfill_embeddings(
    batch_size: int = 50, config: dict | None = None, session_id: int | None = None
) -> None:
    """
    Generate embeddings for events that don't have one, in every save or just one,
    and put back the ones the index lost when the app closed during a rebuild.
    Safe to run multiple times.
    """
    from engine.memory.retrieval import _embed_and_store_event as _embed
    from engine.memory.vec_index import fill_gaps

    fill_gaps(session_id, config)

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
              AND (? IS NULL OR e.session_id = ?)
            ORDER BY e.id DESC
            """,
            (session_id, session_id),
        ).fetchall()
    finally:
        conn.close()

    total = len(unembedded)
    if total == 0:
        logger.info("No events to backfill.")
        return

    logger.info(f"Backfilling embeddings for {total} events...")
    for i, row in enumerate(unembedded):
        if _embed(row['id'], row['content'], config) is False:
            logger.info("Embedder is not answering; the rest waits for the next load.")
            return
        if (i + 1) % batch_size == 0:
            logger.info(f"  {i + 1}/{total} complete")

    logger.info("Backfill complete.")
