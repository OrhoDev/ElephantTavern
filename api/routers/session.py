from __future__ import annotations

import copy
import uuid
from datetime import datetime
from functools import wraps
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from api.init_runtime import _play_world_id, sanitize_characters_for_client, slice_turn_log_before_turn
from api.localhost_guard import require_localhost
from api.play_runtime import (
    _autosave_game_session_turn_log,
    _sanitize_turn_log_for_persistence,
    abandon_pending_extract,
    hud_context_for_session_live,
    persist_failures_for,
    write_mechanical_command_checkpoint,
)
from api.deferred_analyst import resume_pending_extract
from api.routers.session_init import InitRequest, run_init_game
from api.routers.session_load import (
    ImportRequest,
    LoadRequest,
    MigrateEventSourcedBody,
    SaveRequest,
    SessionPatchBody,
    TurnSliceRequest,
    _load_game_unlocked,
)
from api.routers.session_prefs import (
    SessionPlayPrefsBody,
    SessionUIPrefsBody,
    _apply_play_prefs_patch,
    _play_prefs_from_context,
    _scene_display,
)
from api.routers.session_timeline import (
    TimelineTurnBody,
    _timeline_apply_to_active,
    anchor_slot_context,
    merge_snapshot_into_context,
)
from api.state import (
    GAME_SESSION,
    SessionBusyError,
    acquire_session_mutation,
    analyst_pending_for_live,
    bump_analyst_generation,
    copy_turn_runtime,
    deepcopy_context,
    refresh_pins_frozen_on_context,
    release_session_mutation,
    session_mutation,
    set_game_session_context,
    sync_ui_prefs_into_context,
)
from engine.context import (
    _generate_session_id,
    delete_session,
    export_session,
    import_session,
    list_sessions,
    load_session,
    patch_session_metadata,
    save_session,
)
from engine.session_store import (
    coerce_session_world_slug,
    replace_session_turn_index,
)
from engine.timeline_ops import (
    branch_label,
    find_anchor_entry,
    landing_turn,
    truncate_turn_log,
    validate_rewind_target,
)
router = APIRouter(tags=["session"])


