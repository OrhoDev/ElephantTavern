"""Derived entity-mention index over canonical turn quotes.

Known phrases only: roster names, places, catalog/session items, story-card
labels, aliases, and catalog ids, plus authored and session aliases for
people and places. The index ranks turns. Injection still uses the verbatim
``events.type=turn`` quote. Rebuildable from events plus the session's
current cards, catalogs, and aliases.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from engine.memory.schema import _connect, ensure_schema

logger = logging.getLogger("engine.memory.mentions")

_MIN_PHRASE = 3
_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
_REBUILT_SESSIONS: Set[Tuple[str, int]] = set()


def normalize_entity_key(phrase: str) -> str:
    return " ".join(str(phrase or "").strip().lower().split())


def phrase_in_text(phrase: str, text: str) -> bool:
    needle = normalize_entity_key(phrase)
    blob = str(text or "")
    if len(needle) < _MIN_PHRASE or not blob:
        return False
    pattern = r"(?<!\w)" + re.escape(needle) + r"(?!\w)"
    return re.search(pattern, blob, flags=re.IGNORECASE) is not None


def _add_phrase(out: Set[str], raw: Any) -> None:
    key = normalize_entity_key(str(raw or ""))
    if len(key) >= _MIN_PHRASE:
        out.add(key)


def _catalog_phrases(catalog: Any, out: Set[str]) -> None:
    if not isinstance(catalog, dict):
        return
    for key, row in catalog.items():
        _add_phrase(out, key)
        if isinstance(row, dict):
            _add_phrase(out, row.get("name") or row.get("id") or row.get("label"))
        else:
            _add_phrase(out, row)


def collect_known_phrases(
    session_id: int,
    context: Optional[dict] = None,
    *,
    conn: Optional[sqlite3.Connection] = None,
) -> List[str]:
    """Phrases this save is allowed to treat as entities."""
    sid = int(session_id)
    found: Set[str] = set()
    ctx = context if isinstance(context, dict) else {}

    for char in ctx.get("characters") or []:
        if isinstance(char, dict):
            _add_phrase(found, char.get("name"))
    sm = ctx.get("state_manager")
    if sm is not None:
        _catalog_phrases(getattr(sm, "items_catalog", None), found)
        for loc in getattr(sm, "locations", None) or []:
            if isinstance(loc, dict):
                _add_phrase(found, loc.get("name") or loc.get("id"))
            else:
                _add_phrase(found, loc)
        chars = getattr(sm, "characters", None)
        if isinstance(chars, dict):
            for key, row in chars.items():
                _add_phrase(found, key)
                if isinstance(row, dict):
                    _add_phrase(found, row.get("name"))
        elif isinstance(chars, list):
            for row in chars:
                if isinstance(row, dict):
                    _add_phrase(found, row.get("name"))
    try:
        from engine.session_items import effective_items_catalog

        _catalog_phrases(effective_items_catalog(ctx), found)
    except Exception:
        pass
    for loc in ctx.get("session_locations") or []:
        if isinstance(loc, dict):
            _add_phrase(found, loc.get("name") or loc.get("id"))
        else:
            _add_phrase(found, loc)
    _add_phrase(found, ctx.get("scene"))
    try:
        from engine.memory.entity_aliases import collect_entity_alias_phrases

        for phrase in collect_entity_alias_phrases(ctx, conn=conn):
            _add_phrase(found, phrase)
    except Exception:
        pass

    own = conn is None
    db = conn or _connect()
    try:
        rows = db.execute(
            """
            SELECT a.key, a.value
            FROM attributes a
            JOIN entities e ON e.id = a.entity_id
            WHERE a.session_id = ? AND a.superseded_by IS NULL
              AND lower(e.type) IN ('item', 'concept', 'character', 'location')
              AND (a.key IN ('label', 'catalog_id') OR a.key LIKE 'alias.%')
            """,
            (sid,),
        ).fetchall()
        for row in rows:
            _add_phrase(found, row["value"] if isinstance(row, sqlite3.Row) else row[1])
        worlds = db.execute(
            """
            SELECT DISTINCT e.world_id
            FROM attributes a
            JOIN entities e ON e.id = a.entity_id
            WHERE a.session_id = ?
            """,
            (sid,),
        ).fetchall()
        world_ids = [
            str(row["world_id"] if isinstance(row, sqlite3.Row) else row[0] or "").strip()
            for row in worlds
        ]
        world_ids = [w for w in world_ids if w]
        if not world_ids and ctx:
            try:
                from engine.memory.identity import world_id_from_context

                wid = world_id_from_context(ctx)
                if wid:
                    world_ids = [wid]
            except Exception:
                pass
        if world_ids:
            placeholders = ",".join("?" * len(world_ids))
            ents = db.execute(
                f"""
                SELECT name FROM entities
                WHERE world_id IN ({placeholders})
                  AND lower(type) IN ('character', 'location', 'item')
                """,
                world_ids,
            ).fetchall()
            for row in ents:
                name = str(row["name"] if isinstance(row, sqlite3.Row) else row[0] or "")
                if name.startswith("s") and ":" in name:
                    continue
                _add_phrase(found, name)
    except sqlite3.OperationalError:
        pass
    finally:
        if own:
            db.close()
    return sorted(found, key=len, reverse=True)


def index_event_mentions(
    conn: sqlite3.Connection,
    event_id: int,
    session_id: int,
    turn_number: int,
    content: str,
    context: Optional[dict] = None,
    phrases: Optional[List[str]] = None,
) -> int:
    """Replace mention rows for one turn event. Returns how many phrases hit."""
    eid = int(event_id)
    sid = int(session_id)
    try:
        conn.execute("DELETE FROM event_mentions WHERE event_id = ?", (eid,))
    except sqlite3.OperationalError:
        return 0
    if phrases is None:
        phrases = collect_known_phrases(sid, context, conn=conn)
    written = 0
    for phrase in phrases:
        if not phrase_in_text(phrase, content):
            continue
        conn.execute(
            """
            INSERT OR IGNORE INTO event_mentions
                (event_id, session_id, turn_number, entity_key)
            VALUES (?, ?, ?, ?)
            """,
            (eid, sid, int(turn_number or 0), phrase),
        )
        written += 1
    return written


def backfill_phrase_on_conn(
    conn: sqlite3.Connection,
    session_id: int,
    phrase: str,
) -> int:
    key = normalize_entity_key(phrase)
    if len(key) < _MIN_PHRASE:
        return 0
    sid = int(session_id)
    written = 0
    rows = conn.execute(
        """
        SELECT id, turn_number, content FROM events
        WHERE session_id = ? AND type = 'turn' AND COALESCE(content, '') != ''
        """,
        (sid,),
    ).fetchall()
    for row in rows:
        content = str(row["content"] or "")
        if not phrase_in_text(key, content):
            continue
        conn.execute(
            """
            INSERT OR IGNORE INTO event_mentions
                (event_id, session_id, turn_number, entity_key)
            VALUES (?, ?, ?, ?)
            """,
            (int(row["id"]), sid, int(row["turn_number"] or 0), key),
        )
        written += 1
    return written


def backfill_phrase_mentions(
    session_id: int,
    phrase: str,
    *,
    context: Optional[dict] = None,
) -> int:
    """Index one new card phrase onto this session's existing turn quotes."""
    key = normalize_entity_key(phrase)
    if len(key) < _MIN_PHRASE:
        return 0
    ensure_schema()
    sid = int(session_id)
    conn = _connect()
    written = 0
    try:
        written = backfill_phrase_on_conn(conn, sid, key)
        conn.commit()
    except sqlite3.OperationalError:
        conn.rollback()
        return 0
    finally:
        conn.close()
    _ = context
    return written


