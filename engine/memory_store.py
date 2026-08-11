"""
ElephantTavern Deterministic State Layer (SQLite).
Implementation of the Tier 1 Hard Structured memory system.
"""

from __future__ import annotations
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import logging

logger = logging.getLogger(__name__)

from engine.paths import data_root

ROOT = data_root()
DB_PATH = ROOT / "saves" / "engine.db"

_schema_ready = False

# sqlite-vec extension - optional; loaded once per connection when available
try:
    import sqlite_vec as _sqlite_vec
    _SQLITE_VEC_AVAILABLE = True
except ImportError:
    _sqlite_vec = None
    _SQLITE_VEC_AVAILABLE = False


def _connect() -> sqlite3.Connection:
    path_str = str(DB_PATH)
    if path_str != ":memory:":
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path_str, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    if _SQLITE_VEC_AVAILABLE and _sqlite_vec is not None:
        try:
            conn.enable_load_extension(True)
            _sqlite_vec.load(conn)
            conn.enable_load_extension(False)
        except Exception as _e:
            logger.debug(f"sqlite-vec failed to load (non-fatal): {_e}")
    return conn


@contextmanager
def memory_transaction(conn: Optional[sqlite3.Connection] = None):
    """Single BEGIN/COMMIT wrapper for batch replay and checkpoint writes."""
    own = conn is None
    if own:
        conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if own:
            conn.close()


def _dedupe_entity_names(conn: sqlite3.Connection) -> None:
    """Merge duplicate entity rows (case-insensitive name) before UNIQUE index."""
    rows = conn.execute("SELECT id, name FROM entities ORDER BY id").fetchall()
    seen: Dict[str, int] = {}
    for row in rows:
        key = str(row["name"] or "").strip().lower()
        if not key:
            continue
        eid = int(row["id"])
        if key not in seen:
            seen[key] = eid
            continue
        keeper = seen[key]
        dup = eid
        conn.execute("UPDATE attributes SET entity_id = ? WHERE entity_id = ?", (keeper, dup))
        conn.execute("UPDATE relations SET subject_id = ? WHERE subject_id = ?", (keeper, dup))
        conn.execute("UPDATE relations SET object_id = ? WHERE object_id = ?", (keeper, dup))
        conn.execute("UPDATE agendas SET entity_id = ? WHERE entity_id = ?", (keeper, dup))
        conn.execute("UPDATE voices SET entity_id = ? WHERE entity_id = ?", (keeper, dup))
        conn.execute(
            "UPDATE relationship_memos SET subject_id = ? WHERE subject_id = ?",
            (keeper, dup),
        )
        conn.execute(
            "UPDATE relationship_memos SET object_id = ? WHERE object_id = ?",
            (keeper, dup),
        )
        conn.execute("UPDATE scene_summaries SET location_id = ? WHERE location_id = ?", (keeper, dup))
        conn.execute("DELETE FROM entities WHERE id = ?", (dup,))
        logger.warning("Merged duplicate entity id=%s into id=%s (name=%r)", dup, keeper, row["name"])


def _ensure_entities_name_unique(conn: sqlite3.Connection) -> None:
    try:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_entities_name ON entities(name COLLATE NOCASE)"
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        _dedupe_entity_names(conn)
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_entities_name ON entities(name COLLATE NOCASE)"
        )
        conn.commit()


