"""Knowledge-graph relation queries for leftover retrieval slots."""

from __future__ import annotations

import logging

from engine.memory.schema import get_db_connection

logger = logging.getLogger("engine.memory.retrieval")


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
    conditions = [
        "r.superseded_by IS NULL",
        "NOT (r.predicate = 'holds' AND COALESCE(r.strength, 0) <= 0)",
    ]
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


def _relation_session_sql(alias: str, session_id: int | None) -> tuple[str, list]:
    if session_id is None:
        return "", []
    return (
        f" AND ({alias}.session_id IS NULL OR {alias}.session_id = ?)",
        [int(session_id)],
    )


def query_relations_recursive(
    start_entity: str,
    limit_depth: int = 3,
    max_rows: int = 8,
    session_id: int | None = None,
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

    scope_sql, scope_params = _relation_session_sql("r", session_id)
    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"""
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
                  AND NOT (r.predicate = 'holds' AND COALESCE(r.strength, 0) <= 0)
                  {scope_sql}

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
                  AND NOT (r.predicate = 'holds' AND COALESCE(r.strength, 0) <= 0)
                  {scope_sql}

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
                  AND NOT (r.predicate = 'holds' AND COALESCE(r.strength, 0) <= 0)
                  {scope_sql}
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
                  AND NOT (r.predicate = 'holds' AND COALESCE(r.strength, 0) <= 0)
                  {scope_sql}
                JOIN entities s ON r.subject_id = s.id
                WHERE c.depth < ?
                  AND instr(c.visited, '|' || s.name || '|') = 0
            )
            SELECT start_name, end_name, predicate, valence, depth, chain, compounded_strength
            FROM chain
            ORDER BY compounded_strength DESC, depth ASC
            LIMIT ?
            """,
            (
                start,
                *scope_params,
                start,
                *scope_params,
                *scope_params,
                depth,
                *scope_params,
                depth,
                cap,
            ),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning(f"Recursive graph query failed: {e}")
        return []
    finally:
        conn.close()
