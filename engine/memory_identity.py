"""World-scoped entity identity and session-id coercion."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import sqlite3
import uuid
import zlib

from engine.memory_schema import _connect, ensure_schema, get_world_time, owned_read_conn, owned_write_conn

def _normalize_world_id(world_id: str) -> str:
    raw = str(world_id or "").strip()
    if not raw:
        raise ValueError("world_id is required")
    return raw

def world_id_from_context(context: Optional[dict]) -> str:
    """Filesystem world slug for entity identity (includes dm_* sandboxes)."""
    if not isinstance(context, dict):
        raise ValueError("world_id requires a play context")
    sm = context.get("state_manager")
    name = getattr(sm, "world_name", None) if sm is not None else None
    if isinstance(name, str) and name.strip():
        return name.strip()
    for key in ("sandbox_world_id", "world", "world_id", "standalone_world"):
        val = context.get(key)
        if isinstance(val, str) and val.strip() and not val.strip().startswith("<"):
            return val.strip()
    raise ValueError("world_id missing from context")

def create_entity(
    name: str,
    entity_type: str,
    is_player: bool = False,
    *,
    world_id: str,
    conn: Optional[sqlite3.Connection] = None,
) -> int:
    world_id = _normalize_world_id(world_id)
    ensure_schema()
    with owned_write_conn(conn) as db:
        ticks, _ = get_world_time(conn=db)
        db.execute(
            "INSERT OR IGNORE INTO entities (name, type, world_id, is_player, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (name, entity_type, world_id, is_player, ticks, ticks),
        )
        row = db.execute(
            "SELECT id FROM entities WHERE world_id = ? AND name = ? COLLATE NOCASE",
            (world_id, name),
        ).fetchone()
        if not row:
            raise RuntimeError(f"create_entity failed for name={name!r} world_id={world_id!r}")
        return int(row["id"])

def get_entity_id_by_name(
    name: str,
    *,
    world_id: str,
    conn: Optional[sqlite3.Connection] = None,
) -> Optional[int]:
    world_id = _normalize_world_id(world_id)
    ensure_schema()
    with owned_read_conn(conn) as db:
        row = db.execute(
            "SELECT id FROM entities WHERE world_id = ? AND name = ? COLLATE NOCASE",
            (world_id, name),
        ).fetchone()
        return row["id"] if row else None

def get_entity_ids_by_names(names: List[str], *, world_id: str) -> Dict[str, int]:
    """Bulk name→entity_id lookup in a single query. Returns {name: id}."""
    if not names:
        return {}
    world_id = _normalize_world_id(world_id)
    ensure_schema()
    conn = _connect()
    try:
        placeholders = ",".join("?" for _ in names)
        lower_names = [str(n).lower() for n in names]
        cur = conn.execute(
            f"SELECT id, name FROM entities WHERE world_id = ? AND lower(name) IN ({placeholders})",
            [world_id, *lower_names],
        )
        by_lower = {str(row["name"]).lower(): int(row["id"]) for row in cur.fetchall()}
        return {n: by_lower[str(n).lower()] for n in names if str(n).lower() in by_lower}
    finally:
        conn.close()

def get_non_character_entities(*, world_id: str) -> Dict[str, int]:
    """Display name -> id for world objects/locations (everything that is not a character)."""
    world_id = _normalize_world_id(world_id)
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT id, name FROM entities WHERE world_id = ? AND (type IS NULL OR lower(type) != 'character')",
            (world_id,),
        )
        return {str(row["name"]): int(row["id"]) for row in cur.fetchall() if row["name"]}
    finally:
        conn.close()

def get_entity_name(entity_id: int) -> Optional[str]:
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT name FROM entities WHERE id = ?", (entity_id,)).fetchone()
        return str(row["name"]) if row and row["name"] is not None else None
    finally:
        conn.close()

def get_location_parent_map(*, world_id: str) -> Dict[str, str]:
    """Child location name (lower) -> parent location display name from location entities."""
    world_id = _normalize_world_id(world_id)
    ensure_schema()
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT e.name AS child_name, a.value AS parent_name
            FROM entities e
            JOIN attributes a ON a.entity_id = e.id AND a.superseded_by IS NULL
            WHERE e.world_id = ? AND e.type = 'location' AND a.key = 'location.parent'
            """,
            (world_id,),
        ).fetchall()
        out: Dict[str, str] = {}
        for row in rows:
            child = str(row["child_name"] or "").strip()
            parent = str(row["parent_name"] or "").strip()
            if child and parent:
                out[child.lower()] = parent
        return out
    finally:
        conn.close()

def _stable_event_id_from_string(raw: str) -> int:
    import zlib
    n = zlib.crc32(raw.encode("utf-8")) & 0x7FFFFFFF
    return n if n > 0 else 1

def ensure_memory_event_id(context: dict) -> int:
    """Return stable integer id for events/attributes; persist on context."""
    if not isinstance(context, dict):
        return 1
    existing = context.get("memory_event_id")
    if existing is not None:
        try:
            n = int(existing)
            if n > 0:
                context["memory_event_id"] = n
                return n
        except (TypeError, ValueError):
            pass
    raw = str(context.get("memory_session_id") or "").strip()
    if raw.isdigit():
        n = int(raw)
    elif raw:
        n = _stable_event_id_from_string(raw)
    else:
        import uuid
        raw = str(uuid.uuid4())
        context["memory_session_id"] = raw
        n = _stable_event_id_from_string(raw)
    context["memory_event_id"] = n
    return n

def resolve_memory_event_id(context: Optional[dict]) -> Optional[int]:
    if not context:
        return None
    try:
        return ensure_memory_event_id(context)
    except Exception:
        return None

def normalize_memory_event_id(session_ref: Any, context: Optional[dict] = None) -> int:
    """Resolve save-session string or context dict to integer events.session_id."""
    if context is not None and isinstance(context, dict):
        return ensure_memory_event_id(context)
    raw = str(session_ref or "").strip()
    if not raw:
        return 1
    if raw.isdigit():
        n = int(raw)
        return n if n > 0 else 1
    return _stable_event_id_from_string(raw)

def coerce_scoped_session_id(session_ref: Any) -> Optional[int]:
    """
    Normalize a caller-supplied session reference to the integer used by scoped tables.

    Returns None for an absent reference so unscoped writes stay unscoped, instead of
    collapsing onto session 1 the way normalize_memory_event_id does.
    """
    if session_ref is None:
        return None
    if isinstance(session_ref, bool):
        return None
    if isinstance(session_ref, int):
        return session_ref if session_ref > 0 else None
    raw = str(session_ref).strip()
    if not raw:
        return None
    return normalize_memory_event_id(raw)

