"""
SQLite persistence for sessions and searchable turn text (WAL mode).

Replaces fragile whole-file JSON rewrite on every turn with a single DB transaction.
FTS5 indexes user_input + narration for fast history search (not full-text scan of JSON).
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

from engine.memory.retrieval_unspaced import is_unspaced
from engine.paths import data_root

logger = logging.getLogger(__name__)

ROOT = data_root()
DB_PATH = ROOT / "saves" / "engine.db"
LEGACY_JSON_DIR = ROOT / "saves"

_schema_ready = False


def world_slug_looks_corrupt(s: Any) -> bool:
    """True if `world` metadata was accidentally stringified (e.g. StateManager repr)."""
    t = str(s or "").strip()
    if not t:
        return True
    if t.lower() in {"unknown", "none", "null"}:
        return True
    # Python reprs and other bracket junk are never valid world slugs on disk
    if len(t) > 2 and t[0] == "<" and t.endswith(">"):
        return True
    if t.startswith("<") and " object at 0x" in t:
        return True
    if "StateManager" in t and "object at 0x" in t:
        return True
    return False


def _infer_world_from_session_id(session_id: str) -> str:
    """Best-effort: ids are often `{world_slug}_{sceneOrLabel}_{timestamp}` or `dm_<hex>_...`."""
    sid = str(session_id or "").strip()
    if not sid:
        return ""
    if sid.lower().startswith("dm_"):
        parts = sid.split("_")
        if len(parts) >= 2 and parts[1].strip():
            candidate = f"dm_{parts[1].strip()}"
            if not world_slug_looks_corrupt(candidate):
                return candidate[:160]
        return ""
    if "_" not in sid:
        return ""
    first = sid.split("_", 1)[0].strip()
    if first and not world_slug_looks_corrupt(first):
        return first[:160]
    return ""


def coerce_session_world_slug(
    raw_world: Any,
    *,
    context: Optional[Dict[str, Any]] = None,
    sql_world: Optional[str] = None,
    session_id: Optional[str] = None,
) -> str:
    """
    Return a JSON-safe world id string. Prefer sandbox id, then raw/sql world,
    then common context keys, then a ``dm_*`` prefix inferred from session_id.
    ``unknown`` is treated as empty, not a valid slug.
    """
    ctx = context if isinstance(context, dict) else {}
    candidates: List[Any] = []
    sandbox = ctx.get("sandbox_world_id")
    if sandbox:
        candidates.append(sandbox)
    candidates.extend([raw_world, sql_world])
    for k in ("world", "standalone_world", "world_id"):
        if k in ctx:
            candidates.append(ctx.get(k))
    candidates.append(_infer_world_from_session_id(session_id or ""))
    for k in ("source_world_id", "target_world_id"):
        val = ctx.get(k)
        if str(val or "").strip().lower().startswith("dm_"):
            candidates.append(val)

    for c in candidates:
        s = str(c or "").strip()
        if s and not world_slug_looks_corrupt(s):
            return s[:160]
    return "unknown"


def _connect() -> sqlite3.Connection:
    from engine.sqlite_connect import connect_sqlite

    return connect_sqlite(DB_PATH)


def _ensure_schema(conn: sqlite3.Connection) -> None:
    global _schema_ready
    if _schema_ready:
        return
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS save_sessions (
            session_id TEXT PRIMARY KEY,
            world TEXT NOT NULL DEFAULT '',
            context_json TEXT NOT NULL,
            turn_log_json TEXT NOT NULL,
            metadata_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        -- Legacy compatibility table. Older local DBs can still have
        -- session_turns FK(session_id) -> sessions(session_id).
        -- Keep a stub parent row so those FKs resolve. Canonical session
        -- documents live only in save_sessions.
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            world TEXT NOT NULL DEFAULT '',
            context_json TEXT NOT NULL,
            turn_log_json TEXT NOT NULL,
            metadata_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS session_turns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            turn_no INTEGER NOT NULL,
            user_input TEXT,
            narration_text TEXT,
            created_at TEXT,
            UNIQUE(session_id, turn_no),
            FOREIGN KEY(session_id) REFERENCES save_sessions(session_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_session_turns_session ON session_turns(session_id);

        CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(
            session_id UNINDEXED,
            turn_no UNINDEXED,
            body,
            tokenize = 'unicode61 remove_diacritics 1'
        );

        CREATE TABLE IF NOT EXISTS narration_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            world TEXT NOT NULL,
            sentiment TEXT NOT NULL,
            user_input TEXT,
            narration_excerpt TEXT,
            note TEXT,
            created_at TEXT NOT NULL,
            session_id TEXT,
            turn_no INTEGER
        );

        CREATE INDEX IF NOT EXISTS idx_nfb_world_sent ON narration_feedback(world, sentiment);
        """
    )
    # Repair mixed-schema history:
    # - legacy runs wrote parent rows only to save_sessions while session_turns FK points to sessions
    # - ensure every save_sessions row exists in sessions so FK commits stop failing
    conn.execute(
        """
        INSERT INTO sessions (session_id, world, context_json, turn_log_json, metadata_json, updated_at, created_at)
        SELECT s.session_id, s.world, '{}', '[]', '{}', s.updated_at, s.created_at
        FROM save_sessions s
        WHERE NOT EXISTS (
            SELECT 1 FROM sessions p WHERE p.session_id = s.session_id
        )
        """
    )
    # Remove truly orphaned turn rows that reference no known parent session.
    conn.execute(
        """
        DELETE FROM session_turns
        WHERE session_id NOT IN (SELECT session_id FROM sessions)
        """
    )
    # Heal corrupted FTS index from older runs/migrations.
    try:
        conn.execute("INSERT INTO turns_fts(turns_fts) VALUES ('integrity-check')")
    except sqlite3.DatabaseError:
        conn.execute("DROP TABLE IF EXISTS turns_fts")
        conn.execute(
            """
            CREATE VIRTUAL TABLE turns_fts USING fts5(
                session_id UNINDEXED,
                turn_no UNINDEXED,
                body,
                tokenize = 'unicode61 remove_diacritics 1'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO turns_fts (session_id, turn_no, body)
            SELECT session_id, turn_no, TRIM(COALESCE(user_input, '') || CHAR(10) || COALESCE(narration_text, ''))
            FROM session_turns
            WHERE TRIM(COALESCE(user_input, '') || COALESCE(narration_text, '')) <> ''
            """
        )
    conn.commit()
    _ensure_lineage_columns(conn)
    _ensure_feedback_session_column(conn)
    _ensure_feedback_turn_column(conn)
    _schema_ready = True


