"""Session save/load/list/delete — durable play documents."""

from __future__ import annotations

import copy
import json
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

    old = db_load_session(session_id) if session_id else None
    if not old:
        old = load_legacy_json_file(session_id) if session_id else None
    if old and (old.get("metadata") or {}).get("created_at"):
        session["metadata"]["created_at"] = old["metadata"]["created_at"]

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


def export_session(session_id):
    """Package a saved session plus canonical memory graph for download/export."""
    data = load_session(session_id)
    if not data:
        return None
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
    return data


def import_session(session_data, *, overwrite: bool = False) -> Dict[str, Any]:
    """Import a previously exported session. Always mints new ids unless overwrite=True."""
    if not isinstance(session_data, dict):
        raise ValueError("Invalid session payload.")
    payload = copy.deepcopy(session_data)
    graph = payload.pop("memory_graph", None)
    payload.pop("export_info", None)
    meta = dict(payload.get("metadata") or {})
    ctx = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    incoming_id = str(meta.get("session_id") or "").strip()

    if overwrite:
        if not incoming_id:
            raise ValueError("overwrite requires metadata.session_id.")
        existing = load_session(incoming_id)
        if not existing:
            raise ValueError("Session not found.")
        session_id = incoming_id
        old_ctx = existing.get("context") if isinstance(existing.get("context"), dict) else {}
        mem_ref = str(old_ctx.get("memory_session_id") or session_id).strip()
        from engine.memory_store import delete_session_memory
        from engine.session_store import replace_session_turn_index

        delete_session_memory(mem_ref)
        replace_session_turn_index(session_id, [])
        if old_ctx.get("memory_session_id"):
            ctx["memory_session_id"] = old_ctx["memory_session_id"]
        if old_ctx.get("memory_event_id") is not None:
            ctx["memory_event_id"] = old_ctx["memory_event_id"]
    else:
        session_id = f"imported_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
        ctx["memory_session_id"] = str(uuid.uuid4())
        ctx.pop("memory_event_id", None)
        for key in ("parent_session_id", "fork_turn_number", "branch_point_turn", "is_branch"):
            ctx.pop(key, None)
            meta.pop(key, None)

    meta["session_id"] = session_id
    payload["metadata"] = meta
    payload["context"] = ctx

    from engine.context.session_lifecycle import maybe_seed_episodic_turns_from_turn_log
    from engine.memory.policy import enable_event_sourced_mode
    from engine.memory.transfer import apply_session_memory_graph, memory_graph_has_turn_events
    from engine.memory_store import ensure_memory_event_id

    enable_event_sourced_mode(ctx)
    ensure_memory_event_id(ctx)
    from engine.agenda_manager import hydrate_agendas_for_context

    hydrate_agendas_for_context(ctx)
    payload["context"] = ctx
    persist_session(payload)

    memory_imported = False
    has_graph_rows = isinstance(graph, dict) and bool(
        graph.get("events")
        or graph.get("attributes")
        or graph.get("relations")
        or graph.get("checkpoints")
    )
    if has_graph_rows:
        apply_session_memory_graph(ctx, graph)
        memory_imported = True
        if not memory_graph_has_turn_events(graph):
            maybe_seed_episodic_turns_from_turn_log(ctx, payload.get("turn_log"), graph)
    else:
        seeded = maybe_seed_episodic_turns_from_turn_log(ctx, payload.get("turn_log"), graph)
        memory_imported = seeded > 0

    persist_session(payload, bump_updated_at=False)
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


def seed_session_roster_locations(context: Dict[str, Any]) -> int:
    """
    Write turn-0 ``location.current`` for every roster character into this session only.
    Prevents stale locations from prior saves leaking into a new play session.

    Creates missing character entities so starting cast members (not only characters
    that already exist in memory) all receive the session scene as their place.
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
    for row in context.get("characters") or []:
        if isinstance(row, dict):
            nm = str(row.get("name") or "").strip()
            if nm:
                names.append(nm)
    if not names:
        return 0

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
            "entity_id": eid,
            "key": "location.current",
            "value": scene,
            "value_type": "text",
            "source": "system",
            "session_id": session_event_id,
            "turn_number": turn,
        }
        for eid in name_to_eid.values()
    ]
    bulk_set_attributes(changes)
    return len(changes)
