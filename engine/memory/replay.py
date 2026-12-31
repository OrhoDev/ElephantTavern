"""Checkpoint + ese_ledger replay for event-sourced sessions."""

from __future__ import annotations

import copy
import json
import logging
import sqlite3
import threading
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from engine.memory.policy import is_event_sourced_context

logger = logging.getLogger(__name__)


class MemoryTrimError(RuntimeError):
    """Target state was produced, but forward durable rows could not be removed."""


CHECKPOINT_SCHEMA_VERSION = 1
ESE_OPS_FORMAT_VERSION = 1

# Retrieval reads a lineage up to "now"; replay reads it up to a target turn.
EPISODIC_SCOPE_MAX_TURN = 1_000_000_000

# In-process LRU for materialized event-sourced session state.
# The database path is part of the key: the same session id on another file
# must not reuse a snapshot written against a different save.
_CACHE: "OrderedDict[Tuple[str, int, int], Dict[str, Any]]" = OrderedDict()
_MAX_CACHE_ENTRIES = 8
_CACHE_LOCK = threading.RLock()


def _cache_db_id() -> str:
    from engine.memory.schema import resolve_db_path

    return str(resolve_db_path())


def _cache_key(session_event_id: int, turn_number: int) -> Tuple[str, int, int]:
    return (_cache_db_id(), int(session_event_id), int(turn_number))


def get_cached_state(session_event_id: int, turn_number: int) -> Optional[Dict[str, Any]]:
    k = _cache_key(session_event_id, turn_number)
    with _CACHE_LOCK:
        if k not in _CACHE:
            return None
        _CACHE.move_to_end(k)
        return copy.deepcopy(_CACHE[k])


def set_cached_state(session_event_id: int, turn_number: int, state: Dict[str, Any]) -> None:
    k = _cache_key(session_event_id, turn_number)
    with _CACHE_LOCK:
        _CACHE[k] = copy.deepcopy(state)
        _CACHE.move_to_end(k)
        while len(_CACHE) > _MAX_CACHE_ENTRIES:
            _CACHE.popitem(last=False)


def invalidate_session(session_event_id: int, *, after_turn: Optional[int] = None) -> None:
    eid = int(session_event_id)
    db_id = _cache_db_id()
    with _CACHE_LOCK:
        doomed = []
        for k in _CACHE:
            if k[0] != db_id or k[1] != eid:
                continue
            if after_turn is None or k[2] > int(after_turn):
                doomed.append(k)
        for k in doomed:
            _CACHE.pop(k, None)


def invalidate_cached_from_turn(session_event_id: int, turn_number: int) -> None:
    """Drop cached snapshots at ``turn_number`` and every later turn.

    A purge or rewind that removes or replaces this turn's rows must not
    serve a snapshot materialized before that write. Snapshots for earlier
    turns were replayed only from rows this purge keeps.
    """
    invalidate_session(session_event_id, after_turn=int(turn_number) - 1)


# Dense by default: ESE omits some mechanics, so replay uses checkpoints.
DEFAULT_CHECKPOINT_INTERVAL = 1
HIGH_LOAD_CHECKPOINT_INTERVAL = 20
LOAD_COUNT_SHRINK_THRESHOLD = 10

# Retention from newest checkpoint: dense near head, coarser with age.
DENSE_RETENTION_TURNS = 50
MEDIUM_RETENTION_TURNS = 250
MEDIUM_RETENTION_STRIDE = 10
SPARSE_RETENTION_STRIDE = 50
PRUNE_EVERY_TURNS = 10

CHECKPOINT_STATE_KEYS = (
    "characters",
    "scene",
    "combat_active",
    "chrono",
    "global_inventory",
    "world_state",
    "nce_active",
    "nce_muted_entries",
    "turn_count",
    "user_character",
    "user_character_label",
    "persona_id",
    "event_log",
    "_pending_turn",
    "_secret_discoveries",
    "_session_secrets",
    "session_items",
    "_offscreen_checked_turn",
    "carried_sheets",
    # Occupancy stamps. Without these, load treats the current site as a new arrival.
    "_encounter_last_location",
    "_encounter_state",
    # Director state a full turn snapshot already keeps.
    "session_itinerary",
    "session_locations",
    "session_commitments",
    "music_mood",
    "session_staged_npcs",
)


@dataclass
class LineageSegment:
    session_event_id: int
    turn_start: int
    turn_end: int
    save_session_id: str = ""


# Work behind a turn reads the story, asks a model and writes much later. When the past was
# rewritten in between (a rewind, another draft, a new take), its result belongs nowhere.
_HISTORY_VERSION: Dict[int, int] = {}


def history_version(session_event_id: int) -> int:
    """Read it before the work. Compare inside the write transaction."""
    return _HISTORY_VERSION.get(int(session_event_id), 0)


def history_changed(session_event_id: int) -> None:
    """Call inside the transaction that removes rows."""
    sid = int(session_event_id)
    _HISTORY_VERSION[sid] = _HISTORY_VERSION.get(sid, 0) + 1