def _http_session_lock(operation: str, *, moves_session: bool = True):
    """Exclusive GAME_SESSION access; 409 when a turn or timeline op is in flight.

    Moving the session stops the analyst reading for the old position, then reads
    the turn the session landed on if nobody ever finished it.
    """

    def deco(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            try:
                acquire_session_mutation(operation)
            except SessionBusyError as ex:
                raise HTTPException(status_code=409, detail=str(ex)) from ex
            try:
                result = fn(*args, **kwargs)
                if moves_session:
                    bump_analyst_generation()
                    resume_pending_extract()
                return result
            finally:
                release_session_mutation()

        return wrapped

    return deco


def _time_skip_summary_line(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    label = str(payload.get("label") or "").strip()
    weekday = str(payload.get("weekday") or "").strip()
    if label and (weekday or "," in label):
        return f"Time skipped to {label}."
    if label:
        return f"Time skip: {label}"
    try:
        mins = int(payload.get("minutes_passed") or 0)
    except (TypeError, ValueError):
        mins = 0
    if mins <= 0:
        return ""
    if mins >= 24 * 60 and mins % (24 * 60) == 0:
        days = mins // (24 * 60)
        return f"Time skip: {days} day(s)"
    if mins >= 60 and mins % 60 == 0:
        return f"Time skip: {mins // 60} hour(s)"
    return f"Time skip: {mins} min"


def analyst_live_summary(analyst_pipeline: Any, diagnostics: Any = None) -> Dict[str, Any]:
    if not isinstance(analyst_pipeline, dict):
        analyst_pipeline = {}
    status = str(analyst_pipeline.get("status") or "").strip()
    deferred = bool(
        analyst_pipeline.get("deferred")
        or analyst_pipeline.get("reason") == "queued_background"
    )
    if deferred and status not in ("success", "skipped"):
        status = status or "pending"
    lines: List[str] = []
    for ext in analyst_pipeline.get("extractions") or []:
        if not isinstance(ext, dict) or not ext.get("committed"):
            continue
        et = str(ext.get("type") or "")
        if et == "vitals_delta":
            ent = ext.get("entity") or "?"
            kinds = ext.get("applied_kinds") or []
            if kinds:
                lines.append(f"{ent}: {', '.join(str(k) for k in kinds)}")
        elif et == "attribute":
            lines.append(f"{ext.get('entity', '?')}: {ext.get('attribute', 'state')}")
        elif et == "relation":
            lines.append(f"{ext.get('subject', '?')} → {ext.get('object', '?')}")
        elif et == "milestone":
            content = str(ext.get("content") or "").strip()
            if content:
                lines.append(content[:120])
        elif et == "lore_invalidate":
            muted = ext.get("muted_entry_ids") or []
            if muted:
                lines.append(f"Lore retired ({len(muted)} entries)")
        elif et == "combat_state":
            on = "on" if ext.get("combat_active") else "off"
            lines.append(f"Combat {on}")
        elif et == "time_skip":
            skip_line = _time_skip_summary_line(ext)
            if skip_line:
                lines.append(skip_line)
    merged = bool(
        analyst_pipeline.get("deferred_state_merged")
        or (isinstance(diagnostics, dict) and diagnostics.get("deferred_state_merged"))
    )
    if not lines and isinstance(diagnostics, dict):
        skip_line = _time_skip_summary_line(diagnostics.get("explicit_time_skip"))
        if skip_line:
            lines.append(skip_line)
    return {
        "status": status or "none",
        "deferred": deferred,
        "summary_lines": lines[:8],
        "deferred_state_merged": merged,
        "pending": deferred and status not in ("success", "skipped"),
    }


def _live_ledger(ctx: Dict[str, Any], *, pending: bool) -> Dict[str, Any]:
    try:
        from engine.ledger_view import project_play_ledger

        ledger = project_play_ledger(ctx)
    except Exception:
        ledger = {"frozen": False, "pending": False, "cards": [], "relations": [], "knowledge": [], "secrets": []}
    ledger["pending"] = bool(pending) or bool(ledger.get("pending"))
    return ledger


def _live_pins(ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    from engine.pins import normalize_pins

    return normalize_pins(ctx.get("important"))


def _live_systems(ctx: Dict[str, Any], diagnostics: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        from engine.systems_view import project_play_systems

        return project_play_systems(ctx, diagnostics)
    except Exception:
        return {}


@router.get("/session/live")
def session_live() -> Dict[str, Any]:
    """Live session slice for UI sync after deferred analyst completes."""
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    ctx = GAME_SESSION["context"]
    refresh_pins_frozen_on_context(ctx)
    turn_log = GAME_SESSION.get("turn_log") or []
    hud_ctx = hud_context_for_session_live(ctx, turn_log)
    analyst_pipeline: Dict[str, Any] = {}
    turn_diagnostics: Dict[str, Any] = {}
    idx = 0
    if turn_log:
        latest = turn_log[-1]
        drafts = latest.get("drafts")
        try:
            idx = int(latest.get("active_draft_index") or 0)
        except (TypeError, ValueError):
            idx = 0
        if isinstance(drafts, list) and drafts and 0 <= idx < len(drafts):
            turn_diagnostics = dict((drafts[idx] or {}).get("diagnostics") or {})
        else:
            turn_diagnostics = dict(latest.get("diagnostics") or {})
        analyst_pipeline = dict(turn_diagnostics.get("analyst_pipeline") or {})
    analyst_info = analyst_live_summary(analyst_pipeline, diagnostics=turn_diagnostics)
    worker_busy = analyst_pending_for_live()
    play_world = _play_world_id(ctx)
    try:
        from engine.resource_bars import sync_resource_bars_into_context

        sync_resource_bars_into_context(ctx)
    except Exception:
        pass
    client_chars = sanitize_characters_for_client(
        ctx.get("characters") or [],
        play_world,
        user_character=str(ctx.get("user_character") or ""),
        persona_id=str(ctx.get("persona_id") or ""),
        memory_isolated=bool(ctx.get("memory_isolated")),
        play_context=ctx,
    )
    live_config = {}
    live_event_log = ctx.get("event_log")
    if not isinstance(live_event_log, list):
        live_event_log = []
    sm = ctx.get("state_manager")
    cfg = getattr(sm, "config", None) if sm is not None else None
    if isinstance(cfg, dict):
        live_config = cfg
    else:
        try:
            from engine.studio.world_authoring import load_config

            if play_world:
                live_config = load_config(play_world) or {}
        except Exception:
            live_config = {}
    return {
        "characters": client_chars,
        "config": live_config,
        "scene": str(hud_ctx.get("scene") or ""),
        "scene_display": _scene_display(hud_ctx),
        "global_inventory": ctx.get("global_inventory") or [],
        "chrono": ctx.get("chrono") or {},
        "world_state": ctx.get("world_state") or "",
        "ledger": _live_ledger(ctx, pending=bool(worker_busy)),
        "systems_live": _live_systems(ctx, turn_diagnostics),
        "important": _live_pins(ctx),
        "turn_count": int(ctx.get("turn_count") or 0),
        "event_log": live_event_log,
        "session_id": GAME_SESSION.get("session_id"),
        "play_profile": ctx.get("play_profile") or "adaptive",
        "analyst": analyst_info,
        "turn_diagnostics": {
            "memory_retrieval": turn_diagnostics.get("memory_retrieval"),
            "recall": turn_diagnostics.get("recall"),
            "retrieval": turn_diagnostics.get("retrieval"),
            "waterfall": turn_diagnostics.get("waterfall"),
            "nce": turn_diagnostics.get("nce"),
            "nce_intent_prefetch": turn_diagnostics.get("nce_intent_prefetch"),
            "referenced_entities": turn_diagnostics.get("referenced_entities"),
            "prompt_blocks": turn_diagnostics.get("prompt_blocks"),
            "analyst_pipeline": analyst_pipeline,
            "turn_rail": turn_diagnostics.get("turn_rail"),
            "deferred_state_merged": turn_diagnostics.get("deferred_state_merged"),
            "explicit_time_skip": turn_diagnostics.get("explicit_time_skip"),
            "encounter": turn_diagnostics.get("encounter"),
            "location_resolve": turn_diagnostics.get("location_resolve"),
            "explicit_location_move": turn_diagnostics.get("explicit_location_move"),
            "scene_move": turn_diagnostics.get("scene_move"),
            "soft_travel_finalize": turn_diagnostics.get("soft_travel_finalize"),
            "soft_travel_request_path": turn_diagnostics.get("soft_travel_request_path"),
            "narrator_scene_update": turn_diagnostics.get("narrator_scene_update"),
            "dpr": turn_diagnostics.get("dpr"),
            "analyst_material": turn_diagnostics.get("analyst_material"),
            "analyst_skip": turn_diagnostics.get("analyst_skip"),
            "social_take": turn_diagnostics.get("social_take"),
            "social_stage": turn_diagnostics.get("social_stage"),
            "npc_technique_rejections": turn_diagnostics.get("npc_technique_rejections"),
        },
        "pending_analyst": bool(worker_busy),
        "active_draft_index": idx,
        "persist_failures": persist_failures_for(ctx),
    }


@router.post("/reset")
def reset_game():
    """Wipe the current session so the frontend can start fresh."""
    GAME_SESSION.clear()
    return {"status": "reset"}


@router.post("/park")
def park_game():
    """
    Persist the live session to disk, then clear in-memory GAME_SESSION.
    Used when leaving play for Home without discarding progress.
    """
    if "context" not in GAME_SESSION:
        return {"status": "no_session", "session_id": None}
    sid = _autosave_game_session_turn_log()
    if not sid:
        raise HTTPException(status_code=500, detail="Could not save the session")
    GAME_SESSION.clear()
    return {"status": "parked", "session_id": sid}


@router.post("/init")
@_http_session_lock("session init")
def init_game(req: InitRequest):
    return run_init_game(req)


@router.get("/session_ui_prefs")
def get_session_ui_prefs():
    inf = GAME_SESSION.get("inference") or {}
    return {
        "inference": inf,
        "has_groq_override": bool(GAME_SESSION.get("groq_api_key_override")),
    }


@router.post("/session_ui_prefs")
def post_session_ui_prefs(body: SessionUIPrefsBody, request: Request):
    if body.groq_api_key is not None:
        require_localhost(request)
    if body.inference is not None:
        cur = dict(GAME_SESSION.get("inference") or {})
        patch = body.inference.model_dump(exclude_none=True)
        cur.update(patch)
        GAME_SESSION["inference"] = cur
    if body.groq_api_key is not None:
        s = (body.groq_api_key or "").strip()
        GAME_SESSION["groq_api_key_override"] = s or None
    sync_ui_prefs_into_context()
    return {
        "status": "ok",
        "inference": GAME_SESSION.get("inference") or {},
        "has_groq_override": bool(GAME_SESSION.get("groq_api_key_override")),
    }


@router.get("/session/play_prefs")
def get_session_play_prefs():
    ctx = GAME_SESSION.get("context")
    if not ctx:
        raise HTTPException(status_code=400, detail="Game not initialized")
    prefs = _play_prefs_from_context(ctx)
    return {
        "status": "ok",
        "prefs": prefs,
        "systems": prefs.get("systems") or {},
    }


class SessionPinsBody(BaseModel):
    turn: int = Field(..., ge=0)
    role: str
    text: str = ""
    pinned: bool = True


@router.post("/session/pins")
def post_session_pins(body: SessionPinsBody):
    """Pin or unpin one chat line so it always rides in the narrator prompt."""
    ctx = GAME_SESSION.get("context")
    if not ctx:
        raise HTTPException(status_code=400, detail="Game not initialized")
    try:
        acquire_session_mutation("pins")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex)) from ex
    try:
        from engine.pins import toggle_pin

        prior_pins = copy.deepcopy(ctx.get("important"))
        try:
            pins = toggle_pin(
                ctx,
                turn=body.turn,
                role=body.role,
                text=body.text,
                pinned=body.pinned,
            )
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex)) from ex
        # A pin on this take's reply comes back when the player flips back to it.
        from api.play_runtime import store_live_on_active_draft

        store_live_on_active_draft(ctx)
        try:
            save_session(
                ctx,
                session_id=GAME_SESSION.get("session_id"),
                label=GAME_SESSION.get("session_label"),
                turn_log=_sanitize_turn_log_for_persistence(GAME_SESSION.get("turn_log", [])),
            )
        except Exception as ex:
            ctx["important"] = prior_pins
            print(f"[API] pins save warning: {ex}")
            raise HTTPException(status_code=500, detail="Could not save the pin") from ex
        return {"status": "ok", "important": pins}
    finally:
        release_session_mutation()