def rebuild_session_mentions(
    session_id: int,
    context: Optional[dict] = None,
    *,
    conn: Optional[sqlite3.Connection] = None,
) -> int:
    """Rebuild every turn mention for one memory session."""
    ensure_schema()
    sid = int(session_id)
    own = conn is None
    db = conn or _connect()
    written = 0
    try:
        db.execute("DELETE FROM event_mentions WHERE session_id = ?", (sid,))
        rows = db.execute(
            """
            SELECT id, turn_number, content FROM events
            WHERE session_id = ? AND type = 'turn'
            """,
            (sid,),
        ).fetchall()
        phrases = collect_known_phrases(sid, context, conn=db)
        for row in rows:
            written += index_event_mentions(
                db,
                int(row["id"]),
                sid,
                int(row["turn_number"] or 0),
                str(row["content"] or ""),
                context,
                phrases,
            )
        if own:
            db.commit()
    except sqlite3.OperationalError:
        if own:
            db.rollback()
        return 0
    finally:
        if own:
            db.close()
    return written


def delete_mentions_for_events(conn: sqlite3.Connection, event_ids: Sequence[int]) -> None:
    ids = [int(eid) for eid in event_ids if eid is not None]
    if not ids:
        return
    placeholders = ",".join("?" * len(ids))
    try:
        conn.execute(f"DELETE FROM event_mentions WHERE event_id IN ({placeholders})", ids)
    except sqlite3.OperationalError:
        pass


