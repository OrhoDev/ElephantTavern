"""Session save/load/list/delete — durable play documents."""

from __future__ import annotations

import copy
import json
import os
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from engine.paths import data_root
from engine.session_store import (
    add_narration_feedback,
    coerce_session_world_slug,
    delete_legacy_json_file,
    delete_session as db_delete_session,
    list_sessions_meta,
    load_legacy_json_file,
    load_session as db_load_session,
    load_session_metadata,
    persist_session,
)

BASE = data_root()
SAVES_DIR = BASE / "saves"
SAVES_DIR.mkdir(parents=True, exist_ok=True)

def _generate_session_id(world, scene, label=None):
    from datetime import datetime
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    if label:
        safe_label = "".join(c if c.isalnum() or c in "_ -" else "" for c in label).strip().replace(" ", "_")[:30]
        return f"{world}_{safe_label}_{ts}"
    safe_scene = "".join(c if c.isalnum() or c in "_ -" else "" for c in scene).strip().replace(" ", "_")[:20]
    return f"{world}_{safe_scene}_{ts}"

_SAVE_DROP_KEYS = frozenset({
    "state_manager",
    "system",
    "_fast_path",
    "_dpr_mode",
    "_parsed_intent",
    "_prompt_build_ms",
    "_nce_forced_entry_ids",
    "_turn_witnesses",
    "_feedback_snapshot",
    "_budget_suppress_inactive_memos",
    "_waterfall_error",
    "_waterfall_realloc_error",
    "_force_narration_few_shot",
    "_narration_brevity_reprime",
    "_rehydrate_world",
})


def _context_for_persistence(context) -> dict:
    """Session JSON: simulation state plus ``_pending_turn``, without prompt dumps."""
    if not isinstance(context, dict):
        return {}
    out = {}
    for key, value in context.items():
        if key in _SAVE_DROP_KEYS:
            continue
        if key.startswith("_last_"):
            continue
        out[key] = value
    return out


def save_session(context, session_id=None, label=None, turn_log=None):
    from datetime import datetime
    
    sm = context.get("state_manager") if isinstance(context, dict) else None
    sm_world = ""
    if sm is not None and hasattr(sm, "world_name"):
        wn = getattr(sm, "world_name", None)
        if isinstance(wn, str) and wn.strip():
            sm_world = wn.strip()

    if not session_id:
        world_for_id = coerce_session_world_slug(sm_world, context=context)
        if not world_for_id or world_for_id.lower() == "unknown":
            world_for_id = str((context or {}).get("sandbox_world_id") or "session").strip() or "session"
        session_id = _generate_session_id(
            world_for_id,
            context.get("scene", "untitled") if isinstance(context, dict) else "untitled",
            label
        )

    save_data = _context_for_persistence(context)
    world_name = coerce_session_world_slug(sm_world, context=context, session_id=str(session_id))
    saved_world = str(save_data.get("world") or "").strip()
    if not saved_world or saved_world.lower() == "unknown":
        save_data["world"] = world_name

    meta = {
        "session_id": session_id,
        "world": world_name,
        "scene": context.get("scene", ""),
        "user_character": context.get("user_character", ""),
        "user_character_label": str(context.get("user_character_label") or "").strip(),
        "turn_count": context.get("turn_count", 0),
        "label": label or context.get("scene", "Untitled"),
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
        "mode": context.get("mode", "api"),
    }
    for key in (
        "chat_mode",
        "target_character_id",
        "target_character_name",
        "target_world_id",
        "sandbox_world_id",
        "source_world_id",
        "memory_mode",
        "parent_session_id",
        "fork_turn_number",
        "branch_point_turn",
        "is_branch",
        "memory_self_contained",
        "demo",
    ):
        val = context.get(key)
        if val is not None and val != "":
            meta[key] = val
    mem_eid = context.get("memory_event_id")
    if mem_eid is not None:
        meta["memory_event_id"] = mem_eid

    session = {
        "metadata": meta,
        "context": save_data,
        "turn_log": turn_log or []
    }

    old = load_session_metadata(session_id) if session_id else None
    if old is None:
        legacy = load_legacy_json_file(session_id) if session_id else None
        old = (legacy or {}).get("metadata")
    if old and old.get("created_at"):
        session["metadata"]["created_at"] = old["created_at"]

    persist_session(session)
    return session_id