@router.post("/session/play_prefs")
def post_session_play_prefs(body: SessionPlayPrefsBody):
    ctx = GAME_SESSION.get("context")
    if not ctx:
        raise HTTPException(status_code=400, detail="Game not initialized")
    try:
        acquire_session_mutation("play prefs")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex))
    try:
        prior_ctx = deepcopy_context(ctx)
        prior_turn_log = copy.deepcopy(GAME_SESSION.get("turn_log"))
        prior_runtime = copy_turn_runtime(GAME_SESSION.get("latest_turn_runtime"))
        from engine.memory.attributes import restore_location_current, snapshot_location_current

        loc_session = ctx.get("memory_session_id") or ctx.get("memory_event_id")
        try:
            loc_before = snapshot_location_current(loc_session)
        except Exception:
            loc_before = None
        if (body.lock_time is not None or body.lock_location is not None) and analyst_pending_for_live():
            raise HTTPException(status_code=409, detail="Wait for world-state update to finish")
        if body.advance_chrono_phase and analyst_pending_for_live():
            raise HTTPException(status_code=409, detail="Wait for world-state update to finish")
        scene_label = body.scene
        if scene_label is not None:
            from engine.presence.boundary import commit_scene_with_side_effects

            commit_scene_with_side_effects(
                ctx, str(scene_label), source="api_session"
            )
            body.scene = None
        sim = any(
            v is not None
            for v in (
                scene_label,
                body.chrono_enabled,
                body.minutes_per_turn,
                body.day,
                body.minutes,
                body.start_weekday,
                body.weather,
                body.temp,
                body.chapters_enabled,
                body.chapter_turns,
                body.chapter_number,
                body.lock_time,
                body.lock_location,
                body.advance_chrono_phase,
                body.systems,
            )
        )
        _apply_play_prefs_patch(ctx, body)
        # Presentation prefs are save-scoped: keep draft snapshots (and regen seeds) in sync.
        from api.routers.session_prefs import propagate_session_scoped_prefs_to_drafts

        turn_log = GAME_SESSION.get("turn_log") or []
        propagate_session_scoped_prefs_to_drafts(ctx, turn_log)
        # Draft-scoped sim fields (scene / chrono / …) must land on the active take.
        draft_sim = any(
            v is not None
            for v in (
                scene_label,
                body.chrono_enabled,
                body.minutes_per_turn,
                body.day,
                body.minutes,
                body.start_weekday,
                body.advance_chrono_phase,
            )
        )
        if draft_sim:
            try:
                from api.play_runtime import store_live_on_active_draft

                store_live_on_active_draft(ctx, autosave=False)
            except Exception as ex:
                print(f"[API] play_prefs draft write-back warning: {ex}")
        runtime = (turn_log[-1].get("_runtime") if turn_log else None)
        if isinstance(runtime, dict):
            GAME_SESSION["latest_turn_runtime"] = runtime
        try:
            save_session(
                ctx,
                session_id=GAME_SESSION.get("session_id"),
                label=GAME_SESSION.get("session_label"),
                turn_log=_sanitize_turn_log_for_persistence(GAME_SESSION.get("turn_log", [])),
            )
        except Exception as ex:
            failed_session = ctx.get("memory_session_id") or ctx.get("memory_event_id") or loc_session
            failed_turn = int(ctx.get("turn_count") or 0) if str(ctx.get("turn_count") or "").strip() else 0
            try:
                from engine.memory.identity import world_id_from_context

                failed_world = world_id_from_context(ctx)
            except Exception:
                failed_world = None
            set_game_session_context(prior_ctx)
            if prior_turn_log is None:
                GAME_SESSION.pop("turn_log", None)
            else:
                GAME_SESSION["turn_log"] = prior_turn_log
            if prior_runtime is None:
                GAME_SESSION.pop("latest_turn_runtime", None)
            else:
                GAME_SESSION["latest_turn_runtime"] = prior_runtime
            if loc_before is not None:
                try:
                    restore_location_current(
                        failed_session,
                        loc_before,
                        turn_number=failed_turn,
                        world_id=failed_world,
                    )
                except Exception as restore_ex:
                    print(f"[API] play_prefs location restore warning: {restore_ex}")
            try:
                from engine.memory_store import sync_world_clock_from_chrono

                sync_world_clock_from_chrono(GAME_SESSION.get("context"))
            except Exception as clock_ex:
                print(f"[API] play_prefs clock restore warning: {clock_ex}")
            print(f"[API] play_prefs save warning: {ex}")
            raise HTTPException(status_code=500, detail="Could not save play settings") from ex
        write_mechanical_command_checkpoint(ctx)
        if sim:
            bump_analyst_generation()
            abandon_pending_extract()
        prefs = _play_prefs_from_context(ctx)
        return {
            "status": "ok",
            "prefs": prefs,
            "scene": prefs["scene"],
            "scene_display": prefs.get("scene_display") or prefs["scene"],
            "chrono": ctx.get("chrono") or {},
            "session_prefs": ctx.get("session_prefs") or {},
            "systems": prefs.get("systems") or ctx.get("systems") or {},
        }
    finally:
        release_session_mutation()