def ensure_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    
    conn = _connect()
    try:
        conn.executescript("""
            -- Everything that exists in the world
            CREATE TABLE IF NOT EXISTS entities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                type TEXT NOT NULL, -- character | location | item | faction | concept
                is_player BOOLEAN DEFAULT FALSE,
                active BOOLEAN DEFAULT TRUE, -- false = dormant, not in active scenes
                created_at INTEGER, -- world clock timestamp
                updated_at INTEGER
            );

            -- All hard facts about entities (Tier 1)
            CREATE TABLE IF NOT EXISTS attributes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_id INTEGER REFERENCES entities(id),
                key TEXT NOT NULL, -- e.g. 'vitals.health', 'location.current'
                value TEXT NOT NULL, -- always stored as text, cast on read
                value_type TEXT NOT NULL, -- 'int' | 'float' | 'bool' | 'text' | 'ref'
                confidence REAL DEFAULT 1.0, -- 0.0-1.0
                source TEXT NOT NULL, -- 'architect' | 'analyst' | 'manual' | 'system'
                session_id INTEGER,
                turn_number INTEGER,
                superseded_by INTEGER REFERENCES attributes(id), -- null = current value
                created_at INTEGER
            );

            CREATE INDEX IF NOT EXISTS idx_attributes_current 
            ON attributes(entity_id, key) 
            WHERE superseded_by IS NULL;

            -- Relations between entities (the knowledge graph)
            CREATE TABLE IF NOT EXISTS relations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject_id INTEGER REFERENCES entities(id),
                predicate TEXT NOT NULL, -- 'trusts' | 'knows' | 'allied_with' | 'hostile_to'
                object_id INTEGER REFERENCES entities(id),
                strength REAL DEFAULT 0.5, -- 0.0-1.0
                valence TEXT NOT NULL, -- 'positive' | 'negative' | 'neutral' | 'complex'
                memo TEXT, -- short prose summary of this relationship
                memo_updated_at INTEGER,
                source TEXT NOT NULL,
                session_id INTEGER,
                superseded_by INTEGER REFERENCES relations(id),
                created_at INTEGER
            );

            -- NPC agendas (goals that advance independent of player interaction)
            CREATE TABLE IF NOT EXISTS agendas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_id INTEGER REFERENCES entities(id),
                goal TEXT NOT NULL,
                priority INTEGER DEFAULT 3, -- 1-5, 5 = acts immediately
                deadline INTEGER, -- world clock, nullable
                progress REAL DEFAULT 0.0, -- 0.0-1.0
                blocking_condition TEXT, -- null = unblocked
                triggered_by INTEGER REFERENCES events(id),
                resolved_at INTEGER, -- null = active
                created_at INTEGER
            );

            -- NPC voice fingerprints
            CREATE TABLE IF NOT EXISTS voices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_id INTEGER REFERENCES entities(id) UNIQUE,
                verbosity TEXT DEFAULT 'medium', -- terse | medium | verbose
                formality TEXT DEFAULT 'casual', -- formal | casual | mixed
                directness TEXT DEFAULT 'direct', -- direct | evasive | indirect
                characteristic TEXT, -- 2-3 things this character says or does
                avoids TEXT, -- things they would never say
                emotional_tell TEXT, -- how speech changes under stress
                updated_at INTEGER
            );

            -- Relationship memos (Tier 2 soft structured)
            CREATE TABLE IF NOT EXISTS relationship_memos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject_id INTEGER REFERENCES entities(id),
                object_id INTEGER REFERENCES entities(id),
                memo TEXT NOT NULL, -- prose summary of relationship state
                session_id INTEGER, -- when last updated
                created_at INTEGER,
                UNIQUE(subject_id, object_id)
            );

            -- Scene summaries (Tier 2 soft structured)
            CREATE TABLE IF NOT EXISTS scene_summaries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER,
                location_id INTEGER REFERENCES entities(id),
                summary TEXT NOT NULL, -- 2-4 sentence prose summary
                entities_present TEXT, -- JSON array of entity_ids
                created_at INTEGER
            );

            -- The full event log (immutable, append-only)
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                turn_number INTEGER NOT NULL,
                world_clock INTEGER, -- in-world time
                type TEXT NOT NULL, -- 'dialogue' | 'action' | 'state_change' | 'contradiction' | 'offscreen' | 'summary'
                content TEXT, -- raw text of the turn
                extractions_json TEXT, -- what the Analyst extracted
                injected_state_json TEXT, -- what was injected into the prompt
                is_milestone BOOLEAN DEFAULT 0, -- true if this is a key plot event
                created_at INTEGER -- wall clock (unix timestamp)
            );

            -- Full text search index over events and summaries
            CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5(
                content,
                session_id UNINDEXED,
                turn_number UNINDEXED
            );

            -- Legacy snapshots table removed; use checkpoints (JSON state) instead.

            -- Sessions
            CREATE TABLE IF NOT EXISTS memory_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                world_id INTEGER,
                started_at INTEGER,
                ended_at INTEGER,
                turn_count INTEGER DEFAULT 0,
                chronicle TEXT -- auto-generated at session end
            );

            -- World clock
            CREATE TABLE IF NOT EXISTS world_clock (
                id INTEGER PRIMARY KEY DEFAULT 1,
                ticks INTEGER DEFAULT 0, -- abstract time units
                display TEXT -- human-readable: "Day 3, Late Evening"
            );
            
            -- Initialize world clock if not exists
            INSERT OR IGNORE INTO world_clock (id, ticks, display) VALUES (1, 0, 'Day 1, Morning');

            -- Embedding store: one row per (event, model) pair
            CREATE TABLE IF NOT EXISTS event_embeddings (
                id          INTEGER PRIMARY KEY,
                event_id    INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
                embedding   BLOB NOT NULL,
                model       TEXT NOT NULL,
                created_at  INTEGER NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_event_embeddings_event_id
                ON event_embeddings(event_id);

            CREATE TABLE IF NOT EXISTS rules (
                id          INTEGER PRIMARY KEY,
                scope       TEXT NOT NULL,
                scope_id    INTEGER NOT NULL,
                rule_text   TEXT NOT NULL,
                active      BOOLEAN DEFAULT TRUE,
                created_at  INTEGER NOT NULL,
                updated_at  INTEGER NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_rules_scope
                ON rules(scope, scope_id)
                WHERE active = TRUE;
        """)
        conn.commit()

        # sqlite-vec virtual table requires the extension to be loaded.
        if _SQLITE_VEC_AVAILABLE and _sqlite_vec is not None:
            try:
                conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS event_vec "
                    "USING vec0(embedding float[768])"
                )
                conn.commit()
            except Exception as _e:
                logger.warning(f"Could not create event_vec table (sqlite-vec unavailable?): {_e}")

        # Repair events_fts if the internal FTS5 index is inconsistent.
        # This can happen when a prior process wrote shadow rows but the
        # inverted-index segment was left in a partial state.
        try:
            conn.execute("INSERT INTO events_fts(events_fts) VALUES ('integrity-check')")
            conn.commit()
        except Exception as fts_err:
            logger.warning("events_fts integrity-check failed: %s", fts_err)
            try:
                conn.execute("INSERT INTO events_fts(events_fts, rank) VALUES ('rebuild', NULL)")
                conn.commit()
            except Exception as rebuild_err:
                logger.warning("events_fts rebuild failed: %s", rebuild_err)

        # Ensure is_milestone column exists for legacy databases
        try:
            conn.execute("ALTER TABLE events ADD COLUMN is_milestone BOOLEAN DEFAULT 0")
            conn.commit()
        except sqlite3.OperationalError:
            pass  # column likely exists already

        try:
            conn.execute("ALTER TABLE events ADD COLUMN witnesses_json TEXT DEFAULT '[]'")
            conn.commit()
        except sqlite3.OperationalError:
            pass  # column likely exists already

        try:
            conn.execute("ALTER TABLE events ADD COLUMN memory_tier TEXT DEFAULT 'episodic'")
            conn.commit()
        except sqlite3.OperationalError:
            pass

        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_events_session_turn ON events(session_id, turn_number)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_events_session_tier_turn "
            "ON events(session_id, memory_tier, turn_number)"
        )

        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS checkpoints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                turn_number INTEGER NOT NULL,
                schema_version INTEGER NOT NULL,
                state_json TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                UNIQUE(session_id, turn_number)
            );
            CREATE INDEX IF NOT EXISTS idx_checkpoints_session_turn
                ON checkpoints(session_id, turn_number DESC);

            CREATE TABLE IF NOT EXISTS session_memory_stats (
                session_id INTEGER PRIMARY KEY,
                load_count INTEGER DEFAULT 0,
                checkpoint_interval INTEGER DEFAULT 50,
                last_load_at INTEGER
            );
            """
        )
        conn.commit()

        try:
            conn.execute("DROP TABLE IF EXISTS snapshots")
            conn.commit()
        except sqlite3.OperationalError:
            pass

        _ensure_entities_name_unique(conn)

        _schema_ready = True
    finally:
        conn.close()

# Helper methods for basic CRUD on the new schema

def get_world_time() -> Tuple[int, str]:
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT ticks, display FROM world_clock WHERE id = 1").fetchone()
        return (row['ticks'], row['display']) if row else (0, "Unknown")
    finally:
        conn.close()

def ensure_memory_schema(conn=None):
    """Legacy wrapper for API startup."""
    ensure_schema()

def advance_world_time(ticks: int, display_update: Optional[str] = None):
    ensure_schema()
    conn = _connect()

    try:
        if display_update:
            conn.execute("UPDATE world_clock SET ticks = ticks + ?, display = ? WHERE id = 1", (ticks, display_update))
        else:
            conn.execute("UPDATE world_clock SET ticks = ticks + ? WHERE id = 1", (ticks,))
        conn.commit()
    finally:
        conn.close()

def create_entity(name: str, entity_type: str, is_player: bool = False) -> int:
    ensure_schema()
    conn = _connect()
    try:
        ticks, _ = get_world_time()
        conn.execute(
            "INSERT OR IGNORE INTO entities (name, type, is_player, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (name, entity_type, is_player, ticks, ticks),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id FROM entities WHERE name = ? COLLATE NOCASE",
            (name,),
        ).fetchone()
        if not row:
            raise RuntimeError(f"create_entity failed for name={name!r}")
        return int(row["id"])
    finally:
        conn.close()

def _cast_attribute_value(val: Any, value_type: str) -> Any:
    vt = value_type or "text"
    if vt == "int":
        return int(val)
    if vt == "float":
        return float(val)
    if vt == "bool":
        return str(val).lower() == "true"
    if vt == "json":
        import json

        try:
            return json.loads(val)
        except Exception:
            return val
    return val


def _is_session_scoped_attribute(key: str) -> bool:
    from engine.analyst_attributes import is_session_scoped_attribute

    return is_session_scoped_attribute(key)


def _find_attribute_supersede_target(
    conn: sqlite3.Connection,
    entity_id: int,
    key: str,
    session_id: Optional[int],
) -> Optional[sqlite3.Row]:
    """Session-dynamic attrs supersede within the same session only."""
    if session_id is not None and _is_session_scoped_attribute(key):
        return conn.execute(
            """
            SELECT id FROM attributes
            WHERE entity_id = ? AND key = ? AND superseded_by IS NULL AND session_id = ?
            ORDER BY id DESC LIMIT 1
            """,
            (entity_id, key, session_id),
        ).fetchone()
    return conn.execute(
        "SELECT id FROM attributes WHERE entity_id = ? AND key = ? AND superseded_by IS NULL",
        (entity_id, key),
    ).fetchone()


# Sources that represent per-playthrough state rather than authored world truth.
_DYNAMIC_ATTRIBUTE_SOURCES = frozenset({"analyst", "ese", "system"})


def get_baseline_attributes_bulk(entity_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """Architect/bootstrap attrs (``session_id IS NULL``) — shared world defaults."""
    if not entity_ids:
        return {}
    ensure_schema()
    conn = _connect()
    try:
        placeholders = ",".join("?" for _ in entity_ids)
        cur = conn.execute(
            f"""
            SELECT entity_id, key, value, value_type
            FROM attributes
            WHERE entity_id IN ({placeholders})
              AND superseded_by IS NULL
              AND session_id IS NULL
            """,
            entity_ids,
        )
        res = {eid: {} for eid in entity_ids}
        for row in cur.fetchall():
            res[row["entity_id"]][row["key"]] = _cast_attribute_value(row["value"], row["value_type"])
        return res
    finally:
        conn.close()


def get_baseline_attribute_sources_bulk(entity_ids: List[int]) -> Dict[int, Dict[str, str]]:
    """``{entity_id: {key: source}}`` for baseline rows, to tell world state from dynamic state."""
    if not entity_ids:
        return {}
    ensure_schema()
    conn = _connect()
    try:
        placeholders = ",".join("?" for _ in entity_ids)
        cur = conn.execute(
            f"""
            SELECT entity_id, key, source
            FROM attributes
            WHERE entity_id IN ({placeholders})
              AND superseded_by IS NULL
              AND session_id IS NULL
            """,
            entity_ids,
        )
        res: Dict[int, Dict[str, str]] = {eid: {} for eid in entity_ids}
        for row in cur.fetchall():
            res[row["entity_id"]][row["key"]] = str(row["source"] or "")
        return res
    finally:
        conn.close()


def get_session_attributes_bulk(
    entity_ids: List[int],
    session_event_id: int,
    max_turn: int = 0,
) -> Dict[int, Dict[str, Any]]:
    """Active session-tagged attributes at ``max_turn`` (fork-aware, per-session isolation)."""
    if not entity_ids or not session_event_id:
        return {}
    ensure_schema()
    max_turn = int(max_turn)
    conn = _connect()
    try:
        placeholders = ",".join("?" for _ in entity_ids)
        cur = conn.execute(
            f"""
            SELECT a.entity_id, a.key, a.value, a.value_type
            FROM attributes a
            WHERE a.entity_id IN ({placeholders})
              AND a.session_id = ?
              AND COALESCE(a.turn_number, 0) <= ?
              AND NOT EXISTS (
                  SELECT 1 FROM attributes s
                  WHERE s.session_id = a.session_id
                    AND s.entity_id = a.entity_id
                    AND s.key = a.key
                    AND s.id != a.id
                    AND COALESCE(s.turn_number, 0) <= ?
                    AND s.id > a.id
              )
              AND a.value != ''
            """,
            (*entity_ids, session_event_id, max_turn, max_turn),
        )
        res = {eid: {} for eid in entity_ids}
        for row in cur.fetchall():
            res[row["entity_id"]][row["key"]] = _cast_attribute_value(row["value"], row["value_type"])
        return res
    finally:
        conn.close()


def resolve_entity_attributes_bulk(
    entity_ids: List[int],
    *,
    session_event_id: Optional[int] = None,
    max_turn: int = 0,
) -> Dict[int, Dict[str, Any]]:
    """
    Merge world bootstrap attrs with session-scoped dynamic state.
    Dynamic keys from other sessions never leak in.
    """
    if not entity_ids:
        return {}
    if not session_event_id:
        return get_active_attributes_bulk(entity_ids)

    from engine.analyst_attributes import is_session_scoped_attribute

    baseline = get_baseline_attributes_bulk(entity_ids)
    baseline_sources = get_baseline_attribute_sources_bulk(entity_ids)
    session_attrs = get_session_attributes_bulk(entity_ids, session_event_id, max_turn)
    merged: Dict[int, Dict[str, Any]] = {}
    for eid in entity_ids:
        row = dict(baseline.get(eid) or {})
        sources = baseline_sources.get(eid) or {}
        for key in list(row.keys()):
            # Untagged dynamic writes would otherwise read as world defaults in
            # every session. Architect-authored starting state is world truth
            # and must survive, or a character begins play with no inventory,
            # mood or location on record.
            if is_session_scoped_attribute(key) and sources.get(key) in _DYNAMIC_ATTRIBUTE_SOURCES:
                row.pop(key, None)
        row.update(session_attrs.get(eid) or {})
        merged[eid] = row
    return merged


def resolve_entity_attributes_for_context(
    entity_ids: List[int],
    context: Optional[dict],
) -> Dict[int, Dict[str, Any]]:
    if not entity_ids:
        return {}
    if bool((context or {}).get("memory_isolated")):
        return {}
    session_event_id = resolve_memory_event_id(context)
    if not session_event_id:
        return get_active_attributes_bulk(entity_ids)
    turn = int((context or {}).get("turn_count") or 0)
    return resolve_entity_attributes_bulk(
        entity_ids,
        session_event_id=session_event_id,
        max_turn=turn,
    )


def set_attribute(entity_id: int, key: str, value: Any, value_type: str, confidence: float = 1.0, source: str = 'manual', session_id: Optional[int] = None, turn_number: Optional[int] = None):
    ensure_schema()
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        old_attr = _find_attribute_supersede_target(conn, entity_id, key, session_id)
        cur = conn.execute(
            "INSERT INTO attributes (entity_id, key, value, value_type, confidence, source, session_id, turn_number, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (entity_id, key, str(value), value_type, confidence, source, session_id, turn_number, int(datetime.now().timestamp())),
        )
        new_id = cur.lastrowid
        if old_attr:
            conn.execute(
                "UPDATE attributes SET superseded_by = ? WHERE id = ?",
                (new_id, old_attr["id"]),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def _find_relation_supersede_target(
    conn: sqlite3.Connection,
    subject_id: int,
    predicate: str,
    object_id: int,
    session_id: Optional[int],
) -> Optional[sqlite3.Row]:
    if session_id is not None:
        return conn.execute(
            """
            SELECT id FROM relations
            WHERE subject_id = ? AND predicate = ? AND object_id = ?
              AND superseded_by IS NULL AND session_id = ?
            ORDER BY id DESC LIMIT 1
            """,
            (subject_id, predicate, object_id, session_id),
        ).fetchone()
    return conn.execute(
        """
        SELECT id FROM relations
        WHERE subject_id = ? AND predicate = ? AND object_id = ? AND superseded_by IS NULL
        """,
        (subject_id, predicate, object_id),
    ).fetchone()


def set_relation(subject_id: int, predicate: str, object_id: int, strength: float = 0.5, valence: str = 'neutral', memo: Optional[str] = None, source: str = 'analyst', session_id: Optional[int] = None):
    ensure_schema()
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        old_rel = _find_relation_supersede_target(conn, subject_id, predicate, object_id, session_id)
        cur = conn.execute(
            "INSERT INTO relations (subject_id, predicate, object_id, strength, valence, memo, source, session_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (subject_id, predicate, object_id, strength, valence, memo, source, session_id, int(datetime.now().timestamp())),
        )
        new_id = cur.lastrowid
        if old_rel:
            conn.execute(
                "UPDATE relations SET superseded_by = ? WHERE id = ?",
                (new_id, old_rel["id"]),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def delete_attribute(entity_id: int, key: str) -> bool:
    """Remove the active attribute value for an entity key (Analyst revert).
    Marks the active row as superseded by a sentinel so get_active_attributes
    omits it. Returns True if a row was actually cleared."""
    ensure_schema()
    conn = _connect()
    try:
        # Find the currently active attribute row
        cur = conn.execute(
            "SELECT id FROM attributes WHERE entity_id = ? AND key = ? AND superseded_by IS NULL",
            (entity_id, key),
        )
        row = cur.fetchone()
        if not row:
            return False
        # Insert a tombstone (empty string value) to supersede it
        from datetime import datetime
        cur2 = conn.execute(
            "INSERT INTO attributes (entity_id, key, value, value_type, confidence, source, created_at) "
            "VALUES (?, ?, '', 'string', 1.0, 'manual_revert', ?)",
            (entity_id, key, int(datetime.now().timestamp())),
        )
        tombstone_id = cur2.lastrowid
        conn.execute(
            "UPDATE attributes SET superseded_by = ? WHERE id = ?",
            (tombstone_id, row["id"]),
        )
        conn.commit()
        return True
    finally:
        conn.close()


def delete_relation(subject_id: int, predicate: str, object_id: int) -> bool:
    """Remove an active relation (Analyst revert). Marks the row superseded.
    Returns True if a row was actually cleared."""
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT id FROM relations "
            "WHERE subject_id = ? AND predicate = ? AND object_id = ? AND superseded_by IS NULL",
            (subject_id, predicate, object_id),
        )
        row = cur.fetchone()
        if not row:
            return False
        from datetime import datetime
        cur2 = conn.execute(
            "INSERT INTO relations (subject_id, predicate, object_id, strength, valence, source, created_at) "
            "VALUES (?, ?, ?, 0, 'neutral', 'manual_revert', ?)",
            (subject_id, predicate, object_id, int(datetime.now().timestamp())),
        )
        tombstone_id = cur2.lastrowid
        conn.execute(
            "UPDATE relations SET superseded_by = ? WHERE id = ?",
            (tombstone_id, row["id"]),
        )
        conn.commit()
        return True
    finally:
        conn.close()


def get_active_attributes(entity_id: int) -> Dict[str, Any]:
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT key, value, value_type FROM attributes WHERE entity_id = ? AND superseded_by IS NULL",
            (entity_id,)
        )
        attrs = {}
        for row in cur.fetchall():
            val = row['value']
            vt = row['value_type']
            if vt == 'int': val = int(val)
            elif vt == 'float': val = float(val)
            elif vt == 'bool': val = val.lower() == 'true'
            attrs[row['key']] = val
        return attrs
    finally:
        conn.close()

def get_entity_id_by_name(name: str) -> Optional[int]:
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT id FROM entities WHERE name = ? COLLATE NOCASE",
            (name,),
        ).fetchone()
        return row["id"] if row else None
    finally:
        conn.close()

def get_entity_ids_by_names(names: List[str]) -> Dict[str, int]:
    """Bulk name→entity_id lookup in a single query. Returns {name: id}."""
    if not names:
        return {}
    ensure_schema()
    conn = _connect()
    try:
        placeholders = ",".join("?" for _ in names)
        lower_names = [str(n).lower() for n in names]
        cur = conn.execute(
            f"SELECT id, name FROM entities WHERE lower(name) IN ({placeholders})",
            lower_names,
        )
        by_lower = {str(row["name"]).lower(): int(row["id"]) for row in cur.fetchall()}
        return {n: by_lower[str(n).lower()] for n in names if str(n).lower() in by_lower}
    finally:
        conn.close()


def get_non_character_entities() -> Dict[str, int]:
    """Display name -> id for world objects/locations (everything that is not a character)."""
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT id, name FROM entities WHERE type IS NULL OR lower(type) != 'character'"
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


def get_location_parent_map() -> Dict[str, str]:
    """Child location name (lower) -> parent location display name from location entities."""
    ensure_schema()
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT e.name AS child_name, a.value AS parent_name
            FROM entities e
            JOIN attributes a ON a.entity_id = e.id AND a.superseded_by IS NULL
            WHERE e.type = 'location' AND a.key = 'location.parent'
            """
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


