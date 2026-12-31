"""Width of the semantic index follows the embedder that filled it.

sqlite-vec cannot alter a vec0 column. A different model or a different
vector length drops ``event_vec`` and refills it from turn text. An index
whose stored model and width already match is left in place.
"""

from __future__ import annotations

import logging
import re
import struct
import threading
from typing import Any, Optional

logger = logging.getLogger(__name__)

DEFAULT_WIDTH = 768
MAX_WIDTH = 4096
_WIDTH_RE = re.compile(r"float\[(\d+)\]")

_LOCK = threading.Lock()
_RUNNING = False
_PENDING: Optional[tuple[str, int, Optional[dict]]] = None


def pack_f32(values: list[float]) -> bytes:
    try:
        import sqlite_vec

        return sqlite_vec.serialize_float32(values)
    except Exception:
        return struct.pack(f"<{len(values)}f", *(float(x) for x in values))


def _conn():
    from engine.memory.schema import get_db_connection

    return get_db_connection()


def table_width(conn) -> Optional[int]:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'event_vec'"
    ).fetchone()
    sql = ""
    if row is not None:
        sql = str(row["sql"] if hasattr(row, "keys") else row[0] or "")
    match = _WIDTH_RE.search(sql)
    if not match:
        return None
    return int(match.group(1))