@router.get("/sessions")
def get_sessions():
    """List all saved sessions with metadata."""
    return {"sessions": list_sessions()}


@router.get("/session/tree")
def get_session_tree(session_id: str = ""):
    """Fork forest for the current (or named) playthrough. Not the events table."""
    from engine.session_store import build_session_forest

    sid = str(session_id or "").strip() or str(GAME_SESSION.get("session_id") or "").strip()
    if not sid:
        raise HTTPException(status_code=400, detail="No active session")
    forest = build_session_forest(sid, active_id=str(GAME_SESSION.get("session_id") or sid))
    return {"status": "ok", **forest}


@router.get("/sessions/search")
def search_session_turns(q: str = "", limit: int = 30, scope: str = ""):
    """Full-text search over stored turn text (user input + narration).

    ``scope=live`` searches only the open session with FTS. The unscoped
    scan is the library title filter.
    """
    q = (q or "").strip()
    if not q:
        return {"results": []}
    lim = max(1, min(int(limit), 100))
    if str(scope or "").strip().lower() == "live":
        from engine.session_store import search_session_turns as search_one

        sid = str(GAME_SESSION.get("session_id") or "").strip()
        if not sid:
            return {"results": []}
        rows = search_one(sid, q, limit=lim)
        return {
            "results": [
                {
                    "turn_no": row.get("turn_no"),
                    "snippet": str(row.get("snippet") or ""),
                }
                for row in rows
                if isinstance(row, dict)
            ]
        }
    from engine.session_store import search_turns

    return {"results": search_turns(q, limit=lim)}


