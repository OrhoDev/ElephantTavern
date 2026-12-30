"""A story keeps one memory id. Restoring a snapshot must not change it, and a
branch or an import gets its own complete copy under a new one.

Turn snapshots are whole contexts, so they carry the ids of the save that played
the turn. In a branch or an imported save those are somebody else's.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

# What says "this is that save", as opposed to what happened in it.
IDENTITY_KEYS = (
    "session_id",
    "memory_session_id",
    "memory_event_id",
    "parent_session_id",
    "fork_turn_number",
    "branch_point_turn",
    "is_branch",
    "memory_self_contained",
    "sandbox_world_id",
)


def carry_session_identity(owner: Any, snapshot: Any) -> None:
    """Make a restored snapshot belong to ``owner``, whoever recorded it."""
    if not isinstance(owner, dict) or not isinstance(snapshot, dict):
        return
    if not str(owner.get("memory_session_id") or "").strip():
        return
    for key in IDENTITY_KEYS:
        if owner.get(key) is not None:
            snapshot[key] = owner[key]
        else:
            snapshot.pop(key, None)
    sandbox = str(owner.get("sandbox_world_id") or "").strip()
    if not sandbox:
        return
    # A Character DM's lore lives in its own world folder.
    if "_rehydrate_world" in snapshot:
        snapshot["_rehydrate_world"] = sandbox
    if owner.get("state_manager") is not None and "state_manager" in snapshot:
        snapshot["state_manager"] = owner["state_manager"]


def carry_identity_into_turn_log(owner: Dict[str, Any], turn_log: Any) -> None:
    for entry in turn_log or []:
        runtime = entry.get("_runtime") if isinstance(entry, dict) else None
        if not isinstance(runtime, dict):
            continue
        carry_session_identity(owner, runtime.get("pre_context"))
        for ctx in runtime.get("draft_contexts") or []:
            carry_session_identity(owner, ctx)


def rename_session_refs(value: Any, old_id: Any, new_id: Any) -> Any:
    """Item cards are named ``s{id}:compass``. Point every mention at the new id."""
    old, new = int(old_id or 0), int(new_id or 0)
    if old <= 0 or new <= 0 or old == new:
        return value
    card, card_to = re.compile(rf"(?<![0-9A-Za-z])s{old}:"), f"s{new}:"
    scope, scope_to = re.compile(rf"(?<![0-9A-Za-z])session:{old}(?!\d)"), f"session:{new}"
    needle = f"{old}"

    def _walk(node: Any) -> Any:
        if isinstance(node, str):
            if needle not in node:
                return node
            return scope.sub(scope_to, card.sub(card_to, node))
        if isinstance(node, dict):
            return {_walk(k): _walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [_walk(v) for v in node]
        return node

    return _walk(value)


def rename_entity_world(graph: Any, old_world: Any, new_world: Any) -> None:
    """People in a copied Character DM belong to the copy's own world."""
    old, new = str(old_world or "").strip(), str(new_world or "").strip()
    if not isinstance(graph, dict) or not old or not new or old == new:
        return
    for row in graph.get("goals") or []:
        if isinstance(row, dict) and str(row.get("world_id") or "") == old:
            row["world_id"] = new
    for table, refs in (("attributes", ("entity",)), ("relations", ("subject", "object"))):
        for row in graph.get(table) or []:
            for key in refs:
                ref = row.get(key) if isinstance(row, dict) else None
                if isinstance(ref, dict) and str(ref.get("world_id") or "") == old:
                    ref["world_id"] = new


def copy_session_memory(
    src: int,
    dst: int,
    max_turn: int,
    *,
    src_world: Optional[str] = None,
    dst_context: Optional[Dict[str, Any]] = None,
) -> None:
    """Give ``dst`` everything ``src`` remembered at the end of ``max_turn``.

    Replaced facts come along, so the copy can rewind past the fork. The copy is
    whole and then cut with the same purge a rewind uses: one meaning of "as of
    turn N".
    """
    from engine.memory.replay import purge_session_memory_after_turn
    from engine.memory.schema import ensure_schema, memory_transaction
    from engine.memory.transfer import dump_memory_rows, write_memory_rows

    if not src or not dst or int(src) == int(dst):
        return
    ensure_schema()
    ctx = dst_context if isinstance(dst_context, dict) else {}
    graph = rename_session_refs(dump_memory_rows(int(src)), src, dst)
    rename_entity_world(graph, src_world, ctx.get("sandbox_world_id"))
    with memory_transaction() as conn:
        event_ids = write_memory_rows(int(dst), graph, ctx, conn)
        pairs = [(new, old) for old, new in event_ids.items()]
        conn.executemany(
            """
            INSERT OR IGNORE INTO event_embeddings (event_id, embedding, model, created_at)
            SELECT ?, embedding, model, created_at FROM event_embeddings WHERE event_id = ?
            """,
            pairs,
        )
        conn.executemany(
            "INSERT INTO event_notes (event_id, content, embedding, model, about, edited) "
            "SELECT ?, content, embedding, model, about, edited FROM event_notes WHERE event_id = ? ORDER BY id",
            pairs,
        )
        try:
            conn.executemany(
                "INSERT OR IGNORE INTO event_vec (rowid, embedding) "
                "SELECT ?, embedding FROM event_vec WHERE rowid = ?",
                pairs,
            )
        except Exception:
            pass  # sqlite-vec is optional; the vectors above can rebuild it
        conn.execute(
            """
            INSERT OR IGNORE INTO agenda_session_state
                (session_id, agenda_id, status, resolved_turn, resolved_at)
            SELECT ?, agenda_id, status, resolved_turn, resolved_at
            FROM agenda_session_state WHERE session_id = ?
            """,
            (int(dst), int(src)),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO analyst_archive_items
                (session_id, source_turn, ordinal, payload_json, created_at)
            SELECT ?, source_turn, ordinal, payload_json, created_at
            FROM analyst_archive_items WHERE session_id = ?
            """,
            (int(dst), int(src)),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO analyst_archive_decisions
                (decided_on_session, source_session_id, source_turn, ordinal, status, decided_turn)
            SELECT ?, ?, source_turn, ordinal, status, decided_turn
            FROM analyst_archive_decisions
            WHERE decided_on_session = ? AND source_session_id = ?
            """,
            (int(dst), int(dst), int(src), int(src)),
        )
    purge_session_memory_after_turn(int(dst), int(max_turn))