def load_session(session_id):
    data = db_load_session(session_id)
    if data is not None:
        return data
    return load_legacy_json_file(session_id)


def list_sessions():
    """Merge SQLite sessions with any legacy JSON not yet imported (import runs on API startup)."""
    by_id = {}
    for meta in list_sessions_meta():
        sid = meta.get("session_id")
        if sid:
            by_id[sid] = meta
    for fp in sorted(SAVES_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            with open(fp, "r", encoding="utf-8") as f:
                data = json.load(f)
            sid = (data.get("metadata") or {}).get("session_id")
            if not sid or sid in by_id:
                continue
            meta = data.get("metadata", {})
            from engine.turn_numbering import count_story_turns

            meta["turn_log_count"] = count_story_turns(data.get("turn_log", []))
            meta.setdefault("session_id", sid)
            meta["world"] = coerce_session_world_slug(
                meta.get("world"),
                context=data.get("context") or {},
                session_id=sid,
            )
            by_id[sid] = meta
        except Exception:
            continue
    return sorted(
        by_id.values(),
        key=lambda m: m.get("updated_at") or m.get("created_at") or "",
        reverse=True,
    )


def delete_session(session_id):
    had_json = (SAVES_DIR / f"{session_id}.json").is_file()
    ok = db_delete_session(session_id)
    delete_legacy_json_file(session_id)
    return ok or had_json


_SESSION_LABEL_MAX = 200


def patch_session_metadata(session_id: str, *, label: Optional[str]) -> bool:
    """Update stored session metadata (e.g. display label) without an active GAME_SESSION."""
    import engine.context as ctx_mod

    sid = str(session_id or "").strip()
    if not sid:
        return False
    data = ctx_mod.load_session(sid)
    if not data:
        return False
    meta = dict(data.get("metadata") or {})
    meta.setdefault("session_id", sid)
    t = str(label).strip()
    if t:
        meta["label"] = t[:_SESSION_LABEL_MAX]
    else:
        meta.pop("label", None)
    ctx = data.get("context")
    tl = data.get("turn_log")
    ctx_mod.persist_session(
        {
            "metadata": meta,
            "context": ctx if isinstance(ctx, dict) else {},
            "turn_log": tl if isinstance(tl, list) else [],
        },
        bump_updated_at=False,
    )
    return True


def _is_export_secret_key(key: str) -> bool:
    folded = str(key or "").casefold()
    return folded == "pairing_secret" or "api_key" in folded


def _strip_export_secrets(node) -> None:
    """Drop session API keys from an export tree. The save on disk is unchanged."""
    if isinstance(node, dict):
        for key in [k for k in node if _is_export_secret_key(str(k))]:
            node.pop(key, None)
        for value in node.values():
            _strip_export_secrets(value)
    elif isinstance(node, list):
        for item in node:
            _strip_export_secrets(item)


def export_session(session_id):
    """Package a saved session plus canonical memory graph for download/export."""
    data = load_session(session_id)
    if not data:
        return None
    data = copy.deepcopy(data)
    ctx = data.get("context") if isinstance(data.get("context"), dict) else {}
    from engine.memory.transfer import dump_session_memory_graph

    graph = dump_session_memory_graph(ctx)
    data["memory_graph"] = graph
    data["export_info"] = {
        "exported_at": datetime.now().isoformat(),
        "engine": "ElephantTavern",
        "format_version": "1.2",
        "storage": "sqlite",
        "has_memory_graph": True,
    }
    _strip_export_secrets(data)
    return data


def _store_key(path: Any) -> str:
    text = str(path or "")
    if text.startswith("file:") or text == ":memory:":
        return text
    try:
        return os.path.normcase(os.path.abspath(text))
    except (OSError, ValueError):
        return os.path.normcase(text)


def _qual(schema: str, table: str) -> str:
    return f"{schema}.{table}" if schema else table


def _prepare_import_schemas() -> None:
    """Commit schema on its own connection so the import transaction does not."""
    from engine.memory.schema import ensure_schema
    from engine.session_store import _connect, _ensure_schema

    ensure_schema()
    conn = _connect()
    try:
        _ensure_schema(conn)
    finally:
        conn.close()


def _hydrate_agendas(context: dict, conn) -> None:
    from engine.agenda_manager import hydrate_session_agendas
    from engine.memory.identity import ensure_memory_event_id, world_id_from_context

    conn.execute("SAVEPOINT import_agendas")
    try:
        hydrate_session_agendas(
            ensure_memory_event_id(context),
            world_id_from_context(context),
            conn=conn,
        )
        conn.execute("RELEASE SAVEPOINT import_agendas")
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT import_agendas")
        conn.execute("RELEASE SAVEPOINT import_agendas")


def _seed_episodic_turns(context: dict, turn_log, conn) -> int:
    """Lane B turn rows on ``conn``. A bad turn is skipped; nothing commits here."""
    if not isinstance(context, dict):
        return 0
    systems = context.get("systems") or {}
    if systems.get("memory") is False:
        return 0

    from engine.context.roster_labels import user_character_label_for_prompt
    from engine.context.session_lifecycle import (
        _episodic_turn_content_complete,
        _narration_from_turn_entry,
    )
    from engine.memory.events import _delete_turn_episodic_rows, log_event
    from engine.memory.policy import enable_event_sourced_mode
    from engine.memory_store import resolve_memory_event_id
    from engine.message_format import format_episodic_turn_content
    from engine.witness_utils import witnesses_from_context

    enable_event_sourced_mode(context)
    mem_sid_int = resolve_memory_event_id(context)
    if not mem_sid_int:
        return 0
    witnesses = witnesses_from_context(context)
    player = user_character_label_for_prompt(context)
    written = 0
    for entry in turn_log or []:
        if not isinstance(entry, dict):
            continue
        try:
            turn_no = int(entry.get("turn") or 0)
        except (TypeError, ValueError):
            turn_no = 0
        if turn_no <= 0:
            continue
        user = str(entry.get("user_input") or "").strip()
        narr = _narration_from_turn_entry(entry)
        if not _episodic_turn_content_complete(user, narr):
            continue
        content = format_episodic_turn_content(player, user, narr)
        conn.execute("SAVEPOINT import_seed_turn")
        try:
            _delete_turn_episodic_rows(conn, mem_sid_int, turn_no)
            log_event(
                mem_sid_int,
                turn_no,
                "turn",
                content,
                witnesses=witnesses,
                conn=conn,
                context=context,
            )
            conn.execute("RELEASE SAVEPOINT import_seed_turn")
        except Exception:
            conn.execute("ROLLBACK TO SAVEPOINT import_seed_turn")
            conn.execute("RELEASE SAVEPOINT import_seed_turn")
            continue
        written += 1
    return written


def _write_session_document(conn, session_pkg: Dict[str, Any], *, schema: str = "") -> None:
    """Upsert the save document and its turn index on ``conn`` without committing."""
    from engine.session_store import _extract_narration_from_turn_entry

    meta = dict(session_pkg.get("metadata") or {})
    session_id = meta.get("session_id")
    if not session_id:
        raise ValueError("metadata.session_id required")
    ctx = session_pkg.get("context") or {}
    turn_log = session_pkg.get("turn_log") or []
    save_sessions = _qual(schema, "save_sessions")
    sessions = _qual(schema, "sessions")
    session_turns = _qual(schema, "session_turns")
    turns_fts = _qual(schema, "turns_fts")

    now = datetime.now().isoformat()
    created_at = meta.get("created_at") or now
    row = conn.execute(
        f"SELECT created_at, world, updated_at FROM {save_sessions} WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    sql_world = str(row["world"] or "").strip() if row else ""
    if row:
        created_at = row["created_at"]
    world = coerce_session_world_slug(
        meta.get("world"),
        context=ctx if isinstance(ctx, dict) else {},
        sql_world=sql_world or None,
        session_id=str(session_id),
    )
    meta["world"] = world
    parent_session_id = meta.get("parent_session_id")
    fork_turn_number = meta.get("branch_point_turn")
    if fork_turn_number is None:
        fork_turn_number = meta.get("fork_turn_number")
    max_no = int(
        conn.execute(
            f"SELECT COALESCE(MAX(turn_no), 0) FROM {session_turns} WHERE session_id = ?",
            (session_id,),
        ).fetchone()[0]
    )
    conn.execute(
        f"""
        INSERT INTO {save_sessions} (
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
            now,
            created_at,
            parent_session_id,
            fork_turn_number,
        ),
    )
    conn.execute(
        f"""
        INSERT INTO {sessions} (
            session_id, world, context_json, turn_log_json, metadata_json,
            updated_at, created_at, parent_session_id, fork_turn_number
        )
        VALUES (?, ?, '{{}}', '[]', '{{}}', ?, ?, ?, ?)
        ON CONFLICT(session_id) DO UPDATE SET
            world = excluded.world,
            context_json = '{{}}',
            turn_log_json = '[]',
            metadata_json = '{{}}',
            updated_at = excluded.updated_at,
            parent_session_id = excluded.parent_session_id,
            fork_turn_number = excluded.fork_turn_number
        """,
        (
            session_id,
            world,
            now,
            created_at,
            parent_session_id,
            fork_turn_number,
        ),
    )
    for entry in turn_log:
        if not isinstance(entry, dict):
            continue
        tno = int(entry.get("turn") or 0)
        if tno <= max_no:
            continue
        ui = (entry.get("user_input") or "").strip()
        nar = _extract_narration_from_turn_entry(entry)
        ts = entry.get("timestamp") or now
        conn.execute(
            f"""
            INSERT OR IGNORE INTO {session_turns} (
                session_id, turn_no, user_input, narration_text, created_at
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, tno, ui, nar, ts),
        )
        body = f"{ui}\n{nar}".strip()
        if body:
            conn.execute(
                f"INSERT INTO {turns_fts} (session_id, turn_no, body) VALUES (?, ?, ?)",
                (session_id, tno, body),
            )


def _commit_imported_session(
    payload: Dict[str, Any],
    graph: Any,
    *,
    overwrite: bool,
    mem_ref: Optional[str],
) -> bool:
    """Land the save document and its memory graph in one commit, or neither."""
    from engine.memory.identity import normalize_memory_event_id
    from engine.memory.schema import _connect, memory_transaction, resolve_db_path
    from engine.memory.transfer import (
        apply_session_memory_graph,
        clear_session_memory_on_conn,
        memory_graph_has_turn_events,
    )
    from engine.memory_store import ensure_memory_event_id
    from engine.session_store import DB_PATH

    ctx = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    payload["context"] = ctx
    _prepare_import_schemas()
    session_schema = ""
    if _store_key(resolve_db_path()) != _store_key(DB_PATH):
        session_schema = "sess"
    conn = _connect()
    attached = False
    try:
        if session_schema:
            conn.execute("ATTACH DATABASE ? AS sess", (str(DB_PATH),))
            attached = True
        with memory_transaction(conn):
            if overwrite:
                target = int(ensure_memory_event_id(ctx))
                ids = {target}
                if mem_ref:
                    ids.add(int(normalize_memory_event_id(mem_ref)))
                for sid in ids:
                    clear_session_memory_on_conn(conn, sid)
                session_id = str((payload.get("metadata") or {}).get("session_id") or "")
                conn.execute(
                    f"DELETE FROM {_qual(session_schema, 'session_turns')} WHERE session_id = ?",
                    (session_id,),
                )
                conn.execute(
                    f"DELETE FROM {_qual(session_schema, 'turns_fts')} WHERE session_id = ?",
                    (session_id,),
                )
            _hydrate_agendas(ctx, conn)
            has_graph_rows = isinstance(graph, dict) and bool(
                graph.get("events")
                or graph.get("attributes")
                or graph.get("relations")
                or graph.get("checkpoints")
            )
            if has_graph_rows:
                apply_session_memory_graph(ctx, graph, conn=conn)
                memory_imported = True
                if not memory_graph_has_turn_events(graph):
                    _seed_episodic_turns(ctx, payload.get("turn_log"), conn)
            else:
                memory_imported = _seed_episodic_turns(ctx, payload.get("turn_log"), conn) > 0
            payload["context"] = ctx
            _write_session_document(conn, payload, schema=session_schema)
    finally:
        try:
            if attached:
                conn.execute("DETACH DATABASE sess")
        finally:
            conn.close()
    return memory_imported


def _copy_import_sandbox(world_id: str) -> str:
    """An imported Character DM must not write lore into the original's world."""
    from engine.dm_sandbox import copy_dm_sandbox, is_dm_sandbox_world

    if not is_dm_sandbox_world(world_id):
        return ""
    try:
        return copy_dm_sandbox(world_id)
    except FileNotFoundError:
        return ""  # Exported on another computer; there is nothing here to share.


def import_session(session_data, *, overwrite: bool = False) -> Dict[str, Any]:
    """Import a previously exported session. Always mints new ids unless overwrite=True.

    The save document and the memory graph commit together. A failure leaves the
    previous save and the database as they were.
    """
    if not isinstance(session_data, dict):
        raise ValueError("Invalid session payload.")
    payload = copy.deepcopy(session_data)
    graph = payload.pop("memory_graph", None)
    payload.pop("export_info", None)
    meta = dict(payload.get("metadata") or {})
    ctx = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    incoming_id = str(meta.get("session_id") or "").strip()
    mem_ref = None
    from engine.memory.policy import enable_event_sourced_mode
    from engine.memory.session_copy import (
        carry_identity_into_turn_log,
        rename_entity_world,
        rename_session_refs,
    )
    from engine.memory_store import ensure_memory_event_id, normalize_memory_event_id

    exported_ref = str(ctx.get("memory_session_id") or incoming_id).strip()
    exported_event_id = normalize_memory_event_id(exported_ref, ctx) if exported_ref else 0

    if overwrite:
        if not incoming_id:
            raise ValueError("overwrite requires metadata.session_id.")
        existing = load_session(incoming_id)
        if not existing:
            raise ValueError("Session not found.")
        session_id = incoming_id
        old_ctx = existing.get("context") if isinstance(existing.get("context"), dict) else {}
        mem_ref = str(old_ctx.get("memory_session_id") or session_id).strip()
        if old_ctx.get("memory_session_id"):
            ctx["memory_session_id"] = old_ctx["memory_session_id"]
        if old_ctx.get("memory_event_id") is not None:
            ctx["memory_event_id"] = old_ctx["memory_event_id"]
    else:
        session_id = f"imported_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
        ctx["memory_session_id"] = str(uuid.uuid4())
        ctx.pop("memory_event_id", None)
        for key in (
            "parent_session_id",
            "fork_turn_number",
            "branch_point_turn",
            "is_branch",
            "memory_self_contained",
        ):
            ctx.pop(key, None)
            meta.pop(key, None)
        old_sandbox = str(ctx.get("sandbox_world_id") or meta.get("sandbox_world_id") or "").strip()
        new_sandbox = _copy_import_sandbox(old_sandbox)
        if new_sandbox:
            ctx["sandbox_world_id"] = meta["sandbox_world_id"] = new_sandbox
            for doc in (ctx, meta):
                if str(doc.get("world") or "").strip().lower() == old_sandbox.lower():
                    doc["world"] = new_sandbox
            rename_entity_world(graph, old_sandbox, new_sandbox)

    enable_event_sourced_mode(ctx)
    event_id = ensure_memory_event_id(ctx)
    ctx["session_id"] = session_id
    meta["session_id"] = session_id
    meta["memory_event_id"] = event_id
    # The export names its own memory in item cards and in every turn snapshot.
    ctx = rename_session_refs(ctx, exported_event_id, event_id)
    graph = rename_session_refs(graph, exported_event_id, event_id)
    turn_log = rename_session_refs(payload.get("turn_log"), exported_event_id, event_id)
    carry_identity_into_turn_log(ctx, turn_log)
    payload["metadata"] = meta
    payload["context"] = ctx
    payload["turn_log"] = turn_log
    memory_imported = _commit_imported_session(
        payload,
        graph,
        overwrite=overwrite,
        mem_ref=mem_ref,
    )
    return {"session_id": session_id, "memory_imported": bool(memory_imported)}


def record_narration_feedback(
    world: str,
    sentiment: str,
    user_input: str,
    narration: str,
    note: str = "",
    session_id: Optional[str] = None,
    turn_no: Optional[int] = None,
) -> int:
    """Persist /good or /bad. Empty session_id is a world default (not model training)."""
    return add_narration_feedback(
        world,
        sentiment,
        user_input,
        narration,
        note,
        session_id=session_id,
        turn_no=turn_no,
    )


def clear_narration_feedback_for_turn(
    world: str,
    *,
    session_id: Optional[str] = None,
    turn_no: Optional[int] = None,
    sentiment: Optional[str] = None,
    world_defaults: bool = False,
) -> int:
    """Remove /good|/bad rows for a turn (undo)."""
    from engine.session_store import delete_narration_feedback_for_turn

    return delete_narration_feedback_for_turn(
        world,
        session_id=session_id,
        turn_no=turn_no,
        sentiment=sentiment,
        world_defaults=world_defaults,
    )


def _authored_place(record: Any) -> str:
    """Card home/work/location for an off-cast roster member."""
    if not isinstance(record, dict):
        return ""
    loc = record.get("location")
    if isinstance(loc, dict):
        current = str(loc.get("current") or "").strip()
        if current:
            return current
    elif isinstance(loc, str) and loc.strip():
        return loc.strip()
    for key in ("work_location", "home_location"):
        val = str(record.get(key) or "").strip()
        if val:
            return val
    return ""


def seed_session_roster_locations(context: Dict[str, Any], *, keep_recorded: bool = False) -> int:
    """
    Write turn-0 ``location.current`` for every roster character into this session only.
    Prevents stale locations from prior saves leaking into a new play session.

    Starting cast receive the session scene (unless they already have a place).
    Off-cast world-roster members receive their authored home/work/location so
    off-screen systems can see where they are before they join the scene.
    ``keep_recorded`` is for a move during the story: people elsewhere stay where
    the story last put them, and only those without a place get their authored one.
    """
    scene = str(context.get("scene") or "").strip()
    if not scene:
        return 0

    from engine.memory_store import (
        bulk_set_attributes,
        create_entity,
        ensure_memory_event_id,
        get_entity_ids_by_names,
        world_id_from_context,
    )

    session_event_id = ensure_memory_event_id(context)
    turn = int(context.get("turn_count") or 0)
    names: List[str] = []
    place_by_name: Dict[str, str] = {}
    for row in context.get("characters") or []:
        if isinstance(row, dict):
            nm = str(row.get("name") or "").strip()
            if nm:
                names.append(nm)
                place_by_name[nm] = scene

    for row in context.get("characters") or []:
        if not isinstance(row, dict):
            continue
        loc = row.get("location")
        if isinstance(loc, dict):
            if str(loc.get("current") or "").strip():
                continue
            loc["current"] = scene
            continue
        if isinstance(loc, str) and loc.strip():
            continue
        row["location"] = {"current": scene}

    sm = context.get("state_manager")
    roster = getattr(sm, "characters", None) if sm is not None else None
    if isinstance(roster, dict):
        active = {nm.casefold() for nm in names}
        if keep_recorded:
            from engine.location import build_roster_location_map

            active |= {nm.casefold() for nm in build_roster_location_map(sm, context)}
        for cid, data in roster.items():
            if not isinstance(data, dict):
                continue
            nm = str(data.get("name") or cid or "").strip()
            if not nm or nm.casefold() in active:
                continue
            authored = _authored_place(data)
            if not authored:
                continue
            names.append(nm)
            place_by_name[nm] = authored
            active.add(nm.casefold())

    if not names:
        return 0

    try:
        world_id = world_id_from_context(context)
    except ValueError:
        return 0

    name_to_eid = get_entity_ids_by_names(names, world_id=world_id)
    for nm in names:
        if nm in name_to_eid:
            continue
        name_to_eid[nm] = create_entity(nm, "character", world_id=world_id)
    if not name_to_eid:
        return 0

    changes = [
        {
            "entity_id": name_to_eid[nm],
            "key": "location.current",
            "value": place_by_name.get(nm) or scene,
            "value_type": "text",
            "source": "system",
            "session_id": session_event_id,
            "turn_number": turn,
        }
        for nm in names
        if nm in name_to_eid
    ]
    bulk_set_attributes(changes)
    return len(changes)