def get_active_rules(scope: str, scope_id: int) -> List[Dict[str, Any]]:
    """Get all active rules for a given scope (world or character)."""
    ensure_schema()
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, scope, scope_id, rule_text
            FROM rules
            WHERE scope = ? AND scope_id = ? AND active = TRUE
            ORDER BY id ASC
            """,
            (scope, scope_id),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def add_rule(scope: str, scope_id: int, rule_text: str) -> int:
    """Add a rule. Returns the new rule id."""
    ensure_schema()
    conn = get_db_connection()
    try:
        cur = conn.execute(
            """
            INSERT INTO rules (scope, scope_id, rule_text, active, created_at, updated_at)
            VALUES (?, ?, ?, TRUE, unixepoch(), unixepoch())
            """,
            (scope, scope_id, rule_text.strip()),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def update_rule(rule_id: int, rule_text: str) -> None:
    ensure_schema()
    conn = get_db_connection()
    try:
        conn.execute(
            """
            UPDATE rules SET rule_text = ?, updated_at = unixepoch()
            WHERE id = ?
            """,
            (rule_text.strip(), rule_id),
        )
        conn.commit()
    finally:
        conn.close()


def delete_rule(rule_id: int) -> None:
    """Soft delete - sets active = FALSE."""
    ensure_schema()
    conn = get_db_connection()
    try:
        conn.execute(
            """
            UPDATE rules SET active = FALSE, updated_at = unixepoch()
            WHERE id = ?
            """,
            (rule_id,),
        )
        conn.commit()
    finally:
        conn.close()


def get_entity_voice(entity_id: int) -> Optional[Dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM voices WHERE entity_id = ?", (entity_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()

def get_entity_memos(entity_id: int) -> List[Dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            """SELECT m.*, e.name as object_name 
               FROM relationship_memos m 
               JOIN entities e ON m.object_id = e.id 
               WHERE m.subject_id = ?""", 
            (entity_id,)
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_relationship_memo_text(subject_name: str, object_name: str) -> Optional[str]:
    subject = str(subject_name or "").strip()
    obj = str(object_name or "").strip()
    if not subject or not obj:
        return None
    sub_id = get_entity_id_by_name(subject)
    obj_id = get_entity_id_by_name(obj)
    if not sub_id or not obj_id:
        return None
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT memo FROM relationship_memos WHERE subject_id = ? AND object_id = ?",
            (sub_id, obj_id),
        ).fetchone()
        if not row:
            return None
        text = str(row["memo"] or "").strip()
        return text or None
    finally:
        conn.close()


def upsert_relationship_memo(
    subject_name: str,
    object_name: str,
    memo: str,
    session_id: Optional[int] = None,
) -> None:
    """Authoring/runtime: store prose backstory for a directed character pair."""
    subject = str(subject_name or "").strip()
    obj = str(object_name or "").strip()
    text = str(memo or "").strip()
    if not subject or not obj:
        return
    sub_id = create_entity(subject, "character")
    obj_id = create_entity(obj, "character")
    conn = _connect()
    try:
        if not text:
            conn.execute(
                "DELETE FROM relationship_memos WHERE subject_id = ? AND object_id = ?",
                (sub_id, obj_id),
            )
            conn.commit()
            return
        now = int(datetime.now().timestamp())
        conn.execute(
            """
            INSERT INTO relationship_memos (subject_id, object_id, memo, session_id, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(subject_id, object_id) DO UPDATE SET
                memo = excluded.memo,
                session_id = excluded.session_id,
                created_at = excluded.created_at
            """,
            (sub_id, obj_id, text, session_id, now),
        )
        conn.commit()
    finally:
        conn.close()

def log_event(
    session_id: int,
    turn_number: int,
    event_type: str,
    content: str,
    extractions: Optional[Dict] = None,
    injected_state: Optional[Dict] = None,
    is_milestone: bool = False,
    witnesses: Optional[List[str]] = None,
):
    from engine.witness_utils import normalize_witness_names

    ensure_schema()
    witness_names = normalize_witness_names(witnesses)
    witnesses_json = json.dumps(witness_names)
    memory_tier = _memory_tier_for_event(
        event_type, is_milestone=bool(is_milestone), extractions=extractions
    )
    if event_type == "turn" and not witness_names:
        logger.warning(
            "log_event turn %s session %s logged with empty witnesses_json",
            turn_number,
            session_id,
        )
    conn = _connect()
    try:
        ticks, _ = get_world_time()
        now = int(datetime.now().timestamp())
        cur = conn.execute(
            """INSERT INTO events 
               (session_id, turn_number, world_clock, type, content, extractions_json, injected_state_json, is_milestone, witnesses_json, memory_tier, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                session_id, turn_number, ticks, event_type, content,
                json.dumps(extractions) if extractions else None,
                json.dumps(injected_state) if injected_state else None,
                int(is_milestone),
                witnesses_json,
                memory_tier,
                now,
            ),
        )
        event_id = cur.lastrowid
        
        if content:
            conn.execute(
                "INSERT INTO events_fts(rowid, content) VALUES (last_insert_rowid(), ?)",
                (content,)
            )
            
        conn.commit()
        return event_id
    finally:
        conn.close()