def ensure_meta(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS event_vec_meta (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            model_key TEXT NOT NULL,
            width INTEGER NOT NULL
        )
        """
    )


def read_identity(conn) -> Optional[tuple[str, int]]:
    ensure_meta(conn)
    row = conn.execute(
        "SELECT model_key, width FROM event_vec_meta WHERE id = 1"
    ).fetchone()
    if row is None:
        return None
    model = str(row["model_key"] or "")
    try:
        width = int(row["width"])
    except (TypeError, ValueError):
        return None
    if width < 1:
        return None
    return model, width


def write_identity(conn, model_key: str, width: int) -> None:
    ensure_meta(conn)
    conn.execute(
        """
        INSERT INTO event_vec_meta (id, model_key, width)
        VALUES (1, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            model_key = excluded.model_key,
            width = excluded.width
        """,
        (str(model_key or ""), int(width)),
    )
    conn.commit()


def _create(conn, width: int) -> bool:
    if width < 1 or width > MAX_WIDTH:
        return False
    try:
        conn.execute(
            f"CREATE VIRTUAL TABLE event_vec USING vec0(embedding float[{int(width)}])"
        )
        conn.commit()
        return table_width(conn) == int(width)
    except Exception as exc:
        logger.warning("Could not create event_vec at %s: %s", width, exc)
        try:
            conn.rollback()
        except Exception:
            pass
        return False


def ensure_default_index(conn) -> None:
    """Create the historical 768-wide table when a save has none yet."""
    ensure_meta(conn)
    conn.commit()
    if table_width(conn) is not None:
        return
    from engine.memory.schema import _SQLITE_VEC_AVAILABLE

    if not _SQLITE_VEC_AVAILABLE:
        return
    _create(conn, DEFAULT_WIDTH)


def _adopt(conn, width: int) -> Optional[tuple[str, int]]:
    blob_len = int(width) * 4
    row = conn.execute(
        """
        SELECT model, COUNT(*) AS n
        FROM event_embeddings
        WHERE model != ''
          AND embedding IS NOT NULL
          AND length(embedding) = ?
        GROUP BY model
        ORDER BY n DESC
        LIMIT 1
        """,
        (blob_len,),
    ).fetchone()
    if row is None:
        return None
    model = str(row["model"] or "")
    if not model:
        return None
    write_identity(conn, model, width)
    return model, width


def _restore(conn, old_sql: str) -> None:
    if not old_sql:
        return
    try:
        conn.execute(old_sql)
        conn.commit()
    except Exception as exc:
        logger.warning("Could not restore event_vec: %s", exc)


def note_vector(model_key: str, width: int, config: Optional[dict] = None) -> str:
    """Decide whether this vector can enter the current index.

    Returns ``insert`` when the table already agrees, ``rebuild`` when a
    replacement was scheduled, or ``skip`` when the length cannot be indexed.
    """
    model = str(model_key or "").strip()
    try:
        size = int(width)
    except (TypeError, ValueError):
        return "skip"
    if size < 1 or size > MAX_WIDTH or not model:
        return "skip"
    conn = _conn()
    try:
        ensure_meta(conn)
        live = table_width(conn)
        if live is None:
            if not _create(conn, size):
                return "skip"
            write_identity(conn, model, size)
            return "insert"
        owner = read_identity(conn)
        if owner is None:
            owner = _adopt(conn, live)
        if owner is None and live == size:
            write_identity(conn, model, size)
            return "insert"
        if owner and owner[0] == model and owner[1] == size and live == size:
            return "insert"
    finally:
        conn.close()
    schedule_rebuild(model, size, config)
    return "rebuild"


def index_status() -> dict[str, Any]:
    width = 0
    model = ""
    try:
        conn = _conn()
    except Exception:
        conn = None
    if conn is not None:
        try:
            width = int(table_width(conn) or 0)
            row = conn.execute(
                "SELECT model_key FROM event_vec_meta WHERE id = 1"
            ).fetchone()
            if row is not None:
                model = str(row["model_key"] or "")
        except Exception:
            width = int(width or 0)
        finally:
            conn.close()
    with _LOCK:
        pending = _PENDING
        running = _RUNNING
    target = int(pending[1]) if pending else width
    return {
        "width": width,
        "model_key": model,
        "rebuilding": running,
        "target_width": target,
    }


def wait_for_idle(timeout_s: float = 5.0) -> bool:
    import time

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        with _LOCK:
            if not _RUNNING and _PENDING is None:
                return True
        time.sleep(0.02)
    return False


def schedule_rebuild(model_key: str, width: int, config: Optional[dict]) -> None:
    global _RUNNING, _PENDING
    with _LOCK:
        _PENDING = (str(model_key), int(width), config)
        if _RUNNING:
            return
        _RUNNING = True
    threading.Thread(target=_rebuild_loop, daemon=True).start()


def _rebuild_loop() -> None:
    global _RUNNING, _PENDING
    while True:
        with _LOCK:
            target = _PENDING
            _PENDING = None
            if target is None:
                _RUNNING = False
                return
        try:
            rebuild_index(target[0], target[1], target[2])
        except Exception as exc:
            logger.warning("Semantic index rebuild failed: %s", exc)


def rebuild_index(model_key: str, width: int, config: Optional[dict] = None) -> bool:
    """Replace event_vec at ``width`` and refill turns for ``model_key``."""
    size = int(width)
    model = str(model_key or "").strip()
    if size < 1 or size > MAX_WIDTH or not model:
        return False
    conn = _conn()
    old_sql = ""
    try:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'event_vec'"
        ).fetchone()
        if row is not None:
            old_sql = str(row["sql"] or "")
        if table_width(conn) is not None:
            conn.execute("DROP TABLE event_vec")
            conn.commit()
        if not _create(conn, size):
            _restore(conn, old_sql)
            return False
        write_identity(conn, model, size)
        turns = conn.execute(
            """
            SELECT id, content
            FROM events
            WHERE type = 'turn'
              AND content IS NOT NULL
              AND trim(content) != ''
            """
        ).fetchall()
        stored = {
            int(item["event_id"]): item["embedding"]
            for item in conn.execute(
                """
                SELECT event_id, embedding
                FROM event_embeddings
                WHERE model = ?
                  AND embedding IS NOT NULL
                  AND length(embedding) = ?
                """,
                (model, size * 4),
            ).fetchall()
        }
    finally:
        conn.close()

    from engine.memory.retrieval_semantic import _embed_and_store_event

    for turn in turns:
        event_id = int(turn["id"])
        blob = stored.get(event_id)
        if blob:
            _insert_vec(event_id, blob)
            continue
        _embed_and_store_event(event_id, str(turn["content"] or ""), config)
    return True


def fill_gaps(session_id: Optional[int], config: Optional[dict] = None) -> None:
    """Index turns that have a vector but are missing from ``event_vec``.

    A rebuild that the app did not live to finish leaves the rest of the turns out,
    and nothing else looks for them because they do have a vector.
    """
    conn = _conn()
    try:
        owner = read_identity(conn)
        if owner is None or table_width(conn) != owner[1]:
            return
        model, width = owner
        missing = conn.execute(
            """
            SELECT e.id, e.content, (
                SELECT n.embedding FROM event_embeddings n
                WHERE n.event_id = e.id AND n.model = ? AND length(n.embedding) = ?
            ) AS embedding
            FROM events e
            WHERE e.type = 'turn' AND trim(coalesce(e.content, '')) != ''
              AND (? IS NULL OR e.session_id = ?)
              AND EXISTS (SELECT 1 FROM event_embeddings n WHERE n.event_id = e.id)
              AND e.id NOT IN (SELECT rowid FROM event_vec)
            ORDER BY e.id DESC
            """,
            (model, width * 4, session_id, session_id),
        ).fetchall()
    except Exception as exc:  # sqlite-vec is optional
        logger.debug("No index to complete: %s", exc)
        return
    finally:
        conn.close()

    from engine.memory.retrieval_semantic import _embed_and_store_event

    for turn in missing:
        if turn["embedding"]:
            _insert_vec(int(turn["id"]), turn["embedding"])
        elif _embed_and_store_event(int(turn["id"]), str(turn["content"]), config) is False:
            return


def _insert_vec(event_id: int, blob: bytes) -> None:
    conn = _conn()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO event_vec (rowid, embedding) VALUES (?, ?)",
            (int(event_id), blob),
        )
        conn.commit()
    except Exception as exc:
        logger.warning("Could not copy embedding for event %s: %s", event_id, exc)
    finally:
        conn.close()
