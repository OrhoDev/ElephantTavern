"""SQLite connection, schema, and transactions for deterministic memory."""
from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, Optional, Tuple

from engine.paths import data_root

logger = logging.getLogger(__name__)

ROOT = data_root()
DB_PATH = ROOT / "saves" / "engine.db"
_schema_ready = False

try:
    import sqlite_vec as _sqlite_vec
    _SQLITE_VEC_AVAILABLE = True
except ImportError:
    _sqlite_vec = None
    _SQLITE_VEC_AVAILABLE = False


def _store():
    """Live barrel module so tests can monkeypatch DB_PATH / _schema_ready."""
    import engine.memory_store as store
    return store


_PATH_UNBOUND = object()
_path_local = threading.local()


def resolve_db_path():
    """Process DB path, unless this thread was bound to the path at spawn time."""
    bound = getattr(_path_local, "path", _PATH_UNBOUND)
    if bound is not _PATH_UNBOUND:
        return bound
    return _store().DB_PATH


@contextmanager
def use_db_path(path: Any) -> Iterator[None]:
    """Keep this thread on ``path`` even if the process path changes later."""
    prev = getattr(_path_local, "path", _PATH_UNBOUND)
    _path_local.path = path
    try:
        yield
    finally:
        if prev is _PATH_UNBOUND:
            if hasattr(_path_local, "path"):
                delattr(_path_local, "path")
        else:
            _path_local.path = prev


def spawn_db_thread(target: Callable[[], None], *, name: str = "db-worker") -> threading.Thread:
    """Run ``target`` on the DB path that is current on this thread right now."""
    bound = resolve_db_path()

    def _run() -> None:
        with use_db_path(bound):
            target()

    thread = threading.Thread(target=_run, name=name, daemon=True)
    thread.start()
    return thread


_kept = threading.local()