def _ensure_feedback_session_column(conn: sqlite3.Connection) -> None:
    """Older DBs created narration_feedback without session scope."""
    try:
        conn.execute("ALTER TABLE narration_feedback ADD COLUMN session_id TEXT")
    except sqlite3.OperationalError:
        pass
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_nfb_world_session ON narration_feedback(world, session_id, sentiment, id)"
    )
    conn.commit()


def _ensure_feedback_turn_column(conn: sqlite3.Connection) -> None:
    """Older DBs created narration_feedback without turn_no."""
    try:
        conn.execute("ALTER TABLE narration_feedback ADD COLUMN turn_no INTEGER")
    except sqlite3.OperationalError:
        pass
    conn.commit()


def _ensure_lineage_columns(conn: sqlite3.Connection) -> None:
    for col, ddl in (
        ("parent_session_id", "TEXT"),
        ("fork_turn_number", "INTEGER"),
    ):
        try:
            conn.execute(f"ALTER TABLE save_sessions ADD COLUMN {col} {ddl}")
        except sqlite3.OperationalError:
            pass
        try:
            conn.execute(f"ALTER TABLE sessions ADD COLUMN {col} {ddl}")
        except sqlite3.OperationalError:
            pass
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_save_sessions_parent ON save_sessions(parent_session_id)"
    )
    conn.commit()


def resolve_session_lineage(session_id: str) -> List[Dict[str, Any]]:
    """Walk ancestor chain for copy-on-write event reads (root → leaf order via depth DESC)."""
    sid = str(session_id or "").strip()
    if not sid:
        return []
    conn = _connect()
    try:
        _ensure_schema(conn)
        _ensure_lineage_columns(conn)
        rows = conn.execute(
            """
            WITH RECURSIVE lineage(session_id, parent_session_id, fork_turn_number, depth) AS (
                SELECT session_id, parent_session_id, fork_turn_number, 0
                FROM save_sessions WHERE session_id = ?
                UNION ALL
                SELECT s.session_id, s.parent_session_id, s.fork_turn_number, l.depth + 1
                FROM save_sessions s
                JOIN lineage l ON s.session_id = l.parent_session_id
            )
            SELECT session_id, parent_session_id, fork_turn_number, depth
            FROM lineage
            ORDER BY depth DESC
            """,
            (sid,),
        ).fetchall()
        if rows:
            return [dict(r) for r in rows]
    except sqlite3.OperationalError:
        pass
    finally:
        conn.close()
    data = load_session(sid)
    if not data:
        return [{"session_id": sid, "parent_session_id": None, "fork_turn_number": 0, "depth": 0}]
    meta = data.get("metadata") or {}
    out = [{"session_id": sid, "parent_session_id": meta.get("parent_session_id"), "fork_turn_number": int(meta.get("branch_point_turn") or meta.get("fork_turn_number") or 0), "depth": 0}]
    parent = str(meta.get("parent_session_id") or "").strip()
    depth = 1
    while parent:
        pdata = load_session(parent)
        if not pdata:
            break
        pmeta = pdata.get("metadata") or {}
        out.append(
            {
                "session_id": parent,
                "parent_session_id": pmeta.get("parent_session_id"),
                "fork_turn_number": int(pmeta.get("branch_point_turn") or pmeta.get("fork_turn_number") or 0),
                "depth": depth,
            }
        )
        parent = str(pmeta.get("parent_session_id") or "").strip()
        depth += 1
    out.sort(key=lambda r: int(r.get("depth") or 0), reverse=True)
    return out


def _extract_narration_from_turn_entry(entry: Dict[str, Any]) -> str:
    """Best-effort narration text from persisted turn_log panel structure."""
    parts = []
    for p in entry.get("panels") or []:
        t = p.get("type")
        if t == "narration":
            parts.append(p.get("text") or "")
        elif t == "dialogue":
            sp = p.get("speaker") or ""
            tx = p.get("text") or ""
            parts.append(f'{sp}: "{tx}"')
    # Text the player typed over a turn has no panels.
    return "\n".join(x for x in parts if x).strip() or str(entry.get("narration_text") or "").strip()