@router.post("/save")
def manual_save(req: SaveRequest):
    """Manual save with optional label update."""
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="No active session")
    
    if req.label:
        GAME_SESSION["session_label"] = req.label
    
    ctx = GAME_SESSION["context"]
    sid = save_session(
        ctx,
        session_id=GAME_SESSION.get("session_id"),
        label=GAME_SESSION.get("session_label"),
        turn_log=_sanitize_turn_log_for_persistence(GAME_SESSION.get("turn_log", []))
    )
    if not GAME_SESSION.get("session_id"):
        GAME_SESSION["session_id"] = sid
    write_mechanical_command_checkpoint(ctx)
    return {"status": "saved", "session_id": sid}


@router.post("/load")
@_http_session_lock("session load")
def load_game(req: LoadRequest):
    """Load a saved session and rebuild the engine context."""
    return _load_game_unlocked(req)


@router.post("/session/turn_slice")
@_http_session_lock("turn slice", moves_session=False)
def turn_log_slice(req: TurnSliceRequest):
    """Return older turn bodies before ``before_turn`` from the active session log."""
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    try:
        before_turn = int(req.before_turn)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid before_turn")
    if before_turn <= 0:
        raise HTTPException(status_code=400, detail="Invalid before_turn")
    play_world = _play_world_id(GAME_SESSION.get("context"))
    payload = slice_turn_log_before_turn(
        GAME_SESSION.get("turn_log") or [],
        before_turn=before_turn,
        limit=req.limit,
        world_id=play_world,
    )
    return {"status": "ok", **payload}