class _KeptConnection:
    """A connection that outlives ``close``, for a run of small lookups."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def __getattr__(self, name: str):
        return getattr(self._conn, name)

    def close(self) -> None:
        if self._conn.in_transaction:
            self._conn.rollback()


@contextmanager
def one_read_connection() -> Iterator[None]:
    """Lookups inside share one connection. Only for code that writes nothing.

    Opening the file costs several times more than a lookup, and a view of a long
    story does hundreds of them.
    """
    path = str(resolve_db_path())
    if getattr(_kept, "path", None) == path:
        yield
        return
    before = getattr(_kept, "path", None), getattr(_kept, "conn", None)
    conn = _open()
    _kept.path, _kept.conn = path, _KeptConnection(conn)
    try:
        yield
    finally:
        _kept.path, _kept.conn = before
        conn.close()


def _connect() -> sqlite3.Connection:
    if getattr(_kept, "path", None) == str(resolve_db_path()):
        return _kept.conn
    return _open()


def _open() -> sqlite3.Connection:
    from engine.sqlite_connect import connect_sqlite

    conn = connect_sqlite(resolve_db_path())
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


@contextmanager
def owned_write_conn(conn: Optional[sqlite3.Connection] = None) -> Iterator[sqlite3.Connection]:
    """Use ``conn`` as-is, or open/commit/close a private connection."""
    own = conn is None
    if own:
        conn = _connect()
    try:
        yield conn
        if own:
            conn.commit()
    except Exception:
        if own:
            conn.rollback()
        raise
    finally:
        if own:
            conn.close()


@contextmanager
def owned_read_conn(conn: Optional[sqlite3.Connection] = None) -> Iterator[sqlite3.Connection]:
    """Use ``conn`` as-is, or open/close a private read connection (no commit)."""
    own = conn is None
    if own:
        conn = _connect()
    try:
        yield conn
    finally:
        if own:
            conn.close()

def _entity_columns(conn: sqlite3.Connection) -> set[str]:
    return {str(row[1]) for row in conn.execute("PRAGMA table_info(entities)").fetchall()}

def _dedupe_entity_world_names(conn: sqlite3.Connection) -> None:
    """Merge duplicate (world_id, name) rows before UNIQUE index."""
    cols = _entity_columns(conn)
    if "world_id" in cols:
        rows = conn.execute("SELECT id, name, world_id FROM entities ORDER BY id").fetchall()
    else:
        rows = conn.execute("SELECT id, name FROM entities ORDER BY id").fetchall()
    seen: Dict[Tuple[str, str], int] = {}
    for row in rows:
        world_key = str(row["world_id"] if "world_id" in row.keys() else "").strip().lower()
        name_key = str(row["name"] or "").strip().lower()
        if not name_key:
            continue
        eid = int(row["id"])
        key = (world_key, name_key)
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
        conn.execute("DELETE FROM entities WHERE id = ?", (dup,))
        logger.warning("Merged duplicate entity id=%s into id=%s (name=%r)", dup, keeper, row["name"])

def _ensure_relation_visibility(conn: sqlite3.Connection) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(relations)").fetchall()}
    if "visibility" not in cols:
        conn.execute(
            "ALTER TABLE relations ADD COLUMN visibility TEXT NOT NULL DEFAULT 'public'"
        )
        conn.commit()


def _ensure_relation_source_turn(conn: sqlite3.Connection) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(relations)").fetchall()}
    if "source_turn" not in cols:
        conn.execute("ALTER TABLE relations ADD COLUMN source_turn INTEGER")
        conn.commit()


def _ensure_entities_world_scope(conn: sqlite3.Connection) -> None:
    cols = _entity_columns(conn)
    if "world_id" not in cols:
        conn.execute("ALTER TABLE entities ADD COLUMN world_id TEXT NOT NULL DEFAULT ''")
        conn.commit()
    conn.execute("DROP INDEX IF EXISTS idx_entities_name")
    conn.commit()
    try:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_entities_world_name "
            "ON entities(world_id, name COLLATE NOCASE)"
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        _dedupe_entity_world_names(conn)
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_entities_world_name "
            "ON entities(world_id, name COLLATE NOCASE)"
        )
        conn.commit()

def ensure_schema() -> None:
    store = _store()
    if store._schema_ready:
        return
    
    conn = _connect()
    try:
        conn.executescript("""
            -- Everything that exists in the world
            CREATE TABLE IF NOT EXISTS entities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                type TEXT NOT NULL, -- character | location | item | faction | concept
                world_id TEXT NOT NULL,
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
                visibility TEXT NOT NULL DEFAULT 'public', -- public | acknowledged | secret
                source_turn INTEGER, -- play turn that wrote this row; null = authored baseline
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

            -- Plain one-sentence notes about a turn, each with its own vector (turn_notes.py).
            CREATE TABLE IF NOT EXISTS event_notes (
                id          INTEGER PRIMARY KEY,
                event_id    INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
                content     TEXT NOT NULL,
                embedding   BLOB NOT NULL,
                model       TEXT NOT NULL,
                -- Who a lasting fact is about, '' for any other note, NULL until sorted (lasting_facts.py).
                about       TEXT,
                -- 1 when the player reworded or forgot it (note_fixes.py).
                edited      INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_event_notes_event_id ON event_notes(event_id);

            -- Derived mention index: known entity phrases on turn quotes.
            CREATE TABLE IF NOT EXISTS event_mentions (
                event_id INTEGER NOT NULL,
                session_id INTEGER NOT NULL,
                turn_number INTEGER NOT NULL,
                entity_key TEXT NOT NULL,
                PRIMARY KEY (event_id, entity_key)
            );
            CREATE INDEX IF NOT EXISTS idx_event_mentions_session_key
                ON event_mentions(session_id, entity_key);
        """)
        conn.commit()

        try:
            conn.execute(
                """
                DELETE FROM event_embeddings
                WHERE id NOT IN (
                    SELECT MIN(id) FROM event_embeddings GROUP BY event_id, model
                )
                """
            )
            conn.commit()
        except sqlite3.OperationalError:
            pass
        try:
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_event_embeddings_event_model "
                "ON event_embeddings(event_id, model)"
            )
            conn.commit()
        except sqlite3.OperationalError:
            pass

        conn.executescript(
            """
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
            """
        )
        conn.commit()

        # Compiled trigger vocabulary for the referee relevance gate. Additive columns so
        # existing engine.db files keep working; a NULL trigger set means "not yet
        # compiled", which the gate treats as always-relevant.
        for _col, _ddl in (
            ("trigger_terms_json", "TEXT"),
            ("compiled_at", "INTEGER"),
            ("compile_source", "TEXT"),
        ):
            try:
                conn.execute(f"ALTER TABLE rules ADD COLUMN {_col} {_ddl}")
                conn.commit()
            except sqlite3.OperationalError:
                pass

        # sqlite-vec virtual table requires the extension to be loaded.
        # A save with no index yet stays 768-wide. A later model or width
        # change replaces the table; this startup path does not.
        try:
            from engine.memory.vec_index import ensure_default_index

            ensure_default_index(conn)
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

        note_columns = {row[1] for row in conn.execute("PRAGMA table_info(event_notes)")}
        for column, kind in (("about", "TEXT"), ("edited", "INTEGER NOT NULL DEFAULT 0")):
            if column not in note_columns:
                conn.execute(f"ALTER TABLE event_notes ADD COLUMN {column} {kind}")
                conn.commit()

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

        try:
            conn.execute("ALTER TABLE agendas ADD COLUMN agenda_key TEXT")
            conn.commit()
        except sqlite3.OperationalError:
            pass

        try:
            conn.execute("ALTER TABLE agendas ADD COLUMN requires_agenda_key TEXT")
            conn.commit()
        except sqlite3.OperationalError:
            pass

        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS agenda_session_state (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                agenda_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                resolved_turn INTEGER,
                resolved_at INTEGER,
                UNIQUE(session_id, agenda_id)
            );
            CREATE INDEX IF NOT EXISTS idx_agenda_session_state_session
                ON agenda_session_state(session_id);
            """
        )
        conn.commit()

        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_events_session_turn ON events(session_id, turn_number)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_events_session_tier_turn "
            "ON events(session_id, memory_tier, turn_number)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_events_session_type_turn "
            "ON events(session_id, type, turn_number)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_relations_current_session "
            "ON relations(session_id, subject_id) WHERE superseded_by IS NULL"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_attributes_session "
            "ON attributes(session_id, key) WHERE superseded_by IS NULL"
        )
        # Removing a fact makes SQLite look for facts that point to it.
        for table, column in (("attributes", "superseded_by"), ("relations", "superseded_by")):
            conn.execute(
                f"CREATE INDEX IF NOT EXISTS idx_{table}_{column} "
                f"ON {table}({column}) WHERE {column} IS NOT NULL"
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

            CREATE TABLE IF NOT EXISTS analyst_archive_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                source_turn INTEGER NOT NULL,
                ordinal INTEGER NOT NULL,
                payload_json TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                UNIQUE(session_id, source_turn, ordinal)
            );
            CREATE INDEX IF NOT EXISTS idx_analyst_archive_items_session_turn
                ON analyst_archive_items(session_id, source_turn);

            CREATE TABLE IF NOT EXISTS analyst_archive_decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                decided_on_session INTEGER NOT NULL,
                source_session_id INTEGER NOT NULL,
                source_turn INTEGER NOT NULL,
                ordinal INTEGER NOT NULL,
                status TEXT NOT NULL,
                decided_turn INTEGER NOT NULL,
                UNIQUE(decided_on_session, source_session_id, source_turn, ordinal)
            );
            CREATE INDEX IF NOT EXISTS idx_analyst_archive_decisions_source
                ON analyst_archive_decisions(source_session_id, source_turn);

            CREATE TABLE IF NOT EXISTS session_memory_stats (
                session_id INTEGER PRIMARY KEY,
                load_count INTEGER DEFAULT 0,
                checkpoint_interval INTEGER DEFAULT 1,
                last_load_at INTEGER
            );

            -- Unused. Older builds wrote cross-save play facts here. Play does not read or write it.
            CREATE TABLE IF NOT EXISTS world_play_state (
                world TEXT PRIMARY KEY,
                state_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.commit()

        try:
            conn.execute("DROP TABLE IF EXISTS snapshots")
            conn.commit()
        except sqlite3.OperationalError:
            pass

        try:
            conn.execute("DROP TABLE IF EXISTS relationship_memos")
            conn.commit()
        except sqlite3.OperationalError:
            pass

        try:
            conn.execute("DROP TABLE IF EXISTS scene_summaries")
            conn.commit()
        except sqlite3.OperationalError:
            pass

        _ensure_entities_world_scope(conn)
        _ensure_relation_visibility(conn)
        _ensure_relation_source_turn(conn)

        store._schema_ready = True
    finally:
        conn.close()

def get_world_time(conn: Optional[sqlite3.Connection] = None) -> Tuple[int, str]:
    ensure_schema()
    with owned_read_conn(conn) as db:
        row = db.execute("SELECT ticks, display FROM world_clock WHERE id = 1").fetchone()
        return (row['ticks'], row['display']) if row else (0, "Unknown")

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

def get_db_connection() -> sqlite3.Connection:
    """Public alias for _connect(); used by memory_retrieval and future modules."""
    return _connect()

