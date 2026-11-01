"""PUBLIC BARREL → ``engine.memory``.

ElephantTavern Deterministic State Layer (SQLite) — Tier 1 hard structured memory.
Kept import path: ``engine.memory_store``. Implementation lives in ``engine.memory``
(schema, identity, attributes, events). Tests monkeypatch ``DB_PATH`` here.
Do not add new persistence logic here — edit ``engine.memory``.
"""
from __future__ import annotations
from typing import Optional, Dict, Any

from engine.memory.schema import (
    DB_PATH as _SCHEMA_DB_PATH,
    ROOT,
    _SQLITE_VEC_AVAILABLE,
    _connect,
    _ensure_entities_world_scope,
    advance_world_time,
    ensure_memory_schema,
    ensure_schema,
    get_db_connection,
    get_world_time,
    memory_transaction,
)
from engine.memory.identity import (
    _normalize_world_id,
    coerce_scoped_session_id,
    create_entity,
    ensure_memory_event_id,
    get_entity_id_by_name,
    get_entity_ids_by_names,
    get_entity_name,
    get_location_parent_map,
    get_non_character_entities,
    normalize_memory_event_id,
    resolve_memory_event_id,
    world_id_from_context,
)
from engine.memory.attributes import (
    add_rule,
    bulk_set_attributes,
    bulk_set_relations,
    bootstrap_world_to_db,
    clear_rule_triggers,
    delete_attribute,
    delete_relation,
    delete_rule,
    get_active_attributes,
    get_active_attributes_bulk,
    get_active_relations,
    get_active_rules,
    get_baseline_attribute_sources_bulk,
    get_baseline_attributes_bulk,
    get_entity_memos,
    get_entity_voice,
    get_relationship_memo_text,
    get_session_attributes_bulk,
    push_state_to_db,
    purge_character_from_db,
    purge_world_from_db,
    resolve_entity_attributes_bulk,
    resolve_entity_attributes_for_context,
    set_attribute,
    set_relation,
    set_rule_triggers,
    sync_world_rules_to_db,
    update_rule,
    upsert_relationship_memo,
)
from engine.memory.events import (
    backfill_episodic_from_event_log,
    clone_session_memory_upto,
    count_episodic_for_session,
    delete_session_memory,
    delete_turn_episodic_event,
    fetch_active_semantic,
    fetch_all_episodic_for_keywords,
    fetch_procedural_for_retrieval,
    fetch_recent_episodic,
    insert_episodic,
    insert_procedural,
    insert_semantic,
    load_embedding_blob,
    log_event,
    rebind_session_memory,
    replace_turn_episodic_event,
    _delete_event_vec_rows,
)

def advance_world_clock(session_id: Optional[int], minutes: int, context: Optional[Dict[str, Any]] = None) -> None:
    """Advance live chrono and mirror SQLite ``world_clock`` from that truth."""
    if not minutes:
        return
    if context is not None:
        ch = context.setdefault("chrono", {})
        ch_mins = int(ch.get("minutes", 0)) + minutes
        ch_day = int(ch.get("day", 1))
        while ch_mins >= 24 * 60:
            ch_mins -= 24 * 60
            ch_day += 1
        ch["minutes"] = ch_mins
        ch["day"] = ch_day
        sync_world_clock_from_chrono(context)
        return
    from engine.memory.schema import advance_world_time

    advance_world_time(minutes)


def chrono_absolute_minutes(context: Optional[Dict[str, Any]]) -> int:
    """Monotonic in-world minute counter from live ``context[\"chrono\"]``."""
    ch = (context or {}).get("chrono") if isinstance(context, dict) else {}
    if not isinstance(ch, dict):
        ch = {}
    day = max(1, int(ch.get("day", 1)))
    minutes = max(0, min(24 * 60 - 1, int(ch.get("minutes", 0))))
    return (day - 1) * (24 * 60) + minutes


def sync_world_clock_from_chrono(context: Optional[Dict[str, Any]]) -> None:
    """Write SQLite ``world_clock.ticks`` from live HUD chrono (single stamp source)."""
    if not isinstance(context, dict):
        return
    from engine.chrono import format_clock
    from engine.memory.schema import _connect, ensure_schema

    ticks = chrono_absolute_minutes(context)
    ch = context.get("chrono") or {}
    display = format_clock(int(ch.get("minutes", 0) or 0))
    try:
        ensure_schema()
        conn = _connect()
        try:
            row = conn.execute("SELECT ticks, display FROM world_clock WHERE id = 1").fetchone()
            if row is not None and int(row["ticks"] or 0) == ticks and (row["display"] or "") == display:
                return
            conn.execute(
                "UPDATE world_clock SET ticks = ?, display = ? WHERE id = 1",
                (ticks, display),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:
        import logging

        logging.getLogger(__name__).warning("[world_clock] sync from chrono failed: %s", exc)

# Tests monkeypatch these on the barrel.
DB_PATH = _SCHEMA_DB_PATH
_schema_ready = False

__all__ = [name for name in dir() if not name.startswith("__")]