def replace_turn_episodic_event(
    session_id: int,
    turn_number: int,
    content: str,
    *,
    witnesses: Optional[List[str]] = None,
) -> int:
    """Replace canonical turn episodic rows for one turn (commit-on-advance / regen-safe)."""
    ensure_schema()
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT id FROM events WHERE session_id = ? AND turn_number = ? AND type = 'turn'",
            (session_id, int(turn_number)),
        ).fetchall()
        for row in rows:
            eid = int(row["id"])
            conn.execute("DELETE FROM events_fts WHERE rowid = ?", (eid,))
            try:
                conn.execute("DELETE FROM event_embeddings WHERE event_id = ?", (eid,))
            except Exception:
                pass
            conn.execute("DELETE FROM events WHERE id = ?", (eid,))
        conn.commit()
    finally:
        conn.close()
    return log_event(session_id, int(turn_number), "turn", content, witnesses=witnesses)

# Session id mapping (string session id → integer events.session_id)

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


def _memory_tier_for_event(
    event_type: str,
    *,
    is_milestone: bool = False,
    extractions: Optional[Dict] = None,
) -> str:
    et = str(event_type or "").strip().lower()
    if is_milestone or et in {"milestone", "lore_invalidate"}:
        return "core"
    if et == "ese_ledger":
        ops = []
        if isinstance(extractions, dict):
            raw_ops = extractions.get("ese_ops")
            if isinstance(raw_ops, list):
                ops = raw_ops
        core_types = {
            "attribute",
            "relation",
            "milestone",
            "combat_state",
            "spawn_entity",
            "despawn_entity",
            "vitals_delta",
            "lore_invalidate",
        }
        if any(str(o.get("type") or "") in core_types for o in ops if isinstance(o, dict)):
            return "core"
        return "episodic"
    if et in {"combat_state", "spawn_entity", "despawn_entity"}:
        return "core"
    return "episodic"