@router.post("/session/rewind")
@_http_session_lock("session rewind")
def rewind_session(body: TimelineTurnBody):
    """Rewind active session to end of turn ``body.turn``."""
    try:
        max_turn = int(body.turn)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid turn number.")
    payload = _timeline_apply_to_active(max_turn)
    return {"status": "rewound", **payload}


@router.post("/session/branch")
@_http_session_lock("session branch")
def branch_session(body: TimelineTurnBody):
    """
    Fork a new session from the active timeline at ``body.turn``, then load it.
    Parent session on disk is unchanged.
    """
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    try:
        max_turn = int(body.turn)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid turn number.")
    raw_log = GAME_SESSION.get("turn_log") or []
    ok, err = validate_rewind_target(raw_log, max_turn)
    if not ok:
        raise HTTPException(status_code=400, detail=err)
    anchor = find_anchor_entry(raw_log, max_turn)
    if not anchor:
        raise HTTPException(status_code=400, detail=f"Turn {max_turn} not found.")
    snap = anchor_slot_context(anchor)
    if not isinstance(snap, dict) or not snap:
        # No per-turn slot. Copying the live head would store turn-N labels on later
        # stats. Public replay persists or deletes parent rows, so this request stops.
        raise HTTPException(
            status_code=400,
            detail=(
                f"Turn {max_turn} has no saved snapshot. "
                "Refusing to branch from the live session state."
            ),
        )
    max_turn = landing_turn(raw_log, max_turn)
    truncated = truncate_turn_log(raw_log, max_turn)
    live = GAME_SESSION["context"]
    parent_sid = str(GAME_SESSION.get("session_id") or "").strip()
    parent_meta = {}
    if parent_sid:
        loaded = load_session(parent_sid)
        if loaded:
            parent_meta = loaded.get("metadata") or {}
    world = coerce_session_world_slug(
        parent_meta.get("world"),
        context=live,
        session_id=parent_sid,
    )
    scene = str(live.get("scene") or parent_meta.get("scene") or "untitled")
    label = (body.label or "").strip() or branch_label(
        str(GAME_SESSION.get("session_label") or parent_meta.get("label") or ""),
        max_turn,
        world,
    )

    parent_sandbox_id = str(
        live.get("sandbox_world_id")
        or parent_meta.get("sandbox_world_id")
        or ""
    ).strip().lower()
    branch_sandbox_id = ""
    is_dm_branch = (
        str(live.get("chat_mode") or parent_meta.get("chat_mode") or "").lower()
        == "character_dm"
    ) and parent_sandbox_id
    if is_dm_branch:
        try:
            from engine.dm_sandbox import copy_dm_sandbox

            branch_sandbox_id = copy_dm_sandbox(parent_sandbox_id)
            world = branch_sandbox_id
        except Exception as ex:
            print(f"[timeline] branch sandbox copy failed: {ex}")
            raise HTTPException(
                status_code=500,
                detail=(
                    "Could not copy the Character DM sandbox; "
                    "the branch was not created."
                ),
            ) from ex

    new_sid = _generate_session_id(world, scene, label)
    if new_sid == parent_sid or load_session(new_sid):
        # Ids are dated to the second. A second fork must not land on the first.
        new_sid = f"{new_sid}_{uuid.uuid4().hex[:4]}"
    from engine.memory.session_copy import carry_identity_into_turn_log, rename_session_refs
    from engine.memory_store import ensure_memory_event_id

    merged = merge_snapshot_into_context(live, snap, truncated)
    merged["turn_count"] = int(max_turn)
    parent_event_id = ensure_memory_event_id(merged)
    merged["session_id"] = new_sid
    merged["memory_session_id"] = new_sid
    merged.pop("memory_event_id", None)
    merged["parent_session_id"] = parent_sid or None
    merged["fork_turn_number"] = max_turn
    merged["branch_point_turn"] = max_turn
    merged["is_branch"] = True
    # The branch copies the parent's memory below and never reads the parent again.
    merged["memory_self_contained"] = True
    if branch_sandbox_id:
        merged["sandbox_world_id"] = branch_sandbox_id
    branch_event_id = ensure_memory_event_id(merged)
    engine_state = merged.pop("state_manager", None)
    merged = rename_session_refs(merged, parent_event_id, branch_event_id)
    truncated = rename_session_refs(truncated, parent_event_id, branch_event_id)
    merged["state_manager"] = engine_state
    carry_identity_into_turn_log(merged, truncated)
    meta = {
        "session_id": new_sid,
        "world": world,
        "scene": merged.get("scene") or scene,
        "user_character": merged.get("user_character") or parent_meta.get("user_character") or "",
        "user_character_label": str(
            merged.get("user_character_label") or parent_meta.get("user_character_label") or ""
        ).strip(),
        "turn_count": max_turn,
        "label": label[:200],
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
        "mode": merged.get("mode") or parent_meta.get("mode") or "api",
        "parent_session_id": parent_sid or None,
        "branch_point_turn": max_turn,
        "fork_turn_number": max_turn,
        "is_branch": True,
        "memory_self_contained": True,
        "memory_event_id": branch_event_id,
    }
    from engine.memory.policy import enable_event_sourced_mode, is_event_sourced_session
    from engine.memory.replay import write_checkpoint

    parent_event_sourced = is_event_sourced_session(live, parent_meta)
    from engine.dm_sandbox import is_character_dm_session

    is_dm_branch = is_character_dm_session(merged)
    if parent_event_sourced or is_dm_branch or str(parent_meta.get("memory_mode") or "").strip() == "event_sourced":
        enable_event_sourced_mode(merged)
        meta["memory_mode"] = "event_sourced"
    for key in (
        "chat_mode",
        "target_character_id",
        "target_character_name",
        "target_world_id",
        "source_world_id",
    ):
        val = merged.get(key) or parent_meta.get(key)
        if val:
            meta[key] = val
    if branch_sandbox_id:
        meta["sandbox_world_id"] = branch_sandbox_id
    persist_pkg = {"metadata": meta, "context": {k: v for k, v in merged.items() if k != "state_manager"}, "turn_log": truncated}
    from engine.session_store import persist_session

    persist_session(persist_pkg)
    replace_session_turn_index(new_sid, truncated)

    def _abort_branch(reason: str, err: Exception) -> None:
        print(f"[timeline] branch aborted: {reason}: {err}")
        try:
            delete_session(new_sid)
        except Exception as cleanup_ex:
            print(f"[timeline] branch cleanup: {cleanup_ex}")
        raise HTTPException(
            status_code=500,
            detail="Could not copy session memory; the branch was not created.",
        ) from err

    if parent_mem := str(live.get("memory_session_id") or parent_sid or "").strip():
        try:
            from engine.memory_store import clone_session_memory_upto

            clone_session_memory_upto(
                parent_mem,
                new_sid,
                max_turn,
                src_context=live if live.get("memory_session_id") else None,
                dst_context=merged,
            )
        except Exception as ex:
            _abort_branch("memory clone", ex)
    if str(meta.get("memory_mode") or "") == "event_sourced":
        try:
            write_checkpoint(merged, turn_number=max_turn)
        except Exception as ex:
            _abort_branch("checkpoint", ex)
    load_req = LoadRequest(session_id=new_sid)
    loaded_payload = _load_game_unlocked(load_req)
    return {
        "status": "branched",
        "session_id": new_sid,
        "parent_session_id": parent_sid or None,
        "branch_point_turn": max_turn,
        "label": label,
        **loaded_payload,
    }


