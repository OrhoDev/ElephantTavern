"""BM25/FTS5 episodic search and session-scope SQL."""

from __future__ import annotations

import logging
from typing import Any, List, Optional, Sequence, Tuple

from engine.memory.retrieval_unspaced import is_unspaced, rank_unspaced, search_terms
from engine.memory.schema import get_db_connection

logger = logging.getLogger("engine.memory.retrieval")

DEFAULT_MEMORY_DECAY_RATE = 0.05


def _temporal_order_sql(current_turn: Optional[int], decay_rate: float) -> str:
    if current_turn is None:
        return "rank"
    ct = int(current_turn)
    dr = float(decay_rate)
    return (
        f"CASE WHEN COALESCE(e.memory_tier, 'episodic') = 'core' THEN rank "
        f"ELSE rank / (1.0 + {dr} * MAX(0, {ct} - COALESCE(e.turn_number, 0))) END"
    )


def _turn_cap_clause(current_turn: Optional[int]) -> Tuple[str, Tuple[Any, ...]]:
    """SQL fragment: hide in-progress / future turns (regen reuses the next number)."""
    if current_turn is None:
        return "", ()
    try:
        cap = int(current_turn)
    except (TypeError, ValueError):
        return "", ()
    if cap <= 0:
        return "", ()
    return " AND COALESCE(e.turn_number, 0) <= ? ", (cap,)


def cap_hits_to_current_turn(
    rows: Sequence[Any] | None,
    current_turn: Optional[int],
) -> List[dict]:
    """Drop episodic rows numbered after ``current_turn``.

    Narration retrieves *before* ``turn_count += 1``. A regenerate therefore
    runs with the previous completed number while the discarded draft may
    already be stored as ``current_turn + 1``.
    """
    out = [row for row in (rows or []) if isinstance(row, dict)]
    if current_turn is None:
        return out
    try:
        cap = int(current_turn)
    except (TypeError, ValueError):
        return out
    if cap <= 0:
        return out
    kept: List[dict] = []
    for row in out:
        try:
            n = int(row.get("turn_number") or 0)
        except (TypeError, ValueError):
            continue
        if n <= cap:
            kept.append(row)
    return kept


def exclude_turn_numbers(
    rows: Sequence[Any] | None,
    exclude_turn_nos: Sequence[Any] | None,
) -> List[dict]:
    """Drop episodic rows whose turn_number is in exclude_turn_nos (e.g. history window)."""
    out = [row for row in (rows or []) if isinstance(row, dict)]
    skip: set[int] = set()
    for raw in exclude_turn_nos or []:
        try:
            n = int(raw)
        except (TypeError, ValueError):
            continue
        if n > 0:
            skip.add(n)
    if not skip:
        return out
    kept: List[dict] = []
    for row in out:
        try:
            n = int(row.get("turn_number") or 0)
        except (TypeError, ValueError):
            continue
        if n not in skip:
            kept.append(row)
    return kept


_FTS_STOPWORDS = frozenset({
    "and", "or", "not", "near",
    "the", "that", "this", "these", "those", "with", "for", "from",
    "what", "when", "where", "which", "who", "whom", "whose", "why", "how",
    "was", "were", "are", "been", "being", "have", "had", "has", "did", "does",
    "can", "could", "would", "should", "will", "you", "your", "yours",
    "she", "her", "hers", "his", "him", "they", "them", "their", "our", "ours",
    "about", "into", "onto", "back", "there", "here", "just", "then", "than",
})


def _sanitize_fts_query(raw: str) -> str:
    import re as _re
    cleaned = _re.sub(r'[^\w\s]', ' ', raw.lower())
    reserved = {'and', 'or', 'not', 'near'}
    tokens = [t for t in cleaned.split() if t not in reserved and (len(t) > 2 or is_unspaced(t))]
    return ' '.join(tokens)


def _fts_match_expr(sanitized: str, *, any_word: bool = False) -> str:
    """Drop English stopwords and use OR for multi-word queries so partial matches rank."""
    tokens = [t for t in sanitized.split() if t not in _FTS_STOPWORDS]
    if not tokens:
        tokens = sanitized.split()
    if any_word or len(tokens) >= 4:
        return " OR ".join(tokens)
    return " ".join(tokens)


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


def _search_unspaced(
    conn: Any,
    sanitized: str,
    where_sql: str,
    params: Sequence[Any],
    *,
    limit: int,
    current_turn: Optional[int],
    decay_rate: float,
    any_word: bool = False,
) -> List[dict]:
    rows = conn.execute(
        f"""
        SELECT e.id, e.turn_number, e.type, e.content, e.session_id, e.memory_tier, e.witnesses_json
        FROM events_fts JOIN events e ON events_fts.rowid = e.id
        WHERE 1 = 1 {where_sql}
        """,
        tuple(params),
    )
    words = [t for t in sanitized.split() if t not in _FTS_STOPWORDS]
    return rank_unspaced(
        (dict(r) for r in rows),
        search_terms(sanitized, words),
        limit=limit,
        current_turn=current_turn,
        decay_rate=float(decay_rate),
        any_word=any_word,
    )


def search_events_bm25(
    query: str,
    session_id: int | None = None,
    limit: int = 5,
    *,
    current_turn: Optional[int] = None,
    decay_rate: float = DEFAULT_MEMORY_DECAY_RATE,
    session_scope: Sequence[Any] | None = None,
    any_word: bool = False,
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
    cap_sql, cap_params = _turn_cap_clause(current_turn)
    conn = get_db_connection()
    order_expr = _temporal_order_sql(current_turn, decay_rate)
    try:
        if is_unspaced(sanitized):
            return _search_unspaced(
                conn, sanitized, f"{scope_sql} {cap_sql}", (*scope_params, *cap_params),
                limit=limit, current_turn=current_turn, decay_rate=decay_rate, any_word=any_word,
            )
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
              {cap_sql}
            ORDER BY {order_expr}
            LIMIT ?
            """,
            (_fts_match_expr(sanitized, any_word=any_word), *scope_params, *cap_params, limit),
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
    cap_sql, cap_params = _turn_cap_clause(current_turn)
    conn = get_db_connection()
    order_expr = _temporal_order_sql(current_turn, decay_rate)
    try:
        if is_unspaced(sanitized):
            return _search_unspaced(
                conn, sanitized, f"{scope_sql} {cap_sql} {_WITNESS_FILTER_SQL}",
                (*scope_params, *cap_params, witness),
                limit=limit, current_turn=current_turn, decay_rate=decay_rate,
            )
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
              {cap_sql}
              {_WITNESS_FILTER_SQL}
            ORDER BY {order_expr}
            LIMIT ?
            """,
            (_fts_match_expr(sanitized), *scope_params, *cap_params, witness, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning(f"Witnessed BM25 search failed: {e}")
        return []
    finally:
        conn.close()