# Legacy episodic API

def insert_episodic(session_id: str, content: str, turn_number: int, keywords: str = "", character_id: str = "", embedding_json: Optional[str] = None) -> int:
    sid_raw = (session_id or "").strip()
    if not sid_raw:
        return 0
    if sid_raw.isdigit():
        sid_int = int(sid_raw)
    else:
        sid_int = _stable_event_id_from_string(sid_raw)
    return log_event(sid_int, turn_number, 'action', content)


def count_episodic_for_session(session_id: str) -> int:
    """How many episodic rows exist for this memory session id (maps to `events`)."""
    sid_raw = (session_id or "").strip()
    if not sid_raw:
        return 0
    if sid_raw.isdigit():
        sid_int = int(sid_raw)
    else:
        sid_int = _stable_event_id_from_string(sid_raw)
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM events WHERE session_id = ?",
            (sid_int,),
        ).fetchone()
        return int(row["n"] if row is not None else 0)
    finally:
        conn.close()


def backfill_episodic_from_event_log(session_id: str, event_log: Any) -> None:
    """
    Populate episodic/event rows from a restored session `event_log` so retrieval has history
    after loading an older save that predates DB-backed episodic rows.
    """
    sid = (session_id or "").strip()
    if not sid or not isinstance(event_log, list):
        return
    for item in event_log:
        if not isinstance(item, dict):
            continue
        try:
            turn = int(item.get("turn") or 0)
        except (TypeError, ValueError):
            turn = 0
        typ = str(item.get("type") or "event").strip() or "event"
        detail = str(item.get("detail") or item.get("text") or "").strip()
        char = str(item.get("character") or "").strip()
        parts = [p for p in (typ, char, detail) if p]
        content = " — ".join(parts)[:2000].strip()
        if not content:
            continue
        try:
            insert_episodic(sid, content, turn, keywords=typ[:120])
        except Exception:
            continue