@router.patch("/sessions/{session_id}")
def patch_saved_session(session_id: str, body: SessionPatchBody):
    """Rename / update metadata for a saved session."""
    if patch_session_metadata(session_id, label=body.label):
        if str(GAME_SESSION.get("session_id") or "") == str(session_id):
            # The open story. Its next autosave writes the label it holds.
            GAME_SESSION["session_label"] = str(body.label or "").strip()
        return {"status": "updated"}
    raise HTTPException(status_code=404, detail="Session not found")


@router.delete("/sessions/{session_id}")
def remove_session(session_id: str):
    """Delete a saved session."""
    try:
        with session_mutation("session delete"):
            deleted = delete_session(session_id)
            if deleted and str(GAME_SESSION.get("session_id") or "") == str(session_id):
                # The open story. Left live, its next autosave would bring it back.
                GAME_SESSION.clear()
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex)) from ex
    except Exception as ex:
        raise HTTPException(
            status_code=500,
            detail=f"Session memory could not be deleted; save kept: {ex}",
        )
    if deleted:
        return {"status": "deleted"}
    raise HTTPException(status_code=404, detail="Session not found")


@router.get("/export/{session_id}")
def export_game(session_id: str):
    """Export a session as a downloadable JSON payload."""
    data = export_session(session_id)
    if not data:
        raise HTTPException(status_code=404, detail="Session not found")
    return data