def materialize_checkpoint_state(context: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key in CHECKPOINT_STATE_KEYS:
        if key in context:
            out[key] = copy.deepcopy(context[key])
    out["schema_version"] = CHECKPOINT_SCHEMA_VERSION
    out["ese_ops_format_version"] = ESE_OPS_FORMAT_VERSION
    return out


def load_checkpoint_into_context(state: Dict[str, Any], context: Dict[str, Any]) -> None:
    if not isinstance(state, dict):
        return
    for key in CHECKPOINT_STATE_KEYS:
        if key in state:
            value = copy.deepcopy(state[key])
            if key == "_pending_turn" and not value:
                context.pop("_pending_turn", None)
            else:
                context[key] = value
        elif key in (
            "_pending_turn",
            "_secret_discoveries",
            "_session_secrets",
            "session_items",
            "carried_sheets",
            "_encounter_last_location",
            "_encounter_state",
        ):
            context.pop(key, None)


def normalize_memory_event_id(session_ref: Any, context: Optional[Dict[str, Any]] = None) -> int:
    from engine.memory_store import normalize_memory_event_id as _norm

    return _norm(session_ref, context)


def _ensure_session_memory_stats(conn, session_event_id: int) -> Dict[str, Any]:
    row = conn.execute(
        "SELECT load_count, checkpoint_interval FROM session_memory_stats WHERE session_id = ?",
        (session_event_id,),
    ).fetchone()
    if row:
        return dict(row)
    conn.execute(
        """
        INSERT INTO session_memory_stats (session_id, load_count, checkpoint_interval, last_load_at)
        VALUES (?, 0, ?, NULL)
        """,
        (session_event_id, DEFAULT_CHECKPOINT_INTERVAL),
    )
    return {"load_count": 0, "checkpoint_interval": DEFAULT_CHECKPOINT_INTERVAL}


def get_checkpoint_interval(session_event_id: int) -> int:
    from engine.memory_store import _connect, ensure_schema

    ensure_schema()
    conn = _connect()
    try:
        stats = _ensure_session_memory_stats(conn, session_event_id)
        conn.commit()
        interval = int(stats.get("checkpoint_interval") or DEFAULT_CHECKPOINT_INTERVAL)
        load_count = int(stats.get("load_count") or 0)
        if load_count > LOAD_COUNT_SHRINK_THRESHOLD:
            interval = min(interval, HIGH_LOAD_CHECKPOINT_INTERVAL)
        # A stored interval may only make checkpoints denser, never sparser. Saves written
        # before dense checkpointing hold 50 here; clamping upgrades them in place instead
        # of needing a migration over existing engine.db files.
        return max(1, min(interval, DEFAULT_CHECKPOINT_INTERVAL))
    finally:
        conn.close()


def record_session_load(session_event_id: int) -> None:
    from engine.memory_store import _connect, ensure_schema

    ensure_schema()
    conn = _connect()
    try:
        stats = _ensure_session_memory_stats(conn, session_event_id)
        load_count = int(stats.get("load_count") or 0) + 1
        interval = int(stats.get("checkpoint_interval") or DEFAULT_CHECKPOINT_INTERVAL)
        if load_count > LOAD_COUNT_SHRINK_THRESHOLD:
            interval = min(interval, HIGH_LOAD_CHECKPOINT_INTERVAL)
        now = int(datetime.now().timestamp())
        conn.execute(
            """
            UPDATE session_memory_stats
            SET load_count = ?, checkpoint_interval = ?, last_load_at = ?
            WHERE session_id = ?
            """,
            (load_count, interval, now, session_event_id),
        )
        conn.commit()
    finally:
        conn.close()


def find_checkpoint(
    session_event_id: int,
    target_turn: int,
    *,
    max_fork_turn: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    from engine.memory_store import _connect, ensure_schema

    ensure_schema()
    cap = int(max_fork_turn) if max_fork_turn is not None else int(target_turn)
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT id, session_id, turn_number, schema_version, state_json, created_at
            FROM checkpoints
            WHERE session_id = ? AND turn_number <= ?
            ORDER BY turn_number DESC, id DESC
            """,
            (session_event_id, cap),
        ).fetchall()
        for row in rows:
            if int(row["schema_version"]) != CHECKPOINT_SCHEMA_VERSION:
                continue
            try:
                state = json.loads(row["state_json"] or "{}")
            except (TypeError, ValueError):
                continue
            if not isinstance(state, dict):
                continue
            return {
                "id": row["id"],
                "session_id": row["session_id"],
                "turn_number": row["turn_number"],
                "schema_version": row["schema_version"],
                "state": state,
                "created_at": row["created_at"],
            }
        return None
    finally:
        conn.close()


def write_checkpoint(context: Dict[str, Any], *, turn_number: Optional[int] = None) -> Optional[int]:
    from engine.memory_store import ensure_memory_event_id, memory_transaction

    if not is_event_sourced_context(context):
        return None
    session_event_id = ensure_memory_event_id(context)
    turn_no = int(turn_number if turn_number is not None else context.get("turn_count") or 0)
    state = materialize_checkpoint_state(context)
    now = int(datetime.now().timestamp())
    with memory_transaction() as conn:
        cur = conn.execute(
            """
            INSERT INTO checkpoints (session_id, turn_number, schema_version, state_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(session_id, turn_number) DO UPDATE SET
                schema_version = excluded.schema_version,
                state_json = excluded.state_json,
                created_at = excluded.created_at
            """,
            (
                session_event_id,
                turn_no,
                CHECKPOINT_SCHEMA_VERSION,
                json.dumps(state, default=str),
                now,
            ),
        )
        row_id = int(cur.lastrowid or 0)
    # A snapshot cached when this turn was loaded is older than this write.
    invalidate_cached_from_turn(session_event_id, turn_no)
    return row_id


def checkpoint_turns_to_keep(turns: List[int]) -> Set[int]:
    """
    Retention decision for one session's checkpoint turns, newest-relative.

    The oldest checkpoint is always kept: it is the base every replay starts from, so
    dropping it would force a full-history reconstruction with no anchor.
    """
    present = sorted({int(t) for t in turns if int(t) > 0})
    if not present:
        return set()

    latest = present[-1]
    keep = {present[0], latest}
    for turn in present:
        age = latest - turn
        if age <= DENSE_RETENTION_TURNS:
            keep.add(turn)
        elif age <= MEDIUM_RETENTION_TURNS:
            if turn % MEDIUM_RETENTION_STRIDE == 0:
                keep.add(turn)
        elif turn % SPARSE_RETENTION_STRIDE == 0:
            keep.add(turn)
    return keep


def prune_checkpoints(session_event_id: int) -> int:
    """Apply the retention bands to one session. Returns how many rows were removed."""
    from engine.memory_store import memory_transaction

    with memory_transaction() as conn:
        rows = conn.execute(
            "SELECT turn_number FROM checkpoints WHERE session_id = ?",
            (session_event_id,),
        ).fetchall()
        present = [int(r["turn_number"]) for r in rows]
        if not present:
            return 0
        keep = checkpoint_turns_to_keep(present)
        drop = [t for t in present if t not in keep]
        if not drop:
            return 0
        conn.executemany(
            "DELETE FROM checkpoints WHERE session_id = ? AND turn_number = ?",
            [(session_event_id, t) for t in drop],
        )
        return len(drop)


def maybe_write_checkpoint(context: Dict[str, Any]) -> bool:
    if not is_event_sourced_context(context):
        return False
    from engine.memory_store import ensure_memory_event_id

    session_event_id = ensure_memory_event_id(context)
    turn_no = int(context.get("turn_count") or 0)
    if turn_no <= 0:
        return False
    interval = get_checkpoint_interval(session_event_id)
    if turn_no % interval != 0:
        return False
    write_checkpoint(context, turn_number=turn_no)
    if turn_no % PRUNE_EVERY_TURNS == 0:
        try:
            prune_checkpoints(session_event_id)
        except Exception as ex:
            # Retention is an optimization; a failure here must not fail the turn.
            logger.warning("checkpoint prune skipped for session %s: %s", session_event_id, ex)
    return True


def clear_session_scoped_rows(session_event_id: int) -> None:
    """Delete every attribute and relation row for one session.

    Replay does not call this when a checkpoint is missing. Inspecting turn N,
    or failing to replay it, must not wipe this session or any other session.
    """
    from engine.memory_store import memory_transaction

    with memory_transaction() as conn:
        conn.execute("DELETE FROM attributes WHERE session_id = ?", (session_event_id,))
        conn.execute("DELETE FROM relations WHERE session_id = ?", (session_event_id,))
    # Every turn's scoped rows were removed, so no cached snapshot is still valid.
    invalidate_session(session_event_id)


def _delete_event_side_tables(conn, doomed_ids: list[int]) -> None:
    """Drop child rows that reference ``events.id`` *before* deleting the events.

    ``event_embeddings.event_id`` and ``agendas.triggered_by`` are foreign keys.
    Deleting ``events`` first raises ``FOREIGN KEY constraint failed`` and aborts
    the analyst persist / draft-select purge.
    """
    if not doomed_ids:
        return
    placeholders = ",".join("?" * len(doomed_ids))
    conn.execute(f"DELETE FROM events_fts WHERE rowid IN ({placeholders})", doomed_ids)
    try:
        from engine.memory.mentions import delete_mentions_for_events

        delete_mentions_for_events(conn, doomed_ids)
    except Exception:
        pass
    try:
        conn.execute(
            f"DELETE FROM event_embeddings WHERE event_id IN ({placeholders})",
            doomed_ids,
        )
    except sqlite3.OperationalError:
        pass
    try:
        from engine.memory_store import _delete_event_vec_rows

        _delete_event_vec_rows(conn, doomed_ids)
    except Exception:
        pass
    try:
        conn.execute(
            f"UPDATE agendas SET triggered_by = NULL WHERE triggered_by IN ({placeholders})",
            doomed_ids,
        )
    except sqlite3.OperationalError:
        pass


def _restore_superseded_attributes(conn, doomed_attr_ids: list[int]) -> None:
    if not doomed_attr_ids:
        return
    placeholders = ",".join("?" * len(doomed_attr_ids))
    conn.execute(
        f"UPDATE attributes SET superseded_by = NULL WHERE superseded_by IN ({placeholders})",
        doomed_attr_ids,
    )


def _restore_superseded_relations(conn, doomed_rel_ids: list[int]) -> None:
    """Clear ``superseded_by`` pointers at doomed rows before deleting them.

    Older relation rows point *forward* at the replacement id. Deleting the
    replacement first raises ``FOREIGN KEY constraint failed``.
    """
    if not doomed_rel_ids:
        return
    placeholders = ",".join("?" * len(doomed_rel_ids))
    conn.execute(
        f"UPDATE relations SET superseded_by = NULL WHERE superseded_by IN ({placeholders})",
        doomed_rel_ids,
    )


def purge_session_memory_after_turn(session_event_id: int, target_turn: int) -> None:
    from engine.memory_store import memory_transaction

    target_turn = int(target_turn)
    with memory_transaction() as conn:
        purge_rows_after_turn(conn, session_event_id, target_turn)
    # Forward rows are gone, and the anchor snapshot may still hold state this
    # rewind is about to replace. Earlier turns were not built from those rows.
    invalidate_cached_from_turn(session_event_id, target_turn)


def purge_rows_after_turn(conn, session_event_id: int, target_turn: int) -> None:
    """The forward purge on the caller's transaction."""
    history_changed(session_event_id)
    cur = conn.execute(
        """
        SELECT id FROM events WHERE session_id = ? AND COALESCE(turn_number, 0) > ?
        """,
        (session_event_id, target_turn),
    )
    doomed_ids = [int(r["id"]) for r in cur.fetchall()]
    _delete_event_side_tables(conn, doomed_ids)
    conn.execute(
        "DELETE FROM events WHERE session_id = ? AND COALESCE(turn_number, 0) > ?",
        (session_event_id, target_turn),
    )
    from engine.memory.archive import purge_archive_after_turn

    purge_archive_after_turn(session_event_id, target_turn, conn=conn)
    conn.execute(
        "DELETE FROM checkpoints WHERE session_id = ? AND turn_number > ?",
        (session_event_id, target_turn),
    )
    attr_rows = conn.execute(
        """
        SELECT id FROM attributes
        WHERE session_id = ? AND COALESCE(turn_number, 0) > ?
        """,
        (session_event_id, target_turn),
    ).fetchall()
    doomed_attr_ids = [int(r["id"]) for r in attr_rows]
    _restore_superseded_attributes(conn, doomed_attr_ids)
    conn.execute(
        """
        DELETE FROM attributes
        WHERE session_id = ? AND COALESCE(turn_number, 0) > ?
        """,
        (session_event_id, target_turn),
    )
    row_ev = conn.execute(
        "SELECT MAX(created_at) AS ts FROM events WHERE session_id = ? AND COALESCE(turn_number, 0) = ?",
        (session_event_id, target_turn),
    ).fetchone()
    cutoff = row_ev["ts"] if row_ev and row_ev["ts"] is not None else None
    # Stamped rows follow the turn that wrote them. A shared wall-clock
    # second must not keep a later turn or drop this turn's relation.
    # Unstamped session rows still use the event clock; a null source_turn
    # is an authored baseline and is not selected here.
    rel_rows = conn.execute(
        """
        SELECT id FROM relations
        WHERE session_id = ? AND source_turn > ?
        """,
        (session_event_id, target_turn),
    ).fetchall()
    doomed_rel_ids = {int(r["id"]) for r in rel_rows}
    if cutoff is not None:
        legacy = conn.execute(
            """
            SELECT id FROM relations
            WHERE session_id = ? AND source_turn IS NULL AND created_at > ?
            """,
            (session_event_id, cutoff),
        ).fetchall()
        doomed_rel_ids.update(int(r["id"]) for r in legacy)
    if doomed_rel_ids:
        ordered = sorted(doomed_rel_ids)
        _restore_superseded_relations(conn, ordered)
        placeholders = ",".join("?" * len(ordered))
        conn.execute(
            f"DELETE FROM relations WHERE id IN ({placeholders})",
            ordered,
        )
    from engine.agenda_manager import purge_agenda_state_after_turn

    purge_agenda_state_after_turn(session_event_id, target_turn, conn=conn)


def _relation_ids_at_turn(
    conn,
    session_event_id: int,
    turn_number: int,
    lo,
    hi,
    prev_cutoff=None,
) -> List[int]:
    """Relations written on ``turn_number``.

    A stamped row belongs to the turn in ``source_turn``. A slash command
    between turns keeps the turn that had already finished, even when its
    clock falls before the next beat's events. An unstamped row uses this
    turn's own event clock. ``prev_cutoff`` stays in the signature for callers
    and does not widen that window back across the gap.
    """
    del prev_cutoff
    doomed: Set[int] = set()
    stamped = conn.execute(
        """
        SELECT id FROM relations
        WHERE session_id = ? AND source_turn = ?
        """,
        (session_event_id, int(turn_number)),
    ).fetchall()
    doomed.update(int(r["id"]) for r in stamped)
    if lo is not None and hi is not None:
        rows = conn.execute(
            """
            SELECT id FROM relations
            WHERE session_id = ? AND source_turn IS NULL
              AND created_at >= ? AND created_at <= ?
            """,
            (session_event_id, lo, hi),
        ).fetchall()
        doomed.update(int(r["id"]) for r in rows)
    return sorted(doomed)


def purge_session_memory_at_turn(
    session_event_id: int,
    turn_number: int,
    *,
    preserve_episodic: bool = False,
) -> None:
    """Drop durable writes for exactly ``turn_number`` (regen same-turn replace).

    ``preserve_episodic=True`` keeps canonical ``type='turn'`` narration. Deferred
    analyst rewrites the ledger for a beat that is already committed; deleting
    that row makes the next turn's BM25 miss the watchword once it leaves
    ``<history>``. Regen and uncommitted rollback leave the flag false so a
    discarded take is not searchable.
    """
    from engine.memory_store import memory_transaction

    turn_number = int(turn_number)
    episodic_sql = " AND type != 'turn' " if preserve_episodic else ""
    with memory_transaction() as conn:
        history_changed(session_event_id)
        cur = conn.execute(
            f"""
            SELECT id FROM events
            WHERE session_id = ? AND COALESCE(turn_number, 0) = ?
            {episodic_sql}
            """,
            (session_event_id, turn_number),
        )
        doomed_ids = [int(r["id"]) for r in cur.fetchall()]

        row_bounds = conn.execute(
            """
            SELECT MIN(created_at) AS lo, MAX(created_at) AS hi
            FROM events
            WHERE session_id = ? AND COALESCE(turn_number, 0) = ?
            """,
            (session_event_id, turn_number),
        ).fetchone()
        lo = row_bounds["lo"] if row_bounds else None
        hi = row_bounds["hi"] if row_bounds else None
        prev_hi = conn.execute(
            """
            SELECT MAX(created_at) AS ts FROM events
            WHERE session_id = ? AND COALESCE(turn_number, 0) < ?
            """,
            (session_event_id, turn_number),
        ).fetchone()
        prev_cutoff = prev_hi["ts"] if prev_hi and prev_hi["ts"] is not None else None

        _delete_event_side_tables(conn, doomed_ids)
        conn.execute(
            f"""
            DELETE FROM events
            WHERE session_id = ? AND COALESCE(turn_number, 0) = ?
            {episodic_sql}
            """,
            (session_event_id, turn_number),
        )
        conn.execute(
            "DELETE FROM checkpoints WHERE session_id = ? AND turn_number = ?",
            (session_event_id, turn_number),
        )

        attr_rows = conn.execute(
            """
            SELECT id FROM attributes
            WHERE session_id = ? AND COALESCE(turn_number, 0) = ?
            """,
            (session_event_id, turn_number),
        ).fetchall()
        doomed_attr_ids = [int(r["id"]) for r in attr_rows]
        _restore_superseded_attributes(conn, doomed_attr_ids)
        conn.execute(
            """
            DELETE FROM attributes
            WHERE session_id = ? AND COALESCE(turn_number, 0) = ?
            """,
            (session_event_id, turn_number),
        )

        doomed_rel_ids = _relation_ids_at_turn(
            conn, session_event_id, turn_number, lo, hi, prev_cutoff
        )
        if doomed_rel_ids:
            _restore_superseded_relations(conn, doomed_rel_ids)
            placeholders = ",".join("?" * len(doomed_rel_ids))
            conn.execute(
                f"DELETE FROM relations WHERE id IN ({placeholders})",
                doomed_rel_ids,
            )
        from engine.agenda_manager import purge_agenda_state_at_turn

        purge_agenda_state_at_turn(session_event_id, turn_number, conn=conn)
        from engine.memory.archive import purge_archive_at_turn

        purge_archive_at_turn(session_event_id, turn_number, conn=conn)
    # This turn's rows were replaced, so the anchor snapshot is stale too.
    invalidate_cached_from_turn(session_event_id, turn_number)


def fetch_ese_events(
    segments: List[LineageSegment],
    after_turn: int,
    upto_turn: int,
) -> List[Dict[str, Any]]:
    from engine.memory_store import _connect, ensure_schema

    ensure_schema()
    events: List[Dict[str, Any]] = []
    conn = _connect()
    try:
        for seg in segments:
            lo = max(int(after_turn), int(seg.turn_start) - 1)
            hi = min(int(upto_turn), int(seg.turn_end))
            if hi <= lo:
                continue
            rows = conn.execute(
                """
                SELECT id, session_id, turn_number, type, extractions_json, content, created_at
                FROM events
                WHERE session_id = ?
                  AND type = 'ese_ledger'
                  AND turn_number > ?
                  AND turn_number <= ?
                ORDER BY turn_number ASC, id ASC
                """,
                (seg.session_event_id, lo, hi),
            ).fetchall()
            for row in rows:
                events.append(dict(row))
        events.sort(key=lambda r: (int(r.get("turn_number") or 0), int(r.get("id") or 0)))
        return events
    finally:
        conn.close()


def _parse_ese_ops(event_row: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = event_row.get("extractions_json")
    if not raw:
        return []
    try:
        payload = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    if not isinstance(payload, dict):
        return []
    ops = payload.get("ese_ops")
    if not isinstance(ops, list):
        return []
    out = []
    for op in ops:
        if isinstance(op, dict):
            row = dict(op)
            row["committed"] = True
            out.append(row)
    return out


def replay_events(
    events: List[Dict[str, Any]],
    context: Dict[str, Any],
    *,
    persist: bool = True,
) -> Dict[str, Any]:
    from engine.ese_apply import apply_ese_ops
    from engine.memory_store import (
        ensure_memory_event_id,
        push_state_to_db,
        world_id_from_context,
    )

    session_id = ensure_memory_event_id(context)
    turn_no = int(context.get("turn_count") or 0)
    applied_total = 0
    for event in events:
        ops = _parse_ese_ops(event)
        if not ops:
            continue
        turn_no = int(event.get("turn_number") or turn_no)
        apply_ese_ops(
            ops,
            context,
            session_id=session_id if persist else None,
            turn_number=turn_no,
            persist_changes=persist,
            replay_mode=True,
        )
        applied_total += len(ops)
    result: Dict[str, Any] = {"applied_ops": applied_total, "event_count": len(events)}
    if persist:
        push_error: Optional[str] = None
        for char in context.get("characters") or []:
            if not isinstance(char, dict):
                continue
            try:
                push_state_to_db(
                    char,
                    session_id=session_id,
                    turn_number=turn_no,
                    world_id=world_id_from_context(context),
                )
            except Exception as ex:
                logger.warning("push_state_to_db after replay failed: %s", ex)
                if push_error is None:
                    push_error = str(ex)
        if push_error is not None:
            result["push_state_failed"] = True
            result["push_state_error"] = push_error
    return result


def resolve_lineage_segments(
    save_session_id: str,
    context: Optional[Dict[str, Any]] = None,
    *,
    target_turn: int,
) -> List[LineageSegment]:
    from engine.session_store import resolve_session_lineage

    own_memory = isinstance(context, dict) and context.get("memory_self_contained")
    rows = [] if own_memory else resolve_session_lineage(save_session_id)
    if not rows:
        eid = normalize_memory_event_id(save_session_id, context)
        return [LineageSegment(session_event_id=eid, turn_start=1, turn_end=int(target_turn), save_session_id=save_session_id)]

    ordered = sorted(rows, key=lambda r: int(r.get("depth") or 0), reverse=True)
    segments: List[LineageSegment] = []
    leaf_sid = str(ordered[-1].get("session_id") or save_session_id)
    for i, row in enumerate(ordered):
        sid = str(row.get("session_id") or "")
        seg_ctx = context if sid == leaf_sid else {"memory_session_id": sid}
        event_id = normalize_memory_event_id(sid, seg_ctx)
        if i == 0:
            turn_start = 1
        else:
            turn_start = int(row.get("fork_turn_number") or 0) + 1
        if i == len(ordered) - 1:
            turn_end = int(target_turn)
        else:
            turn_end = int(ordered[i + 1].get("fork_turn_number") or 0)
        segments.append(
            LineageSegment(
                session_event_id=event_id,
                turn_start=turn_start,
                turn_end=turn_end,
                save_session_id=sid,
            )
        )
    return segments


def episodic_lineage_scope(
    save_session_id: str,
    context: Optional[Dict[str, Any]] = None,
) -> List[Tuple[int, int, int]]:
    """Session/turn ranges a playthrough may read episodic memory from.

    A branch persists only its own post-fork events, so retrieval scoped to a single
    session id would silently lose every inherited turn. Segments are turn-disjoint,
    so a turn number still resolves to exactly one ancestor. Unbounded at the head
    because retrieval wants everything up to now, not up to a replay target.
    """
    sid = str(save_session_id or "").strip()
    if not sid:
        return []
    try:
        segments = resolve_lineage_segments(sid, context, target_turn=EPISODIC_SCOPE_MAX_TURN)
    except Exception as exc:
        logger.warning("Episodic lineage scope failed for %s: %s", sid, exc)
        return []
    out: List[Tuple[int, int, int]] = []
    for seg in segments:
        event_id = int(seg.session_event_id or 0)
        if event_id <= 0 or int(seg.turn_end) < int(seg.turn_start):
            continue
        out.append((event_id, int(seg.turn_start), int(seg.turn_end)))
    if out:
        # The root segment owns turn 0 rows written during world bootstrap.
        root_id, _, root_end = out[0]
        out[0] = (root_id, 0, root_end)
    return out


def _context_lineage_hint(context: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(context, dict):
        return False
    try:
        fork = int(context.get("fork_turn_number") or context.get("branch_point_turn") or 0)
    except (TypeError, ValueError):
        fork = 0
    if fork > 0:
        return True
    if str(context.get("parent_session_id") or "").strip():
        return True
    return bool(context.get("is_branch"))


def episodic_retrieval_scope(
    save_session_id: str,
    context: Optional[Dict[str, Any]] = None,
) -> List[Tuple[int, int, int]]:
    """Lineage ranges episodic retrieval should search.

    Mechanical replay already inherits pre-fork turns from
    ``save_sessions.parent_session_id``. Retrieval has to use that same
    lineage when the context still marks a branch, and when the context lost
    ``fork_turn_number`` but the save row did not. An unforked save returns
    an empty list so the caller keeps a single-session predicate.
    """
    sid = str(save_session_id or "").strip()
    if not sid:
        return []
    if isinstance(context, dict) and context.get("memory_self_contained"):
        return []
    if not _context_lineage_hint(context):
        try:
            from engine.session_store import resolve_session_lineage

            rows = resolve_session_lineage(sid)
        except Exception as exc:
            logger.warning("Episodic lineage lookup failed for %s: %s", sid, exc)
            return []
        if not any(str(row.get("parent_session_id") or "").strip() for row in rows):
            return []
    return episodic_lineage_scope(sid, context)


def replay_session_to_context(
    context: Dict[str, Any],
    target_turn: int,
    *,
    save_session_id: Optional[str] = None,
    persist: bool = True,
) -> Dict[str, Any]:
    from engine.memory_store import ensure_memory_event_id

    if not is_event_sourced_context(context):
        return {"skipped": True, "reason": "not_event_sourced"}
    session_event_id = ensure_memory_event_id(context)
    sid = str(save_session_id or context.get("memory_session_id") or "").strip()
    segments = (
        resolve_lineage_segments(sid, context, target_turn=target_turn)
        if sid
        else [LineageSegment(session_event_id=session_event_id, turn_start=1, turn_end=int(target_turn))]
    )

    checkpoint_turn = 0
    checkpoint_state: Optional[Dict[str, Any]] = None
    for seg in reversed(segments):
        cp = find_checkpoint(seg.session_event_id, target_turn, max_fork_turn=seg.turn_end)
        if cp:
            checkpoint_turn = int(cp["turn_number"])
            checkpoint_state = cp["state"]
            break

    if checkpoint_state is not None:
        load_checkpoint_into_context(checkpoint_state, context)
    # No checkpoint: replay ese_ledger from the start of the lineage onto the
    # context we were given. Do not delete attribute or relation rows. The
    # session id resolved here can belong to a parent, and a missing
    # checkpoint is not evidence that those rows are past the replay horizon.
    # Forward rows are removed only by purge_session_memory_after_turn after
    # a rewind's replay has succeeded.

    context["turn_count"] = int(target_turn)
    events = fetch_ese_events(segments, checkpoint_turn, target_turn)
    replay_out = replay_events(events, context, persist=persist)
    context["turn_count"] = int(target_turn)
    return {
        "checkpoint_turn": checkpoint_turn,
        "events_replayed": len(events),
        **replay_out,
    }


def maybe_flatten_deep_lineage(save_session_id: str, *, depth_threshold: int = 10) -> bool:
    """Background optimization: write flattened checkpoint for deep branch chains."""
    from engine.session_store import resolve_session_lineage

    rows = resolve_session_lineage(save_session_id)
    if len(rows) <= depth_threshold:
        return False
    leaf = rows[-1]  # rows run root first
    sid = str(leaf.get("session_id") or "")
    if not sid:
        return False
    try:
        from engine.session_store import load_session
        from engine.state_manager import StateManager
        from engine.context import create_context

        data = load_session(sid)
        if not data:
            return False
        ctx_data = data.get("context") or {}
        meta = data.get("metadata") or {}
        if not is_event_sourced_context(ctx_data) and not str(meta.get("memory_mode") or "") == "event_sourced":
            return False
        wn = str(meta.get("world") or "standalone")
        sm = StateManager(world_name=wn)
        try:
            context = create_context(
                state_manager=sm,
                characters=ctx_data.get("characters") or [],
                user_character=ctx_data.get("user_character") or "",
                scene=ctx_data.get("scene") or "",
                mode=ctx_data.get("mode", "api"),
            )
            for k, v in ctx_data.items():
                if k != "state_manager":
                    context[k] = copy.deepcopy(v)
            context["memory_mode"] = "event_sourced"
            turn_no = int(context.get("turn_count") or 0)
            replay_session_to_context(context, turn_no, save_session_id=sid, persist=True)
            write_checkpoint(context, turn_number=turn_no)
            return True
        finally:
            from engine.state_manager import close_state_manager

            close_state_manager(sm)
    except Exception as ex:
        logger.warning("lineage flatten failed for %s: %s", sid, ex)
        return False


def _memory_lineage_id(context: Dict[str, Any], save_session_id: Optional[str]) -> str:
    """File save id for lineage lookup, without replacing a memory id.

    An existing ``memory_session_id`` stays so graph, export, and lineage
    rows stored under it still match. The file id is copied onto the context
    only when that key is absent. A saved ``memory_event_id`` stays even when
    it is not the hash of the current string id: init can rename
    ``memory_session_id`` to the file id after the integer id was already
    bound, and the checkpoints live under that integer. Drop the integer only
    when it is missing or unusable, so the caller can bind one. A session with
    neither id is left blank here so ``ensure_memory_event_id`` can mint one.
    """
    file_sid = str(save_session_id or "").strip()
    if file_sid and not str(context.get("memory_session_id") or "").strip():
        context["memory_session_id"] = file_sid
    kept = str(context.get("memory_session_id") or "").strip()
    current = context.get("memory_event_id")
    try:
        current_n = int(current) if current is not None and str(current).strip() != "" else 0
    except (TypeError, ValueError):
        current_n = 0
    if current_n <= 0:
        context.pop("memory_event_id", None)
    return file_sid or kept


def hydrate_event_sourced_session(
    context: Dict[str, Any],
    *,
    save_session_id: str,
    metadata: Optional[Dict[str, Any]] = None,
    target_turn: Optional[int] = None,
    persist: bool = True,
) -> Dict[str, Any]:
    """
    Replay ese_ledger into ``context`` for event-sourced saves (checkpoint + short replay).
    Uses in-process LRU cache when the same (session, turn) was loaded recently.

    Session load keeps ``persist=True`` so vitals are mirrored and the snapshot
    can be cached. A caller that only needs to read turn N passes ``persist=False``
    and this does not write vitals, bump the load counter, cache the snapshot,
    or flatten lineage.
    """
    from engine.memory.policy import is_event_sourced_session
    from engine.memory_store import ensure_memory_event_id

    if not is_event_sourced_session(context, metadata):
        return {"skipped": True, "reason": "not_event_sourced"}

    sid = _memory_lineage_id(context, save_session_id)
    turn_no = int(target_turn if target_turn is not None else context.get("turn_count") or 0)
    session_event_id = ensure_memory_event_id(context)

    cached = get_cached_state(session_event_id, turn_no)
    if cached:
        load_checkpoint_into_context(cached, context)
        context["turn_count"] = turn_no
        return {"cache_hit": True, "turn": turn_no, "session_event_id": session_event_id}

    if persist:
        record_session_load(session_event_id)
    out = replay_session_to_context(
        context,
        turn_no,
        save_session_id=sid or None,
        persist=persist,
    )
    if persist and out.get("push_state_failed"):
        logger.warning(
            "event-sourced hydrate left vitals unmirrored session=%s turn=%s: %s",
            session_event_id,
            turn_no,
            out.get("push_state_error") or "push_state_to_db failed",
        )
    elif persist and not out.get("skipped"):
        set_cached_state(session_event_id, turn_no, materialize_checkpoint_state(context))
    try:
        if persist and sid and not out.get("push_state_failed") and not context.get(
            "memory_self_contained"
        ):
            maybe_flatten_deep_lineage(sid)
    except Exception as ex:
        logger.debug("lineage flatten skipped: %s", ex)
    out["cache_hit"] = False
    out["turn"] = turn_no
    out["session_event_id"] = session_event_id
    return out


def apply_event_sourced_rewind(
    context: Dict[str, Any],
    *,
    save_session_id: str,
    target_turn: int,
) -> Dict[str, Any]:
    """Replay simulation state to ``target_turn``, then drop durable rows after it.

    Purge runs only after hydrate has produced the target state. A failed
    replay leaves forward rows in place. A failed purge raises
    ``MemoryTrimError`` and does not claim the rewind deleted nothing.
    """
    from engine.memory.policy import is_event_sourced_context
    from engine.memory_store import ensure_memory_event_id

    if not is_event_sourced_context(context):
        return {"skipped": True, "reason": "not_event_sourced"}
    sid = _memory_lineage_id(context, save_session_id)
    session_event_id = ensure_memory_event_id(context)
    target_turn = int(target_turn)
    # The anchor cache can still describe this turn from before the rewind.
    # Drop that snapshot only. Forward SQLite rows stay until replay has
    # produced the target state, so a failed replay cannot leave the database
    # truncated while the live session still shows the old turn.
    invalidate_cached_from_turn(session_event_id, target_turn)
    out = hydrate_event_sourced_session(
        context,
        save_session_id=sid,
        target_turn=target_turn,
        persist=True,
    )
    if out.get("skipped"):
        return out
    if out.get("push_state_failed"):
        raise RuntimeError(
            out.get("push_state_error") or "push_state_to_db failed during rewind"
        )
    try:
        purge_session_memory_after_turn(session_event_id, target_turn)
    except Exception as ex:
        raise MemoryTrimError("Memory could not be trimmed.") from ex
    return out


def seed_event_sourced_session(context: Dict[str, Any], *, turn_number: int = 0) -> Optional[int]:
    """Write initial checkpoint for a new event-sourced session."""
    from engine.memory.policy import enable_event_sourced_mode
    from engine.memory_store import ensure_memory_event_id

    enable_event_sourced_mode(context)
    ensure_memory_event_id(context)
    return write_checkpoint(context, turn_number=int(turn_number))