def query_mention_keys(query: str, phrases: Iterable[str]) -> List[str]:
    hits: List[str] = []
    seen: Set[str] = set()
    for phrase in phrases:
        key = normalize_entity_key(phrase)
        if key in seen or not phrase_in_text(key, query):
            continue
        seen.add(key)
        hits.append(key)
    return hits


def search_events_by_mentions(
    query: str,
    session_id: int | None = None,
    limit: int = 8,
    *,
    session_scope: Sequence[Any] | None = None,
    current_turn: Optional[int] = None,
    context: Optional[dict] = None,
) -> List[Dict[str, Any]]:
    """Turn quotes whose indexed entities appear in ``query``."""
    from engine.memory.retrieval_bm25 import (
        _session_scope_clause,
        _turn_cap_clause,
        cap_hits_to_current_turn,
    )

    ensure_schema()
    sid = int(session_id) if session_id is not None else None
    phrases: List[str] = []
    if sid:
        try:
            from engine.memory.schema import resolve_db_path

            cache_key = (str(resolve_db_path()), sid)
            if cache_key not in _REBUILT_SESSIONS:
                rebuild_session_mentions(sid, context)
                _REBUILT_SESSIONS.add(cache_key)
        except Exception:
            pass
        phrases = collect_known_phrases(sid, context)
    keys = query_mention_keys(query, phrases)
    if not keys:
        return []
    scope_sql, scope_params = _session_scope_clause(sid, session_scope, alias="e")
    cap_sql, cap_params = _turn_cap_clause(current_turn)
    placeholders = ",".join("?" * len(keys))
    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT e.id, e.session_id, e.turn_number, e.type, e.content,
                   e.witnesses_json, e.memory_tier, e.is_milestone,
                   COUNT(*) AS mention_hits
            FROM event_mentions m
            JOIN events e ON e.id = m.event_id
            WHERE m.entity_key IN ({placeholders})
              AND e.type = 'turn'
              {scope_sql}
              {cap_sql}
            GROUP BY e.id
            ORDER BY mention_hits DESC, e.turn_number DESC
            LIMIT ?
            """,
            [*keys, *scope_params, *cap_params, max(1, int(limit or 8))],
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    out = [dict(r) for r in rows]
    for row in out:
        row["source"] = "entity"
    return cap_hits_to_current_turn(out, current_turn)


def get_db_connection():
    from engine.memory.schema import get_db_connection as _get

    return _get()