@router.post("/import")
def import_game(req: ImportRequest):
    """Import a previously exported session. Mints a new save id unless overwrite is set."""
    try:
        result = import_session(req.session_data, overwrite=bool(req.overwrite))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Import failed: {str(e)}")
    sid = result["session_id"] if isinstance(result, dict) else result
    return {
        "status": "imported",
        "session_id": sid,
        "memory_imported": bool((result or {}).get("memory_imported")) if isinstance(result, dict) else False,
    }


@router.post("/session/migrate-to-event-sourced")
def migrate_to_event_sourced(body: MigrateEventSourcedBody):
    """Manually migrate the active or specified legacy save to event-sourced memory."""
    sid = str(body.session_id or GAME_SESSION.get("session_id") or "").strip()
    if sid and sid != str(GAME_SESSION.get("session_id") or ""):
        _load_game_unlocked(LoadRequest(session_id=sid))
        sid = str(GAME_SESSION.get("session_id") or sid)
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="No active session")
    ctx = GAME_SESSION["context"]
    from engine.memory.policy import enable_event_sourced_mode, is_event_sourced_context
    from engine.memory.replay import (
        _memory_lineage_id,
        seed_event_sourced_session,
        write_checkpoint,
    )
    from engine.memory_store import ensure_memory_event_id

    if is_event_sourced_context(ctx):
        return {"status": "already_event_sourced", "session_id": sid or GAME_SESSION.get("session_id")}
    enable_event_sourced_mode(ctx)
    # Keep a memory id the save already has. The file id fills in only when
    # that key is absent, and memory_event_id is bound to whichever id remains.
    _memory_lineage_id(ctx, sid)
    ensure_memory_event_id(ctx)
    seed_event_sourced_session(ctx, turn_number=0)
    turn_no = int(ctx.get("turn_count") or 0)
    if turn_no > 0:
        write_checkpoint(ctx, turn_number=turn_no)
    saved_sid = save_session(
        ctx,
        session_id=sid or GAME_SESSION.get("session_id"),
        label=GAME_SESSION.get("session_label"),
        turn_log=_sanitize_turn_log_for_persistence(GAME_SESSION.get("turn_log", [])),
    )
    if not GAME_SESSION.get("session_id"):
        GAME_SESSION["session_id"] = saved_sid
    return {
        "status": "migrated",
        "session_id": saved_sid,
        "memory_mode": "event_sourced",
        "turn_count": turn_no,
    }