def persist_session(session_pkg: Dict[str, Any], *, bump_updated_at: bool = True) -> str:
    """
    Upsert full session document (same shape as legacy JSON root).
    Returns session_id.

    bump_updated_at: When False, keep the existing SQL ``sessions.updated_at`` if the row
    already exists and no new turn rows are written. Use for metadata-only edits (e.g. rename)
    so home "Latest chat" ordering (by updated_at) is unchanged.
    """
    meta = dict(session_pkg.get("metadata") or {})
    session_id = meta.get("session_id")
    if not session_id:
        raise ValueError("metadata.session_id required")

    ctx = session_pkg.get("context") or {}
    turn_log = session_pkg.get("turn_log") or []

    now = datetime.now().isoformat()
    created_at = meta.get("created_at") or now

    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            "SELECT created_at, world, updated_at FROM save_sessions WHERE session_id = ?",
            (session_id,),
        )
        row = cur.fetchone()
        sql_world = str(row["world"] or "").strip() if row else ""
        prev_sql_updated_at = str(row["updated_at"] or "").strip() if row else ""
        if row:
            created_at = row["created_at"]

        world = coerce_session_world_slug(
            meta.get("world"),
            context=ctx,
            sql_world=sql_world or None,
            session_id=str(session_id),
        )
        meta["world"] = world

        parent_session_id = meta.get("parent_session_id")
        fork_turn_number = meta.get("branch_point_turn")
        if fork_turn_number is None:
            fork_turn_number = meta.get("fork_turn_number")

        cur = conn.execute(
            "SELECT COALESCE(MAX(turn_no), 0) FROM session_turns WHERE session_id = ?",
            (session_id,),
        )
        max_no = int(cur.fetchone()[0])
        pending_turns = []
        for entry in turn_log:
            if not isinstance(entry, dict):
                continue
            tno = int(entry.get("turn") or 0)
            if tno > max_no:
                pending_turns.append(entry)
        inserted_turns = len(pending_turns)

        if inserted_turns > 0 or not row:
            row_updated_at = now
        elif not bump_updated_at and prev_sql_updated_at:
            row_updated_at = prev_sql_updated_at
        else:
            row_updated_at = now

        conn.execute(
            """
            INSERT INTO save_sessions (
                session_id, world, context_json, turn_log_json, metadata_json,
                updated_at, created_at, parent_session_id, fork_turn_number
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                world = excluded.world,
                context_json = excluded.context_json,
                turn_log_json = excluded.turn_log_json,
                metadata_json = excluded.metadata_json,
                updated_at = excluded.updated_at,
                parent_session_id = excluded.parent_session_id,
                fork_turn_number = excluded.fork_turn_number
            """,
            (
                session_id,
                world,
                json.dumps(ctx, default=str),
                json.dumps(turn_log, default=str),
                json.dumps(meta, default=str),
                row_updated_at,
                created_at,
                parent_session_id,
                fork_turn_number,
            ),
        )
        conn.execute(
            """
            INSERT INTO sessions (
                session_id, world, context_json, turn_log_json, metadata_json,
                updated_at, created_at, parent_session_id, fork_turn_number
            )
            VALUES (?, ?, '{}', '[]', '{}', ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                world = excluded.world,
                context_json = '{}',
                turn_log_json = '[]',
                metadata_json = '{}',
                updated_at = excluded.updated_at,
                parent_session_id = excluded.parent_session_id,
                fork_turn_number = excluded.fork_turn_number
            """,
            (
                session_id,
                world,
                row_updated_at,
                created_at,
                parent_session_id,
                fork_turn_number,
            ),
        )

        for entry in pending_turns:
            tno = int(entry.get("turn") or 0)
            ui = (entry.get("user_input") or "").strip()
            nar = _extract_narration_from_turn_entry(entry)
            ts = entry.get("timestamp") or now
            conn.execute(
                """
                INSERT OR IGNORE INTO session_turns (session_id, turn_no, user_input, narration_text, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (session_id, tno, ui, nar, ts),
            )
            body = f"{ui}\n{nar}".strip()
            if body:
                conn.execute(
                    "INSERT INTO turns_fts (session_id, turn_no, body) VALUES (?, ?, ?)",
                    (session_id, tno, body),
                )

        conn.commit()
    finally:
        conn.close()

    return session_id


def load_session_metadata(session_id: str) -> Optional[Dict[str, Any]]:
    """The save's metadata alone. A long story takes a second to read whole."""
    conn = _connect()
    try:
        _ensure_schema(conn)
        row = conn.execute("SELECT metadata_json FROM save_sessions WHERE session_id = ?", (session_id,)).fetchone()
        return dict(json.loads(row["metadata_json"] or "{}")) if row else None
    except json.JSONDecodeError:
        return {}
    finally:
        conn.close()


def load_session(session_id: str) -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            "SELECT context_json, turn_log_json, metadata_json FROM save_sessions WHERE session_id = ?",
            (session_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        meta = json.loads(row["metadata_json"])
        ctx = json.loads(row["context_json"])
        tl = json.loads(row["turn_log_json"])
        if isinstance(meta, dict) and isinstance(ctx, dict):
            meta["world"] = coerce_session_world_slug(
                meta.get("world"),
                context=ctx,
                session_id=str(session_id),
            )
        return {"metadata": meta, "context": ctx, "turn_log": tl}
    finally:
        conn.close()


def _like_contains(text: str) -> str:
    """Pattern for ``LIKE ? ESCAPE '\\'`` that matches ``text`` literally anywhere."""
    escaped = str(text).replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _clip_preview(text: Any, limit: int = 80) -> str:
    raw = str(text or "").replace("\r\n", "\n").strip()
    raw = re.sub(r"[ \t]+", " ", raw)
    raw = re.sub(r"\n{3,}", "\n\n", raw)
    if len(raw) <= limit:
        return raw
    return raw[: max(0, limit - 1)].rstrip() + "…"


def session_turn_previews(
    session_ids: List[str],
    *,
    per_session: int = 24,
    clip: int = 80,
) -> Dict[str, List[Dict[str, Any]]]:
    """User/narration previews from session_turns (not the events table)."""
    ids = [str(s or "").strip() for s in session_ids if str(s or "").strip()]
    out: Dict[str, List[Dict[str, Any]]] = {sid: [] for sid in ids}
    if not ids:
        return out
    conn = _connect()
    try:
        _ensure_schema(conn)
        placeholders = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"""
            SELECT session_id, turn_no, user_input, narration_text
            FROM session_turns
            WHERE session_id IN ({placeholders})
            ORDER BY session_id, turn_no
            """,
            tuple(ids),
        ).fetchall()
    except sqlite3.OperationalError:
        return out
    finally:
        conn.close()
    for row in rows:
        sid = str(row["session_id"] or "")
        bucket = out.setdefault(sid, [])
        if len(bucket) >= max(1, int(per_session)):
            continue
        bucket.append({
            "turn": int(row["turn_no"] or 0),
            "user": _clip_preview(row["user_input"], clip),
            "narration": _clip_preview(row["narration_text"], clip),
        })
    return out


def session_turn_index(session_id: str) -> List[Dict[str, Any]]:
    """Full turn preview index for one session (History / client turn_log)."""
    sid = str(session_id or "").strip()
    if not sid:
        return []
    conn = _connect()
    try:
        _ensure_schema(conn)
        rows = conn.execute(
            """
            SELECT turn_no, user_input, narration_text
            FROM session_turns
            WHERE session_id = ?
            ORDER BY turn_no
            """,
            (sid,),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    out: List[Dict[str, Any]] = []
    for row in rows:
        turn_no = int(row["turn_no"] or 0)
        out.append(
            {
                "turn": turn_no,
                "turn_count": turn_no,
                "user_input": str(row["user_input"] or ""),
                "narration_text": str(row["narration_text"] or ""),
            }
        )
    return out


def lineage_root_id(session_id: str) -> str:
    chain = resolve_session_lineage(session_id)
    if not chain:
        return str(session_id or "").strip()
    return str(chain[0].get("session_id") or session_id).strip()


def build_session_forest(session_id: str, *, active_id: str = "") -> Dict[str, Any]:
    """Descendant forest of the playthrough root. Fork topology, not events rows."""
    sid = str(session_id or "").strip()
    active = str(active_id or sid).strip()
    if not sid:
        return {"root": "", "nodes": [], "edges": []}
    root = lineage_root_id(sid)
    meta_rows = list_sessions_meta()
    by_id = {
        str(m.get("session_id") or "").strip(): m
        for m in meta_rows
        if str(m.get("session_id") or "").strip()
    }
    root_world = coerce_session_world_slug(
        (by_id.get(root) or {}).get("world"),
        session_id=root,
    )
    children: Dict[str, List[str]] = {}
    for mid, meta in by_id.items():
        parent = str(meta.get("parent_session_id") or "").strip()
        if not parent:
            continue
        world = coerce_session_world_slug(meta.get("world"), session_id=mid)
        if root_world and world and world != root_world:
            continue
        children.setdefault(parent, []).append(mid)

    seen: set[str] = set()
    order: List[str] = []

    def walk(cur: str) -> None:
        if not cur or cur in seen:
            return
        seen.add(cur)
        order.append(cur)
        for child in sorted(children.get(cur) or []):
            walk(child)

    walk(root)
    previews = session_turn_previews(order, per_session=500, clip=1600)
    nodes = []
    edges = []
    for nid in order:
        meta = by_id.get(nid) or {}
        fork = meta.get("branch_point_turn")
        if fork is None:
            fork = meta.get("fork_turn_number")
        try:
            fork_n = int(fork or 0)
        except (TypeError, ValueError):
            fork_n = 0
        try:
            turns = int(meta.get("turn_log_count") or meta.get("turn_count") or 0)
        except (TypeError, ValueError):
            turns = 0
        nodes.append({
            "session_id": nid,
            "label": str(meta.get("label") or meta.get("scene") or nid),
            "turn_count": turns,
            "is_active": nid == active,
            "is_branch": bool(meta.get("is_branch") or meta.get("parent_session_id")),
            "fork_turn": fork_n,
            "parent_session_id": str(meta.get("parent_session_id") or "") or None,
            "world": coerce_session_world_slug(meta.get("world"), session_id=nid),
            "updated_at": meta.get("updated_at"),
            "turns": previews.get(nid) or [],
        })
        parent = str(meta.get("parent_session_id") or "").strip()
        if parent and parent in seen:
            edges.append({
                "parent": parent,
                "child": nid,
                "fork_turn": fork_n,
            })
    return {"root": root, "nodes": nodes, "edges": edges}


def list_sessions_meta() -> List[Dict[str, Any]]:
    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            """
            SELECT s.session_id, s.world AS session_world, s.metadata_json, s.updated_at,
                   (SELECT COUNT(*) FROM session_turns t WHERE t.session_id = s.session_id) AS turn_rows
            FROM save_sessions s
            ORDER BY s.updated_at DESC
            """
        )
        out = []
        for r in cur.fetchall():
            try:
                meta = json.loads(r["metadata_json"])
            except Exception:
                meta = {}
            meta["turn_log_count"] = int(r["turn_rows"] or 0)
            meta.setdefault("session_id", r["session_id"])
            meta["updated_at"] = r["updated_at"]
            meta.setdefault("created_at", meta.get("created_at") or r["updated_at"])
            sw = str(r["session_world"] or "").strip()
            sid = str(r["session_id"] or "").strip()
            meta["world"] = coerce_session_world_slug(
                meta.get("world"),
                sql_world=sw or None,
                session_id=sid,
            )
            out.append(meta)
        return out
    finally:
        conn.close()


def replace_session_turn_index(session_id: str, turn_log: List[Dict[str, Any]]) -> None:
    """
    Rebuild session_turns + turns_fts from a truncated turn_log after rewind.
    Safer than leaving orphan FTS rows when turns were deleted in JSON only.
    """
    sid = str(session_id or "").strip()
    if not sid:
        return
    conn = _connect()
    try:
        _ensure_schema(conn)
        conn.execute("DELETE FROM session_turns WHERE session_id = ?", (sid,))
        conn.execute("DELETE FROM turns_fts WHERE session_id = ?", (sid,))
        now = datetime.now().isoformat()
        for entry in turn_log or []:
            if not isinstance(entry, dict):
                continue
            tno = int(entry.get("turn") or 0)
            if tno < 1:
                continue
            ui = (entry.get("user_input") or "").strip()
            nar = _extract_narration_from_turn_entry(entry)
            ts = entry.get("timestamp") or now
            conn.execute(
                """
                INSERT INTO session_turns (session_id, turn_no, user_input, narration_text, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (sid, tno, ui, nar, ts),
            )
            body = f"{ui}\n{nar}".strip()
            if body:
                conn.execute(
                    "INSERT INTO turns_fts (session_id, turn_no, body) VALUES (?, ?, ?)",
                    (sid, tno, body),
                )
        conn.commit()
    finally:
        conn.close()


def _save_memory_identity(conn: sqlite3.Connection, sid: str) -> Dict[str, Any]:
    """Memory identity fields of one save; the save id when the context has none."""
    row = conn.execute(
        """
        SELECT json_extract(context_json, '$.memory_event_id') AS mei,
               json_extract(context_json, '$.memory_session_id') AS msi
        FROM save_sessions WHERE session_id = ?
        """,
        (sid,),
    ).fetchone()
    if row is not None:
        mei, msi = row["mei"], row["msi"]
    else:
        legacy = load_legacy_json_file(sid) or {}
        ctx = legacy.get("context") if isinstance(legacy.get("context"), dict) else {}
        mei, msi = ctx.get("memory_event_id"), ctx.get("memory_session_id")
    return {"memory_event_id": mei, "memory_session_id": str(msi or "").strip() or sid}


def _memory_event_id_of(ident: Dict[str, Any]) -> int:
    from engine.memory.identity import ensure_memory_event_id

    return ensure_memory_event_id(dict(ident))


def _other_saves_memory_event_ids(conn: sqlite3.Connection, sid: str) -> set:
    rows = conn.execute(
        """
        SELECT json_extract(context_json, '$.memory_event_id') AS mei,
               json_extract(context_json, '$.memory_session_id') AS msi,
               session_id
        FROM save_sessions WHERE session_id != ?
        """,
        (sid,),
    ).fetchall()
    return {
        _memory_event_id_of(
            {
                "memory_event_id": r["mei"],
                "memory_session_id": str(r["msi"] or "").strip() or str(r["session_id"]),
            }
        )
        for r in rows
    }


def _other_saves_reference_sandbox(conn: sqlite3.Connection, sid: str, sandbox_world_id: str) -> bool:
    """True when another save still points at this DM sandbox directory."""
    want = str(sandbox_world_id or "").strip().lower()
    if not want:
        return False
    rows = conn.execute(
        """
        SELECT world,
               json_extract(metadata_json, '$.sandbox_world_id') AS meta_sandbox,
               json_extract(metadata_json, '$.world') AS meta_world,
               json_extract(context_json, '$.sandbox_world_id') AS ctx_sandbox
        FROM save_sessions WHERE session_id != ?
        """,
        (sid,),
    ).fetchall()
    for row in rows:
        for raw in (row["world"], row["meta_sandbox"], row["meta_world"], row["ctx_sandbox"]):
            if str(raw or "").strip().lower() == want:
                return True
    return False


def delete_session(session_id: str) -> bool:
    sid = str(session_id or "").strip()
    if not sid:
        return False
    legacy_path = LEGACY_JSON_DIR / f"{sid}.json"
    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            """
            SELECT 1 FROM save_sessions WHERE session_id = ?
            UNION ALL
            SELECT 1 FROM sessions WHERE session_id = ?
            LIMIT 1
            """,
            (sid, sid),
        )
        in_db = cur.fetchone() is not None
        if not in_db and not legacy_path.is_file():
            return False

        # Resolve any DM sandbox tied to this save before we drop its metadata,
        # so we can rmtree the worlds/dm_<id>/ folder on the way out.
        sandbox_world_id = ""
        try:
            cur = conn.execute(
                "SELECT metadata_json FROM save_sessions WHERE session_id = ?",
                (sid,),
            )
            row = cur.fetchone()
            if row and row["metadata_json"]:
                meta = json.loads(row["metadata_json"])
                sandbox_world_id = str(meta.get("sandbox_world_id") or "").strip().lower()
                if not sandbox_world_id:
                    w = str(meta.get("world") or "").strip().lower()
                    if w.startswith("dm_"):
                        sandbox_world_id = w
        except Exception as ex:
            # A failure here orphans the dm_* world directory on disk, so it must
            # stay visible rather than silently degrading to "no sandbox".
            logger.warning("delete_session: could not resolve sandbox world for %r: %s", sid, ex)
            sandbox_world_id = ""

        from engine.memory_store import delete_session_memory

        mem_ctx = _save_memory_identity(conn, sid)
        mem_event_id = _memory_event_id_of(mem_ctx)
        if mem_event_id in _other_saves_memory_event_ids(conn, sid):
            logger.warning(
                "delete_session: memory session %s of %r is shared with another save; keeping it",
                mem_event_id,
                sid,
            )
        else:
            try:
                delete_session_memory(sid, context=mem_ctx)
            except Exception:
                logger.exception("delete_session: memory delete failed for %r; save kept", sid)
                raise
        shared_sandbox = bool(
            sandbox_world_id and _other_saves_reference_sandbox(conn, sid, sandbox_world_id)
        )
        conn.execute("DELETE FROM turns_fts WHERE session_id = ?", (sid,))
        conn.execute("DELETE FROM session_turns WHERE session_id = ?", (sid,))
        conn.execute("DELETE FROM sessions WHERE session_id = ?", (sid,))
        conn.execute("DELETE FROM save_sessions WHERE session_id = ?", (sid,))
        conn.commit()
        if legacy_path.is_file():
            try:
                legacy_path.unlink()
            except OSError:
                pass
        try:
            from engine.demo_session import note_demo_deleted

            note_demo_deleted(sid)
        except Exception:
            pass
        if shared_sandbox:
            logger.warning(
                "delete_session: sandbox %s of %r is shared with another save; keeping it",
                sandbox_world_id,
                sid,
            )
        elif sandbox_world_id:
            try:
                from engine.dm_sandbox import delete_dm_sandbox

                delete_dm_sandbox(sandbox_world_id)
            except Exception:
                pass
        return True
    finally:
        conn.close()


def _search_unspaced_turns(query: str, limit: int, session_id: str = "") -> List[Dict[str, Any]]:
    """The full-text index holds a whole Japanese sentence as one word, so read the turns."""
    from engine.memory.retrieval_unspaced import rank_unspaced, search_terms

    conn = _connect()
    try:
        _ensure_schema(conn)
        rows = conn.execute(
            """
            SELECT session_id, turn_no, trim(coalesce(user_input, '') || char(10) || coalesce(narration_text, '')) AS content
            FROM session_turns WHERE ? = '' OR session_id = ? ORDER BY id DESC
            """,
            (session_id, session_id),
        )
        words = [w.lower() for w in re.findall(r"\w+", query) if len(w) > 2]
        best = rank_unspaced(
            (dict(r) for r in rows), search_terms(query, words), limit=limit, current_turn=None, decay_rate=0.0
        )
    finally:
        conn.close()
    return [{**{k: r[k] for k in ("session_id", "turn_no", "rank")}, "snippet": r["content"][:240]} for r in best]


def search_turns(query: str, limit: int = 25) -> List[Dict[str, Any]]:
    """FTS5 search across stored turn bodies; returns session_id, turn_no, snippet."""
    q = (query or "").strip()
    if not q:
        return []
    if is_unspaced(q):
        return _search_unspaced_turns(q, limit)
    # Token OR query; escape double-quotes in tokens
    tokens = [t for t in re.split(r"\s+", q) if len(t) > 0]
    if not tokens:
        return []
    fts_parts = []
    for t in tokens:
        safe = t.replace('"', '""')
        if len(safe) > 60:
            safe = safe[:60]
        fts_parts.append(f'"{safe}"')
    fts_q = " OR ".join(fts_parts)

    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            """
            SELECT session_id, turn_no,
                   snippet(turns_fts, 2, '[', ']', '…', 24) AS snippet,
                   rank
            FROM turns_fts
            WHERE turns_fts MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (fts_q, limit),
        )
        return [dict(r) for r in cur.fetchall()]
    except sqlite3.OperationalError:
        # Fallback: substring search (no FTS syntax issues)
        like = _like_contains(tokens[0])
        cur = conn.execute(
            """
            SELECT session_id, turn_no,
                   substr(user_input || ' ' || narration_text, 1, 200) AS snippet,
                   0 AS rank
            FROM session_turns
            WHERE user_input LIKE ? ESCAPE '\\' OR narration_text LIKE ? ESCAPE '\\'
            ORDER BY id DESC
            LIMIT ?
            """,
            (like, like, limit),
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def search_session_turns(
    session_id: str,
    query: str,
    limit: int = 5,
    *,
    exclude_turn_nos: Optional[List[int]] = None,
) -> List[Dict[str, Any]]:
    """FTS5 search within a specific session's turns.

    Returns list of {turn_no, snippet} dicts ordered by relevance.
    Used for on-demand historical recall injection into prompts.
    """
    q = (query or "").strip()
    session_id = (session_id or "").strip()
    if not q or not session_id:
        return []
    words = re.split(r"\s+", q)
    # Skip very short words, unless a name such as "Bo" is all there is.
    tokens = [t for t in words if len(t) > 2] or [t for t in words if len(t) > 1]
    if not tokens:
        return []
    skip: set[int] = set()
    for raw in exclude_turn_nos or []:
        try:
            turn_no = int(raw)
        except (TypeError, ValueError):
            continue
        if turn_no > 0:
            skip.add(turn_no)
    fetch_limit = max(int(limit or 0), 0) + len(skip)
    if fetch_limit <= 0:
        return []

    def _finish(raw_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        rows = list(raw_rows or [])
        if skip:
            rows = [r for r in rows if int(r.get("turn_no") or 0) not in skip]
        from engine.memory.retrieval import enrich_session_recall_hits

        return enrich_session_recall_hits(session_id, rows)[: max(int(limit or 0), 0)]

    if is_unspaced(q):
        return _finish(_search_unspaced_turns(q, fetch_limit, session_id))

    fts_parts = []
    for t in tokens[:10]:  # cap token count to avoid overly complex FTS queries
        safe = t.replace('"', '""')[:60]
        fts_parts.append(f'"{safe}"')
    fts_q = " OR ".join(fts_parts)

    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            """
            SELECT turn_no,
                   snippet(turns_fts, 2, '[', ']', '…', 20) AS snippet,
                   rank
            FROM turns_fts
            WHERE turns_fts MATCH ?
              AND session_id = ?
            ORDER BY rank
            LIMIT ?
            """,
            (fts_q, session_id, fetch_limit),
        )
        rows = [dict(r) for r in cur.fetchall()]
        if rows:
            return _finish(rows)
        # LIKE only on a distinctive token. First-token fallback on "You" / "The"
        # matches almost every turn and bloated Recalled with already-on-screen text.
        distinctive = ""
        for t in tokens:
            stem = re.sub(r"[\W_]+", "", t)
            if len(stem) > len(distinctive):
                distinctive = stem
        if len(distinctive) < 5:
            return []
        like = _like_contains(distinctive)
        cur = conn.execute(
            """
            SELECT turn_no,
                   substr(user_input || ' ' || narration_text, 1, 180) AS snippet,
                   0 AS rank
            FROM session_turns
            WHERE session_id = ?
              AND (user_input LIKE ? ESCAPE '\\' OR narration_text LIKE ? ESCAPE '\\')
            ORDER BY id DESC
            LIMIT ?
            """,
            (session_id, like, like, fetch_limit),
        )
        return _finish([dict(r) for r in cur.fetchall()])
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def get_session_turn(session_id: str, turn_no: int) -> Optional[Dict[str, Any]]:
    """Return one session_turns row or None."""
    sid = str(session_id or "").strip()
    try:
        tno = int(turn_no)
    except (TypeError, ValueError):
        return None
    if not sid:
        return None
    conn = _connect()
    try:
        _ensure_schema(conn)
        row = conn.execute(
            """
            SELECT turn_no, user_input, narration_text
            FROM session_turns
            WHERE session_id = ? AND turn_no = ?
            """,
            (sid, tno),
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    finally:
        conn.close()
    if not row:
        return None
    return {
        "turn_no": int(row["turn_no"] or 0),
        "user_input": str(row["user_input"] or ""),
        "narration_text": str(row["narration_text"] or ""),
    }


def latest_narrated_session_turn(session_id: str) -> Optional[Dict[str, Any]]:
    """Most recent session_turns row that has narration text."""
    sid = str(session_id or "").strip()
    if not sid:
        return None
    conn = _connect()
    try:
        _ensure_schema(conn)
        row = conn.execute(
            """
            SELECT turn_no, user_input, narration_text
            FROM session_turns
            WHERE session_id = ?
              AND TRIM(COALESCE(narration_text, '')) <> ''
            ORDER BY turn_no DESC
            LIMIT 1
            """,
            (sid,),
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    finally:
        conn.close()
    if not row:
        return None
    return {
        "turn_no": int(row["turn_no"] or 0),
        "user_input": str(row["user_input"] or ""),
        "narration_text": str(row["narration_text"] or ""),
    }


def add_narration_feedback(
    world: str,
    sentiment: str,
    user_input: str,
    narration_excerpt: str,
    note: str = "",
    session_id: Optional[str] = None,
    turn_no: Optional[int] = None,
) -> int:
    """Persist a /good or /bad row. Empty session_id is a world default."""
    sid = str(session_id or "").strip() or None
    tno: Optional[int]
    try:
        tno = int(turn_no) if turn_no is not None else None
    except (TypeError, ValueError):
        tno = None
    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            """
            INSERT INTO narration_feedback (
                world, sentiment, user_input, narration_excerpt, note, created_at, session_id, turn_no
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                world or "",
                sentiment,
                (user_input or "")[:8000],
                (narration_excerpt or "")[:12000],
                (note or "")[:2000],
                datetime.now().isoformat(),
                sid,
                tno,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def delete_narration_feedback_for_turn(
    world: str,
    *,
    session_id: Optional[str] = None,
    turn_no: Optional[int] = None,
    sentiment: Optional[str] = None,
    world_defaults: bool = False,
) -> int:
    """Remove feedback rows for a turn. Returns deleted row count.

    ``session_id`` scopes to a save. ``world_defaults=True`` targets world-default
    rows (NULL/empty session_id). Pass ``sentiment`` to clear only good or bad.
    """
    wid = world or ""
    try:
        tno = int(turn_no) if turn_no is not None else None
    except (TypeError, ValueError):
        tno = None
    if tno is None:
        return 0
    sent = str(sentiment or "").strip().lower() or None
    sid = str(session_id or "").strip()
    conn = _connect()
    try:
        _ensure_schema(conn)
        if world_defaults:
            clause = "world = ? AND turn_no = ? AND (session_id IS NULL OR session_id = '')"
            params: List[Any] = [wid, tno]
        else:
            if not sid:
                return 0
            clause = "world = ? AND turn_no = ? AND session_id = ?"
            params = [wid, tno, sid]
        if sent:
            clause += " AND sentiment = ?"
            params.append(sent)
        cur = conn.execute(f"DELETE FROM narration_feedback WHERE {clause}", params)
        conn.commit()
        return int(cur.rowcount or 0)
    finally:
        conn.close()


def list_narration_feedback(
    world: str,
    *,
    session_id: Optional[str] = None,
    sentiment: Optional[str] = None,
    scope: str = "session",
    limit: int = 8,
) -> List[Dict[str, Any]]:
    """Recent feedback rows.

    scope ``session``: this save only.
    scope ``world``: world defaults (session_id IS NULL).
    scope ``both``: session rows first, then world defaults.
    """
    wid = world or ""
    cap = max(1, int(limit or 8))
    sid = str(session_id or "").strip()
    sent = str(sentiment or "").strip().lower() or None
    which = str(scope or "session").strip().lower()
    conn = _connect()
    try:
        _ensure_schema(conn)
        scopes: List[str]
        if which == "world":
            scopes = ["world"]
        elif which == "both":
            scopes = ["session", "world"]
        else:
            scopes = ["session"]
        out: List[Dict[str, Any]] = []
        seen: set[int] = set()
        for sc in scopes:
            if sc == "session":
                if not sid:
                    continue
                clause = "world = ? AND session_id = ?"
                params: List[Any] = [wid, sid]
            else:
                clause = "world = ? AND (session_id IS NULL OR session_id = '')"
                params = [wid]
            if sent:
                clause += " AND sentiment = ?"
                params.append(sent)
            params.append(cap)
            cur = conn.execute(
                f"""
                SELECT id, world, session_id, sentiment, user_input, narration_excerpt, note, created_at
                FROM narration_feedback
                WHERE {clause}
                ORDER BY id DESC
                LIMIT ?
                """,
                params,
            )
            for row in cur.fetchall():
                item = dict(row)
                rid = int(item.get("id") or 0)
                if rid in seen:
                    continue
                seen.add(rid)
                out.append(item)
                if len(out) >= cap and which != "both":
                    break
        if which == "both" and len(out) > cap:
            return out[:cap]
        return out
    finally:
        conn.close()


def narration_feedback_max_id(
    world: str,
    *,
    session_id: Optional[str] = None,
    inherit_world: bool = True,
) -> int:
    """Highest feedback id visible to this save (session rows, plus world defaults)."""
    wid = world or ""
    sid = str(session_id or "").strip()
    conn = _connect()
    try:
        _ensure_schema(conn)
        if sid and inherit_world:
            cur = conn.execute(
                """
                SELECT COALESCE(MAX(id), 0) FROM narration_feedback
                WHERE world = ? AND (
                    session_id = ? OR session_id IS NULL OR session_id = ''
                )
                """,
                (wid, sid),
            )
        elif sid:
            cur = conn.execute(
                """
                SELECT COALESCE(MAX(id), 0) FROM narration_feedback
                WHERE world = ? AND session_id = ?
                """,
                (wid, sid),
            )
        else:
            cur = conn.execute(
                """
                SELECT COALESCE(MAX(id), 0) FROM narration_feedback
                WHERE world = ? AND (session_id IS NULL OR session_id = '')
                """,
                (wid,),
            )
        row = cur.fetchone()
        return int(row[0] or 0) if row else 0
    finally:
        conn.close()


def count_narration_feedback_since(
    world: str,
    min_id: int,
    *,
    session_id: Optional[str] = None,
    inherit_world: bool = True,
) -> int:
    """Rows with id greater than ``min_id`` in the visible scope."""
    wid = world or ""
    sid = str(session_id or "").strip()
    floor = int(min_id or 0)
    conn = _connect()
    try:
        _ensure_schema(conn)
        if sid and inherit_world:
            cur = conn.execute(
                """
                SELECT COUNT(*) FROM narration_feedback
                WHERE world = ? AND id > ? AND (
                    session_id = ? OR session_id IS NULL OR session_id = ''
                )
                """,
                (wid, floor, sid),
            )
        elif sid:
            cur = conn.execute(
                """
                SELECT COUNT(*) FROM narration_feedback
                WHERE world = ? AND id > ? AND session_id = ?
                """,
                (wid, floor, sid),
            )
        else:
            cur = conn.execute(
                """
                SELECT COUNT(*) FROM narration_feedback
                WHERE world = ? AND id > ? AND (session_id IS NULL OR session_id = '')
                """,
                (wid, floor),
            )
        row = cur.fetchone()
        return int(row[0] or 0) if row else 0
    finally:
        conn.close()


def recent_good_feedback_excerpts(world: str, limit: int = 3, max_chars: int = 420) -> List[str]:
    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            """
            SELECT narration_excerpt FROM narration_feedback
            WHERE world = ? AND sentiment = 'good'
            ORDER BY id DESC
            LIMIT ?
            """,
            (world or "", limit),
        )
        out = []
        for r in cur.fetchall():
            tx = (r[0] or "").strip()
            if len(tx) > max_chars:
                tx = tx[: max_chars - 3] + "…"
            if tx:
                out.append(tx)
        return out
    finally:
        conn.close()


def recent_bad_feedback_notes(world: str, limit: int = 3, max_chars: int = 280) -> List[str]:
    conn = _connect()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            """
            SELECT COALESCE(NULLIF(note, ''), narration_excerpt) AS blob
            FROM narration_feedback
            WHERE world = ? AND sentiment = 'bad'
            ORDER BY id DESC
            LIMIT ?
            """,
            (world or "", limit),
        )
        out = []
        for r in cur.fetchall():
            tx = (r[0] or "").strip()
            if len(tx) > max_chars:
                tx = tx[: max_chars - 3] + "…"
            if tx:
                out.append(tx)
        return out
    finally:
        conn.close()


def import_legacy_json_files() -> int:
    """Import JSON saves from saves/*.json that are not yet in SQLite."""
    if not LEGACY_JSON_DIR.is_dir():
        return 0
    n = 0
    _c = _connect()
    try:
        _ensure_schema(_c)
    finally:
        _c.close()
    for fp in LEGACY_JSON_DIR.glob("*.json"):
        try:
            with open(fp, "r", encoding="utf-8") as f:
                data = json.load(f)
            sid = (data.get("metadata") or {}).get("session_id")
            if not sid:
                continue
            conn = _connect()
            try:
                _ensure_schema(conn)
                if conn.execute(
                    "SELECT 1 FROM save_sessions WHERE session_id = ?", (sid,)
                ).fetchone():
                    continue
            finally:
                conn.close()
            persist_session(data)
            n += 1
        except Exception:
            continue
    return n


def load_legacy_json_file(session_id: str) -> Optional[Dict[str, Any]]:
    """Fallback when session_id not in DB."""
    fp = LEGACY_JSON_DIR / f"{session_id}.json"
    if not fp.is_file():
        return None
    try:
        with open(fp, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def delete_legacy_json_file(session_id: str) -> None:
    fp = LEGACY_JSON_DIR / f"{session_id}.json"
    if fp.is_file():
        try:
            fp.unlink()
        except OSError:
            pass