def insert_semantic(session_id: str, subject: str, predicate: str, object_val: str, turn_number: int, keywords: str = "", embedding_json: Optional[str] = None) -> int:
    # Heuristic: try to find or create entity for subject
    conn = _connect()
    try:
        cur = conn.execute("SELECT id FROM entities WHERE name = ?", (subject,))
        row = cur.fetchone()
        if row:
            entity_id = row['id']
        else:
            entity_id = create_entity(subject, 'character' if 'has' in predicate.lower() or 'is' in predicate.lower() else 'concept')
        
        # Check if it's a relation (object is another potential entity)
        # For simplicity in shim, we'll store as attribute
        set_attribute(entity_id, f"legacy.{predicate}", object_val, 'text', source='analyst', session_id=session_id, turn_number=turn_number)
        return 0 # Old system didn't strictly use the return ID for much
    finally:
        conn.close()

def insert_procedural(world_id: str, content: str, keywords: str = "", source: str = "router", session_id: Optional[str] = None, embedding_json: Optional[str] = None) -> int:
    # Procedural knowledge can be stored as a world-entity attribute
    conn = _connect()
    try:
        cur = conn.execute("SELECT id FROM entities WHERE name = ? AND type = 'concept'", (world_id,))
        row = cur.fetchone()
        if row:
            entity_id = row['id']
        else:
            entity_id = create_entity(world_id, 'concept')
        
        set_attribute(entity_id, "procedural_rule", content, 'text', source=source, session_id=session_id)
        return 0
    finally:
        conn.close()

def fetch_recent_episodic(session_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT id, content, turn_number, type as keywords, created_at as timestamp FROM events WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, limit)
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

def fetch_active_semantic(session_id: str, max_rows: int = 2000) -> List[Dict[str, Any]]:
    # Map back to triples for old retriever
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            """SELECT e.name as subject, a.key as predicate, a.value as object, a.turn_number, a.confidence as embedding 
               FROM attributes a JOIN entities e ON a.entity_id = e.id 
               WHERE a.session_id = ? AND a.superseded_by IS NULL LIMIT ?""",
            (session_id, max_rows)
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

def fetch_all_episodic_for_keywords(session_id: str, max_rows: int = 800) -> List[Dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT id, content, turn_number, type as keywords, NULL as embedding FROM events WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, max_rows)
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

def fetch_procedural_for_retrieval(world_id: str, session_id: str, max_rows: int = 400) -> List[Dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            """SELECT a.value as content, a.key as keywords, NULL as embedding 
               FROM attributes a JOIN entities e ON a.entity_id = e.id 
               WHERE e.name = ? AND e.type = 'concept' AND a.key LIKE 'procedural%' AND a.superseded_by IS NULL LIMIT ?""",
            (world_id, max_rows)
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

def load_embedding_blob(blob: Any) -> Optional[List[float]]:
    # New engine doesn't currently store binary embeddings directly in sqlite
    return None

def delete_session_memory(session_id: str, context: Optional[dict] = None) -> None:
    ensure_schema()
    sid = normalize_memory_event_id(session_id, context)
    conn = _connect()
    try:
        conn.execute("DELETE FROM events WHERE session_id = ?", (sid,))
        conn.execute("DELETE FROM attributes WHERE session_id = ?", (sid,))
        conn.execute("DELETE FROM relations WHERE session_id = ?", (sid,))
        conn.execute("DELETE FROM checkpoints WHERE session_id = ?", (sid,))
        conn.execute("DELETE FROM session_memory_stats WHERE session_id = ?", (sid,))
        conn.commit()
    finally:
        conn.close()

def bootstrap_world_to_db(world_name: str, world_data: Dict[str, Any], characters: Dict[str, Any]):
    """
    Initial bootstrap of world rules and characters into the deterministic state layer.
    Called by The Architect (or legacy loader fallback).
    Uses bulk_set_attributes for atomic commit.
    """
    ensure_schema()
    world_id = create_entity(world_name, 'concept')
    world_attrs = []
    for key, val in world_data.items():
        if isinstance(val, str):
            world_attrs.append({
                'entity_id': world_id, 'key': f"world.{key}",
                'value': val, 'value_type': 'text', 'source': 'architect'
            })
        elif isinstance(val, dict) and key == 'sections':
            for sk, sv in val.items():
                world_attrs.append({
                    'entity_id': world_id, 'key': f"world.rule.{sk}",
                    'value': str(sv), 'value_type': 'text', 'source': 'architect'
                })
    if world_attrs:
        bulk_set_attributes(world_attrs)

    all_char_attrs = []
    for char_key, cdata in characters.items():
        is_player = cdata.get('type') == 'persona' or char_key == 'player'
        char_id = create_entity(cdata.get('name', char_key), 'character', is_player=is_player)

        # Basic stats
        stats = cdata.get('state', {}).get('stats', {})
        for sk, sv in stats.items():
            all_char_attrs.append({
                'entity_id': char_id, 'key': f"vitals.{sk}",
                'value': sv, 'value_type': 'int' if isinstance(sv, int) else 'float',
                'source': 'architect'
            })

        # Appearance, Personality, etc.
        for fld in ['appearance', 'personality', 'psychology_and_rp', 'speech_style', 'combat_behavior']:
            val = cdata.get(fld)
            if val:
                all_char_attrs.append({
                    'entity_id': char_id, 'key': f"profile.{fld}",
                    'value': val, 'value_type': 'text', 'source': 'architect'
                })

        # Inventory
        inv = cdata.get('state', {}).get('inventory', [])
        if inv:
            all_char_attrs.append({
                'entity_id': char_id, 'key': 'inventory.json',
                'value': json.dumps(inv), 'value_type': 'text', 'source': 'architect'
            })
    if all_char_attrs:
        bulk_set_attributes(all_char_attrs)

def push_state_to_db(character: Dict[str, Any], session_id: Optional[int] = None, turn_number: Optional[int] = None):
    """
    Push engine-modified state (like DoT damage or cooldowns) to the DB.
    Uses bulk_set_attributes for atomic single-transaction commit.
    """
    name = character.get("name")
    eid = get_entity_id_by_name(name)
    if not eid:
        return

    changes = []
    stats = character.get("state", {}).get("stats", {})
    for sk, sv in stats.items():
        changes.append({
            'entity_id': eid, 'key': f"vitals.{sk}",
            'value': sv, 'value_type': 'int' if isinstance(sv, int) else 'float',
            'source': 'system', 'session_id': session_id, 'turn_number': turn_number
        })

    statuses = character.get("state", {}).get("status_effects", {})
    for sk, sv in statuses.items():
        changes.append({
            'entity_id': eid, 'key': f"status.{sk}",
            'value': sv, 'value_type': 'int',
            'source': 'system', 'session_id': session_id, 'turn_number': turn_number
        })

    conditions = character.get("state", {}).get("conditions", [])
    if conditions:
        changes.append({
            'entity_id': eid, 'key': 'status.conditions',
            'value': ','.join(conditions), 'value_type': 'text',
            'source': 'system', 'session_id': session_id, 'turn_number': turn_number
        })

    if changes:
        bulk_set_attributes(changes)

def pull_state_from_db(character: Dict[str, Any]):
    """
    Pull deterministic state from DB into the in-memory object so legacy logic stays synchronized.
    """
    name = character.get("name")
    eid = get_entity_id_by_name(name)
    if not eid:
        return
        
    attrs = get_active_attributes(eid)
    
    stats = character.setdefault("state", {}).setdefault("stats", {})
    for k, v in attrs.items():
        if k.startswith("vitals."):
            stat_name = k.split(".", 1)[1]
            try:
                stats[stat_name] = int(v) if float(v).is_integer() else float(v)
            except (ValueError, TypeError):
                pass
                
    conditions_str = attrs.get("status.conditions")
    if conditions_str:
        character["state"]["conditions"] = [c.strip() for c in str(conditions_str).split(",") if c.strip()]


def get_active_relations(session_id: Optional[Any] = None, context: Optional[dict] = None) -> List[Dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        query = """SELECT s.name as subject, r.predicate, o.name as object, r.strength, r.valence 
                   FROM relations r 
                   JOIN entities s ON r.subject_id = s.id 
                   JOIN entities o ON r.object_id = o.id 
                   WHERE r.superseded_by IS NULL"""
        params: tuple = ()
        if session_id is not None and str(session_id).strip():
            sid = normalize_memory_event_id(session_id, context)
            query += " AND r.session_id = ?"
            params = (sid,)
        cur = conn.execute(query, params) if params else conn.execute(query)
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

def rollback_session_memory(session_id: str, max_turn: int, context: Optional[dict] = None) -> None:
    """
    Drop episodic events and analyst attribute rows recorded after ``max_turn``.
    Repairs attribute heads when the current row for a key was deleted.
    """
    sid = normalize_memory_event_id(session_id, context)
    max_turn = int(max_turn)
    ensure_schema()
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT id FROM events WHERE session_id = ? AND COALESCE(turn_number, 0) > ?",
            (sid, max_turn),
        )
        doomed_event_ids = [int(r["id"]) for r in cur.fetchall()]
        conn.execute(
            "DELETE FROM events WHERE session_id = ? AND COALESCE(turn_number, 0) > ?",
            (sid, max_turn),
        )
        if doomed_event_ids:
            placeholders = ",".join("?" * len(doomed_event_ids))
            conn.execute(f"DELETE FROM events_fts WHERE rowid IN ({placeholders})", doomed_event_ids)
            try:
                conn.execute(
                    f"DELETE FROM event_embeddings WHERE event_id IN ({placeholders})",
                    doomed_event_ids,
                )
            except Exception:
                pass
        conn.execute(
            "DELETE FROM checkpoints WHERE session_id = ? AND turn_number > ?",
            (sid, max_turn),
        )
        cur = conn.execute(
            """
            SELECT id, entity_id, key
            FROM attributes
            WHERE session_id = ? AND COALESCE(turn_number, 0) > ?
            """,
            (sid, max_turn),
        )
        doomed = [dict(r) for r in cur.fetchall()]
        if doomed:
            doomed_ids = [r["id"] for r in doomed]
            placeholders = ",".join("?" * len(doomed_ids))
            conn.execute(
                f"UPDATE attributes SET superseded_by = NULL WHERE superseded_by IN ({placeholders})",
                doomed_ids,
            )
            conn.execute(
                f"DELETE FROM attributes WHERE id IN ({placeholders})",
                doomed_ids,
            )
            for row in doomed:
                cur2 = conn.execute(
                    """
                    SELECT id FROM attributes
                    WHERE entity_id = ? AND key = ? AND superseded_by IS NULL
                      AND (session_id IS NULL OR session_id = ?)
                      AND COALESCE(turn_number, 0) <= ?
                    ORDER BY id DESC LIMIT 1
                    """,
                    (row["entity_id"], row["key"], sid, max_turn),
                )
                if cur2.fetchone() is None:
                    cur3 = conn.execute(
                        """
                        SELECT id FROM attributes
                        WHERE entity_id = ? AND key = ?
                          AND COALESCE(turn_number, 0) <= ?
                        ORDER BY id DESC LIMIT 1
                        """,
                        (row["entity_id"], row["key"], max_turn),
                    )
                    pick = cur3.fetchone()
                    if pick:
                        conn.execute(
                            "UPDATE attributes SET superseded_by = NULL WHERE id = ?",
                            (pick["id"],),
                        )
        cur_ev = conn.execute(
            "SELECT MAX(created_at) AS ts FROM events WHERE session_id = ? AND COALESCE(turn_number, 0) = ?",
            (sid, max_turn),
        )
        row_ev = cur_ev.fetchone()
        cutoff = row_ev["ts"] if row_ev and row_ev["ts"] is not None else None
        if cutoff is not None:
            conn.execute(
                "DELETE FROM relations WHERE session_id = ? AND created_at > ?",
                (sid, cutoff),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def clone_session_memory_upto(
    src_sid: str,
    dst_sid: str,
    max_turn: int,
    *,
    src_context: Optional[dict] = None,
    dst_context: Optional[dict] = None,
) -> None:
    """Copy episodic events through ``max_turn`` into a new branch memory session."""
    src = normalize_memory_event_id(src_sid, src_context)
    dst = normalize_memory_event_id(dst_sid, dst_context)
    if not src or not dst or src == dst:
        return
    max_turn = int(max_turn)
    ensure_schema()
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO events (
                session_id, turn_number, world_clock, type, content,
                extractions_json, injected_state_json, is_milestone, witnesses_json, memory_tier, created_at
            )
            SELECT ?, turn_number, world_clock, type, content,
                   extractions_json, injected_state_json, is_milestone, witnesses_json, memory_tier, created_at
            FROM events
            WHERE session_id = ? AND COALESCE(turn_number, 0) <= ?
            """,
            (dst, src, max_turn),
        )

        # ── 2. Active attributes at the fork point ────────────────────────────
        # "Active at max_turn" = the most-recent row per (entity_id, key) that
        # was written at or before max_turn and is not superseded by any row
        # that was also written at or before max_turn.
        cur_attrs = conn.execute(
            """
            SELECT a.entity_id, a.key, a.value, a.value_type, a.confidence, a.source
            FROM attributes a
            WHERE a.session_id = ?
              AND COALESCE(a.turn_number, 0) <= ?
              AND NOT EXISTS (
                  SELECT 1 FROM attributes s
                  WHERE s.session_id = a.session_id
                    AND s.entity_id = a.entity_id
                    AND s.key = a.key
                    AND s.id != a.id
                    AND COALESCE(s.turn_number, 0) <= ?
                    AND s.id > a.id
              )
              AND a.value != ''
            """,
            (src, max_turn, max_turn),
        )
        attr_rows = cur_attrs.fetchall()
        ts_now = int(datetime.now().timestamp())
        for ar in attr_rows:
            # Insert fresh row for the branch - no superseded_by chain to carry over
            conn.execute(
                """
                INSERT INTO attributes
                    (entity_id, key, value, value_type, confidence, source,
                     session_id, turn_number, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ar["entity_id"], ar["key"], ar["value"], ar["value_type"],
                    ar["confidence"], ar["source"],
                    dst, max_turn, ts_now,
                ),
            )

        # ── 3. Active relations at the fork point ─────────────────────────────
        cur_ev = conn.execute(
            "SELECT MAX(created_at) AS ts FROM events WHERE session_id = ? AND COALESCE(turn_number, 0) <= ?",
            (src, max_turn),
        )
        rel_cutoff_row = cur_ev.fetchone()
        rel_cutoff = rel_cutoff_row["ts"] if rel_cutoff_row and rel_cutoff_row["ts"] is not None else None
        if rel_cutoff is not None:
            cur_rels = conn.execute(
                """
                SELECT subject_id, predicate, object_id, strength, valence, memo, source
                FROM relations
                WHERE session_id = ?
                  AND superseded_by IS NULL
                  AND COALESCE(created_at, 0) <= ?
                """,
                (src, rel_cutoff),
            )
        else:
            cur_rels = conn.execute(
                """
                SELECT subject_id, predicate, object_id, strength, valence, memo, source
                FROM relations
                WHERE session_id = ?
                  AND superseded_by IS NULL
                """,
                (src,),
            )
        for rr in cur_rels.fetchall():
            conn.execute(
                """
                INSERT INTO relations
                    (subject_id, predicate, object_id, strength, valence,
                     memo, source, session_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rr["subject_id"], rr["predicate"], rr["object_id"],
                    rr["strength"], rr["valence"], rr["memo"], rr["source"],
                    dst, ts_now,
                ),
            )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()



def rebind_session_memory(old_sid: str, new_sid: str):
    """
    Migrate all attributes and relations from one session ID to another.
    Useful when a temporary session becomes permanent.
    """
    ensure_schema()
    conn = _connect()
    try:
        conn.execute("UPDATE attributes SET session_id = ? WHERE session_id = ?", (new_sid, old_sid))
        conn.execute("UPDATE relations SET session_id = ? WHERE session_id = ?", (new_sid, old_sid))
        conn.commit()
    finally:
        conn.close()


def bulk_set_attributes(changes: List[Dict[str, Any]]):
    if not changes: return
    ensure_schema()
    conn = _connect()
    try:
        ts = int(datetime.now().timestamp())
        for row in changes:
            entity_id = row['entity_id']
            key = row['key']
            value = str(row['value'])
            value_type = row['value_type']
            confidence = row.get('confidence', 1.0)
            source = row.get('source', 'analyst')
            session_id = row.get('session_id')
            turn_number = row.get('turn_number')

            old_attr = _find_attribute_supersede_target(conn, entity_id, key, session_id)

            cur = conn.execute(
                "INSERT INTO attributes (entity_id, key, value, value_type, confidence, source, session_id, turn_number, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (entity_id, key, value, value_type, confidence, source, session_id, turn_number, ts)
            )
            new_id = cur.lastrowid
            
            if old_attr:
                conn.execute(
                    "UPDATE attributes SET superseded_by = ? WHERE id = ?",
                    (new_id, old_attr['id'])
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def bulk_set_relations(changes: List[Dict[str, Any]]):
    if not changes: return
    ensure_schema()
    conn = _connect()
    try:
        ts = int(datetime.now().timestamp())
        for row in changes:
            subject_id = row['subject_id']
            predicate = row['predicate']
            object_id = row['object_id']
            strength = row.get('strength', 0.5)
            valence = row.get('valence', 'neutral')
            memo = row.get('memo')
            source = row.get('source', 'analyst')
            session_id = row.get('session_id')

            old_rel = _find_relation_supersede_target(
                conn, subject_id, predicate, object_id, session_id
            )

            cur = conn.execute(
                "INSERT INTO relations (subject_id, predicate, object_id, strength, valence, memo, source, session_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (subject_id, predicate, object_id, strength, valence, memo, source, session_id, ts)
            )
            new_id = cur.lastrowid
            
            if old_rel:
                conn.execute(
                    "UPDATE relations SET superseded_by = ? WHERE id = ?",
                    (new_id, old_rel['id'])
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def get_db_connection() -> sqlite3.Connection:
    """Public alias for _connect(); used by memory_retrieval and future modules."""
    return _connect()


def get_active_attributes_bulk(entity_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    if not entity_ids: return {}
    ensure_schema()
    conn = _connect()
    try:
        placeholders = ','.join('?' for _ in entity_ids)
        cur = conn.execute(
            f"SELECT entity_id, key, value, value_type FROM attributes WHERE entity_id IN ({placeholders}) AND superseded_by IS NULL",
            entity_ids
        )
        res = {eid: {} for eid in entity_ids}
        for row in cur.fetchall():
            val = row['value']
            vt = row['value_type']
            if vt == 'int': val = int(val)
            elif vt == 'float': val = float(val)
            elif vt == 'bool': val = val.lower() == 'true'
            elif vt == 'json':
                import json
                try: val = json.loads(val)
                except: pass
            res[row['entity_id']][row['key']] = val
        return res
    finally:
        conn.close()
