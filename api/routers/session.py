from __future__ import annotations

import copy
import os
from datetime import datetime
from functools import wraps
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from api.state import get_game_context
from api.localhost_guard import require_localhost
from api.init_runtime import (
    _default_session_label_for_init,
    _derive_bootstrap_messages,
    _inject_persona_bootstrap,
    _play_world_id,
    sanitize_characters_for_client,
    sanitize_session_scene,
    sanitize_turn_log_for_client,
)
from engine.runtime_roster import (
    dedupe_active_chars,
    ensure_runtime_user_character,
    finalize_character_dm_roster,
    inject_runtime_npc_character,
    resolve_runtime_character_token,
    tag_session_roster,
    upsert_active_char,
)
from api.play_runtime import (
    _autosave_game_session_turn_log,
    _coerce_latest_runtime,
    _ensure_turn_entry_drafts,
    _sanitize_turn_log_for_persistence,
)


def _scene_display(ctx: Optional[Dict[str, Any]]) -> str:
    """Parent, sublocation for HUD; falls back to raw scene."""
    try:
        from engine.location_context import scene_display_from_context

        return scene_display_from_context(ctx) or str((ctx or {}).get("scene") or "")
    except Exception:
        return str((ctx or {}).get("scene") or "")
from api.state import (
    GAME_SESSION,
    SessionBusyError,
    acquire_session_mutation,
    analyst_worker_busy,
    bump_analyst_generation,
    deepcopy_context,
    release_session_mutation,
    set_game_session_context,
    sync_ui_prefs_into_context,
    wait_analyst_idle,
)
from api.validators import default_world_slug as _default_world_slug
from engine.chapter_prefs import apply_init_chapter_names, chapter_names_from_prefs, set_chapter_name
from engine.message_format import normalize_prose_format, opening_message_to_panels
from engine.context import (
    _generate_session_id,
    create_context,
    delete_session,
    ensure_user_character_label,
    export_session,
    import_session,
    list_sessions,
    load_session,
    patch_session_metadata,
    save_session,
)
from engine.play_profile import (
    apply_play_profile_to_context,
    default_token_economy_preset,
    merge_systems,
)
from engine.session_store import (
    coerce_session_world_slug,
    persist_session,
    replace_session_turn_index,
    world_slug_looks_corrupt,
)
from engine.state_manager import StateManager, close_state_manager
from engine.timeline_ops import (
    branch_label,
    find_anchor_entry,
    post_turn_snapshot_from_entry,
    rebuild_history_from_turn_log,
    truncate_event_log,
    truncate_turn_log,
    validate_rewind_target,
)
from engine.universe_manager import sync_character_progression

router = APIRouter(tags=["session"])


def _http_session_lock(operation: str):
    """Exclusive GAME_SESSION access; 409 when a turn or timeline op is in flight."""

    def deco(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            try:
                acquire_session_mutation(operation)
            except SessionBusyError as ex:
                raise HTTPException(status_code=409, detail=str(ex)) from ex
            try:
                result = fn(*args, **kwargs)
                bump_analyst_generation()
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


@router.get("/session/live")
def session_live() -> Dict[str, Any]:
    """Live session slice for UI sync after deferred analyst completes."""
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    ctx = GAME_SESSION["context"]
    turn_log = GAME_SESSION.get("turn_log") or []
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
    worker_busy = analyst_worker_busy()
    play_world = _play_world_id(ctx)
    client_chars = sanitize_characters_for_client(
        ctx.get("characters") or [],
        play_world,
        user_character=str(ctx.get("user_character") or ""),
        persona_id=str(ctx.get("persona_id") or ""),
        memory_isolated=bool(ctx.get("memory_isolated")),
        play_context=ctx,
    )
    return {
        "characters": client_chars,
        "scene": str(ctx.get("scene") or ""),
        "scene_display": _scene_display(ctx),
        "global_inventory": ctx.get("global_inventory") or [],
        "chrono": ctx.get("chrono") or {},
        "world_state": ctx.get("world_state") or "",
        "turn_count": int(ctx.get("turn_count") or 0),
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
            "agenda_tick": turn_diagnostics.get("agenda_tick"),
            "turn_rail": turn_diagnostics.get("turn_rail"),
            "deferred_state_merged": turn_diagnostics.get("deferred_state_merged"),
            "explicit_time_skip": turn_diagnostics.get("explicit_time_skip"),
            "encounter": turn_diagnostics.get("encounter"),
            "npc_technique_rejections": turn_diagnostics.get("npc_technique_rejections"),
        },
        "pending_analyst": bool(worker_busy),
        "active_draft_index": idx,
    }


def _default_session_prefs() -> Dict[str, Any]:
    return {
        "chapters_enabled": False,
        "chapter_turns": 20,
        "chapter_names": {},
        "weather": "",
        "temp": "",
        "narration_verbosity": "normal",
        "prose_format": "asterisk",
    }


def _play_prefs_from_context(ctx: Dict[str, Any]) -> Dict[str, Any]:
    from engine.context.prompt_blocks import normalize_chrono_pace

    ch = ctx.get("chrono") if isinstance(ctx.get("chrono"), dict) else {}
    if ch:
        normalize_chrono_pace(ch)
    sp = ctx.get("session_prefs") if isinstance(ctx.get("session_prefs"), dict) else {}
    return {
        "scene": str(ctx.get("scene") or ""),
        "scene_display": _scene_display(ctx),
        "chrono_enabled": bool(ch.get("enabled", True)),
        "minutes_per_turn": int(ch.get("minutes_per_turn", 0) or 0),
        "day": int(ch.get("day", 1)),
        "minutes": int(ch.get("minutes", 0)),
        "start_weekday": int(ch.get("start_weekday", 0)) % 7,
        "chapters_enabled": bool(sp.get("chapters_enabled", False)),
        "chapter_turns": max(1, int(sp.get("chapter_turns", 20) or 20)),
        "chapter_names": chapter_names_from_prefs(sp),
        "weather": str(sp.get("weather") or ""),
        "temp": str(sp.get("temp") or ""),
        "narration_verbosity": str(sp.get("narration_verbosity") or "normal"),
        "prose_format": normalize_prose_format(sp.get("prose_format")),
        "response_length": str(ctx.get("response_length") or "medium"),
        "hp_color": str(sp.get("hp_color") or ""),
        "energy_color": str(sp.get("energy_color") or ""),
        "token_economy_preset": str((ctx.get("token_economy") or {}).get("preset") or "off"),
    }


def _apply_play_prefs_patch(ctx: Dict[str, Any], body: SessionPlayPrefsBody) -> None:
    if body.scene is not None:
        ctx["scene"] = str(body.scene).strip()
    ch = ctx.setdefault("chrono", {})
    if body.chrono_enabled is not None:
        ch["enabled"] = bool(body.chrono_enabled)
    if body.minutes_per_turn is not None:
        ch["minutes_per_turn"] = max(0, int(body.minutes_per_turn))
        ch["tick_opt_in"] = ch["minutes_per_turn"] > 0
    if body.day is not None:
        ch["day"] = max(1, int(body.day))
    if body.minutes is not None:
        ch["minutes"] = max(0, min(24 * 60 - 1, int(body.minutes)))
    if body.start_weekday is not None:
        ch["start_weekday"] = int(body.start_weekday) % 7
    sp = ctx.setdefault("session_prefs", _default_session_prefs())
    if not isinstance(sp, dict):
        sp = _default_session_prefs()
        ctx["session_prefs"] = sp
    if body.chapter_turns is not None:
        sp["chapter_turns"] = max(1, min(500, int(body.chapter_turns)))
    if body.chapters_enabled is not None:
        sp["chapters_enabled"] = bool(body.chapters_enabled)
        # Naming a chapter at deploy/init implies the feature is on.
        if body.chapters_enabled:
            sp.setdefault("chapter_turns", 20)
    if body.chapter_number is not None and body.chapter_name is not None:
        set_chapter_name(sp, int(body.chapter_number), str(body.chapter_name))
        if str(body.chapter_name or "").strip():
            sp["chapters_enabled"] = True
    if body.weather is not None:
        sp["weather"] = str(body.weather).strip()[:120]
    if body.temp is not None:
        sp["temp"] = str(body.temp).strip()[:40]
    if body.narration_verbosity is not None:
        v = str(body.narration_verbosity).strip().lower()
        if v in {"brief", "normal", "vivid"}:
            sp["narration_verbosity"] = v
            ctx["response_length"] = {"brief": "short", "normal": "medium", "vivid": "long"}.get(v, "medium")
    if body.prose_format is not None:
        sp["prose_format"] = normalize_prose_format(body.prose_format)
    if body.hp_color is not None:
        sp["hp_color"] = str(body.hp_color).strip()[:20]
    if body.energy_color is not None:
        sp["energy_color"] = str(body.energy_color).strip()[:20]
    if body.token_economy_preset is not None:
        from engine.context.runtime import resolve_token_economy

        sm = ctx.get("state_manager")
        cfg = getattr(sm, "config", None) if sm is not None else None
        if not isinstance(cfg, dict):
            cfg = {}
        ctx["token_economy"] = resolve_token_economy(cfg, body.token_economy_preset)


class InitRequest(BaseModel):
    world: str = "standalone"
    mode: str = "api"
    characters: list[str]
    user_character: str
    scene: str
    starting_scenario: Optional[str] = None
    session_label: Optional[str] = None
    chapters_enabled: Optional[bool] = None
    start_chapter_name: Optional[str] = None
    chapter_names: Optional[Dict[str, str]] = None
    token_economy_preset: Optional[str] = None
    rp_style: Optional[str] = "balanced"
    use_inventory: Optional[bool] = None
    systems: Optional[Dict[str, bool]] = None
    play_profile: Optional[str] = None  # adaptive (legacy: casual | simulation)
    persona_only: Optional[bool] = None
    persona_id: Optional[str] = None
    user_character_label: Optional[str] = None
    standalone: Optional[bool] = False
    chat_mode: Optional[str] = None
    target_character_id: Optional[str] = None
    target_world_id: Optional[str] = None


class InferencePrefsBody(BaseModel):
    narration_temperature: Optional[float] = None
    decision_temperature: Optional[float] = None
    failure_temperature: Optional[float] = None
    top_p: Optional[float] = None
    model: Optional[str] = None
    stream_narration: Optional[bool] = None


class SessionUIPrefsBody(BaseModel):
    inference: Optional[InferencePrefsBody] = None
    groq_api_key: Optional[str] = None


class SessionPlayPrefsBody(BaseModel):
    scene: Optional[str] = None
    chrono_enabled: Optional[bool] = None
    minutes_per_turn: Optional[int] = None
    chapters_enabled: Optional[bool] = None
    chapter_turns: Optional[int] = None
    chapter_number: Optional[int] = None
    chapter_name: Optional[str] = None
    day: Optional[int] = None
    minutes: Optional[int] = None
    start_weekday: Optional[int] = None
    weather: Optional[str] = None
    temp: Optional[str] = None
    narration_verbosity: Optional[str] = None
    prose_format: Optional[str] = None
    hp_color: Optional[str] = None
    energy_color: Optional[str] = None
    token_economy_preset: Optional[str] = None


class SaveRequest(BaseModel):
    label: Optional[str] = None


class LoadRequest(BaseModel):
    session_id: str


class SessionPatchBody(BaseModel):
    """Partial update for a saved session (metadata only)."""

    label: str


class TimelineTurnBody(BaseModel):
    """Rewind or branch at an engine turn number (inclusive keep)."""

    turn: int
    label: Optional[str] = None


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
    GAME_SESSION.clear()
    return {"status": "parked", "session_id": sid}


def _normalize_rp_style(raw: Optional[str]) -> str:
    """Session RP style: balanced | romance | slice | tactical."""
    s = str(raw or "balanced").strip().lower()
    if s == "slice_of_life":
        return "slice"
    if s in {"balanced", "romance", "slice", "tactical"}:
        return s
    return "balanced"


@router.post("/init")
@_http_session_lock("session init")
def init_game(req: InitRequest):
    dm_mode = str(req.chat_mode or "").strip().lower()
    is_character_dm = dm_mode == "character_dm"
    standalone_mode = bool(req.standalone) and not is_character_dm
    target_world = (req.world or "standalone").strip().lower() or "standalone"

    sandbox_world_id = ""
    source_world_id = ""
    target_char_id = ""
    target_seed: Optional[Dict[str, Any]] = None
    target_name = ""

    if is_character_dm:
        target_char_id = str(req.target_character_id or "").strip().lower()
        if not target_char_id:
            raise HTTPException(status_code=400, detail="target_character_id is required for character_dm")
        source_world_id = (
            str(req.target_world_id or req.world or "standalone").strip().lower()
            or "standalone"
        )
        try:
            from engine.dm_sandbox import provision_dm_sandbox

            provision = provision_dm_sandbox(source_world_id, target_char_id)
        except (ValueError, FileNotFoundError) as ex:
            raise HTTPException(status_code=404, detail=str(ex))
        sandbox_world_id = str(provision["world_id"])
        target_char_id = str(provision["char_key"])
        target_name = str(provision.get("target_name") or "")
        target_world = sandbox_world_id
    elif standalone_mode:
        target_world = "standalone"
        try:
            from engine.studio.world_authoring import ensure_standalone_world

            ensure_standalone_world()
        except Exception:
            pass

    state = StateManager(world_name=target_world)
    installed = False
    try:
        if not is_character_dm and not standalone_mode and not state.world_rules:
            raise HTTPException(status_code=404, detail="World not found")
        if standalone_mode:
            state.world_rules = {}

        persona_found = None
        if req.persona_id:
            from engine.studio.library_manager import find_persona_by_id

            persona_found = find_persona_by_id(req.persona_id)
            if not persona_found:
                raise HTTPException(status_code=404, detail=f"Persona '{req.persona_id}' not found")

        if req.persona_id and persona_found and not standalone_mode and not is_character_dm:
            from engine.player_instance import hydrate_persona_instance_in_state
            from engine.studio.library_manager import provision_persona_world_instance

            try:
                provision_persona_world_instance(target_world, str(req.persona_id))
                hydrate_persona_instance_in_state(state, target_world, str(req.persona_id))
            except (ValueError, FileNotFoundError) as ex:
                raise HTTPException(status_code=400, detail=str(ex)) from ex

        active_chars = []
        for name in req.characters:
            char_data = resolve_runtime_character_token(state, name)
            if char_data is not None:
                active_chars.append(char_data)

        if is_character_dm:
            target_seed = state.get_character(target_char_id) or state.characters.get(target_char_id)
            if target_seed is None:
                raise HTTPException(
                    status_code=500,
                    detail=f"Sandbox '{sandbox_world_id}' missing target character '{target_char_id}'",
                )
            inject_runtime_npc_character(
                state=state,
                active_chars=active_chars,
                npc_id=target_char_id,
                npc_character=target_seed,
            )

        ensure_runtime_user_character(
            state=state,
            active_chars=active_chars,
            user_character_id=req.user_character,
            persona_character=(persona_found or {}).get("character"),
            persona_id=str(req.persona_id or ""),
        )
        if (
            not is_character_dm
            and not standalone_mode
            and persona_found
            and str(req.persona_id or "").strip()
            and str(req.persona_id or "").strip().lower()
            != str(req.user_character or "").strip().lower()
        ):
            from api.init_runtime import conjoin_player_persona_on_roster

            conjoin_player_persona_on_roster(
                state,
                active_chars,
                user_character_id=str(req.user_character or ""),
                persona_character=(persona_found or {}).get("character") or {},
                persona_id=str(req.persona_id or ""),
            )
        if not any(
            str((c or {}).get("character_id") or (c or {}).get("char_key") or (c or {}).get("name") or "").strip().lower()
            == str(req.user_character or "").strip().lower()
            for c in active_chars
        ):
            fallback_user = resolve_runtime_character_token(state, req.user_character)
            if fallback_user is not None:
                upsert_active_char(active_chars, fallback_user)
        active_chars = dedupe_active_chars(active_chars)
        if not active_chars:
            _available = []
            for k, v in (getattr(state, "characters", {}) or {}).items():
                if not isinstance(v, dict):
                    continue
                _available.append(
                    {
                        "key": str(k),
                        "character_id": str(v.get("character_id") or ""),
                        "char_key": str(v.get("char_key") or ""),
                        "name": str(v.get("name") or ""),
                    }
                )
            raise HTTPException(
                status_code=400,
                detail={
                    "message": "No scene characters could be resolved from selected PC/NPC tokens.",
                    "requested": {
                        "user_character": req.user_character,
                        "characters": list(req.characters or []),
                        "world": target_world,
                    },
                    "available_characters": _available[:40],
                },
            )

        systems = merge_systems(
            req.play_profile,
            req.systems,
            character_dm=is_character_dm,
            use_inventory=req.use_inventory if not is_character_dm else None,
        )
        effective_preset = req.token_economy_preset
        if effective_preset is None or not str(effective_preset).strip():
            effective_preset = default_token_economy_preset(req.play_profile)

        rp_style = _normalize_rp_style(req.rp_style)
        persona_for_roster = str(req.persona_id or "").strip()
        active_chars = tag_session_roster(
            active_chars,
            str(req.user_character or ""),
            persona_for_roster,
        )
        if is_character_dm:
            active_chars = finalize_character_dm_roster(
                active_chars,
                user_character_id=str(req.user_character or ""),
                persona_id=persona_for_roster,
                target_char_id=target_char_id,
            )
        init_scene = sanitize_session_scene(req.scene, state)
        set_game_session_context(create_context(
            state_manager=state,
            characters=active_chars,
            user_character=req.user_character,
            scene=init_scene,
            starting_scenario=str(req.starting_scenario or "").strip(),
            mode=req.mode,
            token_economy_preset=effective_preset,
            rp_style=rp_style,
            use_inventory=bool(systems.get("inventory", True)),
        ))
        installed = True
    finally:
        if not installed:
            close_state_manager(state)
    GAME_SESSION["context"]["systems"] = systems
    apply_play_profile_to_context(GAME_SESSION["context"], req.play_profile)
    sp = GAME_SESSION["context"].setdefault("session_prefs", _default_session_prefs())
    if not isinstance(sp, dict):
        sp = _default_session_prefs()
        GAME_SESSION["context"]["session_prefs"] = sp
    apply_init_chapter_names(
        sp,
        start_chapter_name=req.start_chapter_name,
        chapter_names=req.chapter_names,
    )
    if req.chapters_enabled is not None:
        sp["chapters_enabled"] = bool(req.chapters_enabled)
    elif str(req.start_chapter_name or "").strip() or chapter_names_from_prefs(sp):
        # Opting into a chapter title at launch enables the feature.
        sp["chapters_enabled"] = True
    else:
        sp.setdefault("chapters_enabled", False)
    if standalone_mode:
        GAME_SESSION["context"]["standalone"] = True
        GAME_SESSION["context"]["standalone_world_context"] = (
            "No world defined. The world and its rules emerge naturally from conversation."
        )
        GAME_SESSION["context"]["world_state"] = ""
    if is_character_dm:
        GAME_SESSION["context"]["chat_mode"] = "character_dm"
        GAME_SESSION["context"]["target_character_id"] = target_char_id
        GAME_SESSION["context"]["target_character_name"] = target_name
        GAME_SESSION["context"]["target_world_id"] = source_world_id
        GAME_SESSION["context"]["sandbox_world_id"] = sandbox_world_id
        GAME_SESSION["context"]["memory_isolated"] = True
        GAME_SESSION["context"]["world_state"] = ""

    if req.persona_id:
        from engine.studio.library_manager import find_persona_by_id

        found = find_persona_by_id(req.persona_id)
        if not found:
            raise HTTPException(status_code=404, detail=f"Persona '{req.persona_id}' not found")
        GAME_SESSION["context"]["persona_id"] = str(req.persona_id)
        _inject_persona_bootstrap(GAME_SESSION["context"], found.get("character") or {})
    if standalone_mode:
        GAME_SESSION["context"]["standalone"] = True
        GAME_SESSION["context"]["standalone_world_context"] = (
            "No world defined. The world and its rules emerge naturally from conversation."
        )
        GAME_SESSION["context"]["world_state"] = ""

    if req.persona_id:
        try:
            from engine.studio.library_manager import find_persona_by_id

            found = find_persona_by_id(req.persona_id)
            if not found:
                raise HTTPException(status_code=404, detail=f"Persona '{req.persona_id}' not found")
            GAME_SESSION["context"]["persona_id"] = str(req.persona_id)
            _inject_persona_bootstrap(GAME_SESSION["context"], found.get("character") or {})
        except HTTPException:
            raise
        except Exception as ex:
            raise HTTPException(status_code=500, detail=f"Persona bootstrap failed: {ex}") from ex
    if standalone_mode:
        GAME_SESSION["context"]["standalone"] = True
        GAME_SESSION["context"]["standalone_world_context"] = (
            "No world defined. The world and its rules emerge naturally from conversation."
        )
        GAME_SESSION["context"]["world_state"] = ""

    persona_display_name = ""
    if req.persona_id:
        found = persona_found
        GAME_SESSION["context"]["persona_id"] = str(req.persona_id)
        _inject_persona_bootstrap(GAME_SESSION["context"], (found or {}).get("character") or {})
        persona_display_name = str((((found or {}).get("character") or {}).get("name") or "")).strip()

    explicit_player_label = str(req.user_character_label or "").strip()
    if explicit_player_label:
        GAME_SESSION["context"]["user_character_label"] = explicit_player_label
    else:
        ensure_user_character_label(GAME_SESSION["context"], persona_name=persona_display_name)

    if is_character_dm:
        resolved_label = str(GAME_SESSION["context"].get("user_character_label") or "").strip()
        if not resolved_label or resolved_label.lower() in {"player", "you"}:
            raise HTTPException(
                status_code=400,
                detail="Character DM requires a player name. Select a persona or enter your name.",
            )

    if req.persona_only:
        ctx = GAME_SESSION["context"]
        te = ctx.setdefault("token_economy", {})
        te["rag_top_k"] = 0
        te["rag_max_chars"] = 0
        te["dialogue_bank_top_k"] = 0
        te["dialogue_bank_max_chars"] = 0
        cur_wr = te.get("world_rules_max_chars")
        cur_i = int(cur_wr) if cur_wr is not None else 8000
        te["world_rules_max_chars"] = min(cur_i, 900)
        te["technique_text_max_chars"] = min(int(te.get("technique_text_max_chars") or 400), 200)
        ctx["persona_only_mode"] = True

    from engine.memory.policy import enable_event_sourced_mode

    enable_event_sourced_mode(GAME_SESSION["context"])
    GAME_SESSION["turn_log"] = []
    GAME_SESSION["session_id"] = None
    GAME_SESSION["session_label"] = _default_session_label_for_init(
        req,
        active_chars,
        is_character_dm=is_character_dm,
        target_seed=target_seed if is_character_dm else None,
        target_char_id=target_char_id,
    )
    GAME_SESSION["latest_turn_runtime"] = None
    sync_ui_prefs_into_context()
    try:
        from engine.memory.policy import resolve_memory_router_tier, resolve_memory_embeddings_enabled

        GAME_SESSION["context"]["memory_router_tier"] = resolve_memory_router_tier(
            req.mode, os.getenv("MEMORY_ROUTER_TIER")
        )
        GAME_SESSION["context"]["memory_embeddings_enabled"] = resolve_memory_embeddings_enabled(state.config)
    except Exception:
        pass

    bootstrap = _derive_bootstrap_messages(
        state=state,
        standalone_mode=standalone_mode or is_character_dm,
        is_character_dm=is_character_dm,
        target_seed=target_seed,
        user_display_name=str(GAME_SESSION["context"].get("user_character_label") or "").strip(),
        starting_scenario=str(
            (GAME_SESSION.get("context") or {}).get("starting_scenario") or ""
        ).strip(),
    )
    bootstrap_panels: List[Dict[str, Any]] = []
    if bootstrap["world_intro"]:
        bootstrap_panels.append({"type": "system", "subtype": "world_intro", "text": bootstrap["world_intro"]})
    if bootstrap["character_first_message"]:
        bootstrap_panels.extend(
            opening_message_to_panels(
                bootstrap["character_first_message"],
                bootstrap["character_first_speaker"] or "Character",
            )
        )
    if bootstrap_panels:
        bootstrap_entry: Dict[str, Any] = {
            "turn": 0,
            "user_input": None,
            "panels": bootstrap_panels,
            "scene": init_scene,
            "timestamp": datetime.now().isoformat(),
            "bootstrap": True,
        }
        _ensure_turn_entry_drafts(bootstrap_entry)
        GAME_SESSION["turn_log"] = [bootstrap_entry]
        try:
            init_sid = _autosave_game_session_turn_log()
            if init_sid:
                GAME_SESSION["session_id"] = init_sid
                ctx_init = GAME_SESSION["context"]
                ctx_init["memory_session_id"] = init_sid
                from engine.memory_store import ensure_memory_event_id
                from engine.memory.replay import seed_event_sourced_session

                ensure_memory_event_id(ctx_init)
                seed_event_sourced_session(ctx_init, turn_number=0)
        except Exception as ex:
            print(f"[API] init autosave: {ex}")

    play_world = _play_world_id(GAME_SESSION.get("context") or {})
    ctx_after_init = GAME_SESSION.get("context") or {}
    from engine.memory_store import ensure_memory_event_id
    from engine.context.session_persist import seed_session_roster_locations

    ensure_memory_event_id(ctx_after_init)
    seed_session_roster_locations(ctx_after_init)
    GAME_SESSION["context"]["characters"] = sanitize_characters_for_client(
        GAME_SESSION["context"].get("characters") or active_chars,
        play_world,
        user_character=str(req.user_character or ""),
        persona_id=str(req.persona_id or ctx_after_init.get("persona_id") or ""),
        memory_isolated=bool(ctx_after_init.get("memory_isolated")),
        play_context=ctx_after_init,
    )
    client_chars = GAME_SESSION["context"]["characters"]

    init_payload = {
        "status": "success",
        "message": "Engine initialized",
        "characters": client_chars,
        "config": state.config,
        "turn_count": 0,
        "world_state": GAME_SESSION["context"].get("world_state") or "",
        "chrono": GAME_SESSION["context"].get("chrono") or {},
        "session_prefs": GAME_SESSION["context"].get("session_prefs") or _default_session_prefs(),
        "global_inventory": GAME_SESSION["context"].get("global_inventory") or [],
        "systems": GAME_SESSION["context"].get("systems") or {},
        "play_profile": GAME_SESSION["context"].get("play_profile") or "adaptive",
        "metadata": {
            "world": str(getattr(state, "world_name", "") or target_world or "").strip().lower() or target_world,
            "standalone": bool(standalone_mode),
            "chat_mode": dm_mode if is_character_dm else None,
            "sandbox_world_id": sandbox_world_id or None,
            "source_world_id": source_world_id or None,
            "target_character_id": target_char_id or None,
            "target_character_name": target_name or None,
            "user_character": str(req.user_character or "").strip().lower(),
            "user_character_label": str(
                GAME_SESSION["context"].get("user_character_label") or ""
            ).strip(),
            "persona_id": str(GAME_SESSION["context"].get("persona_id") or req.persona_id or "").strip() or None,
        },
        "user_character_label": str(
            GAME_SESSION["context"].get("user_character_label") or ""
        ).strip(),
        "persona_id": str(GAME_SESSION["context"].get("persona_id") or req.persona_id or "").strip() or None,
        "bootstrap_turn": (
            {
                "turn": 0,
                "user_input": "",
                "panels": bootstrap_panels,
                "scene": init_scene,
                "turn_count": 0,
                "characters": client_chars,
                "bootstrap": True,
            }
            if bootstrap_panels
            else None
        ),
    }
    sid = GAME_SESSION.get("session_id")
    if sid:
        init_payload["session_id"] = sid
    init_payload["session_label"] = GAME_SESSION.get("session_label") or ""
    init_payload["scene"] = init_scene
    init_payload["scene_display"] = _scene_display(GAME_SESSION.get("context") or {})
    return init_payload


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
    return {"status": "ok", "prefs": _play_prefs_from_context(ctx)}


@router.post("/session/play_prefs")
def post_session_play_prefs(body: SessionPlayPrefsBody):
    ctx = GAME_SESSION.get("context")
    if not ctx:
        raise HTTPException(status_code=400, detail="Game not initialized")
    if not wait_analyst_idle():
        bump_analyst_generation()
        raise HTTPException(
            status_code=409,
            detail="Deferred analyst is still running; retry after it finishes.",
        )
    try:
        acquire_session_mutation("play prefs")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex))
    try:
        scene_label = body.scene
        if scene_label is not None:
            from engine.location_context import commit_scene_move

            commit_scene_move(ctx, str(scene_label))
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
            )
        )
        _apply_play_prefs_patch(ctx, body)
        if sim:
            bump_analyst_generation()
            try:
                save_session(
                    ctx,
                    session_id=GAME_SESSION.get("session_id"),
                    label=GAME_SESSION.get("session_label"),
                    turn_log=_sanitize_turn_log_for_persistence(GAME_SESSION.get("turn_log", [])),
                )
            except Exception as ex:
                print(f"[API] play_prefs save warning: {ex}")
        prefs = _play_prefs_from_context(ctx)
        return {
            "status": "ok",
            "prefs": prefs,
            "scene": prefs["scene"],
            "scene_display": prefs.get("scene_display") or prefs["scene"],
            "chrono": ctx.get("chrono") or {},
            "session_prefs": ctx.get("session_prefs") or {},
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
def search_session_turns(q: str = "", limit: int = 30):
    """Full-text search over stored turn text (user input + narration)."""
    from engine.session_store import search_turns

    q = (q or "").strip()
    if not q:
        return {"results": []}
    lim = max(1, min(int(limit), 100))
    return {"results": search_turns(q, limit=lim)}


@router.post("/save")
def manual_save(req: SaveRequest):
    """Manual save with optional label update."""
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="No active session")
    
    if req.label:
        GAME_SESSION["session_label"] = req.label
    
    ctx = GAME_SESSION["context"]
    prev_mem = ctx.get("memory_session_id")
    sid = save_session(
        ctx,
        session_id=GAME_SESSION.get("session_id"),
        label=GAME_SESSION.get("session_label"),
        turn_log=_sanitize_turn_log_for_persistence(GAME_SESSION.get("turn_log", []))
    )
    if not GAME_SESSION.get("session_id"):
        GAME_SESSION["session_id"] = sid
    return {"status": "saved", "session_id": sid}


@router.post("/load")
@_http_session_lock("session load")
def load_game(req: LoadRequest):
    """Load a saved session and rebuild the engine context."""
    return _load_game_unlocked(req)


def _load_game_unlocked(req: LoadRequest):
    from engine.dm_sandbox import is_dm_sandbox_world

    session_data = load_session(req.session_id)
    if not session_data:
        raise HTTPException(status_code=404, detail="Session not found")

    meta = session_data.get("metadata", {})
    ctx_data = session_data.get("context", {})

    sandbox_meta = str(meta.get("sandbox_world_id") or "").strip().lower()
    sandbox_ctx = str((ctx_data or {}).get("sandbox_world_id") or "").strip().lower()
    sandbox_world_id = sandbox_meta or sandbox_ctx
    is_dm = (
        str(meta.get("chat_mode") or ctx_data.get("chat_mode") or "").lower() == "character_dm"
        or is_dm_sandbox_world(sandbox_world_id)
    )

    world_was_placeholder = world_slug_looks_corrupt(meta.get("world"))
    if is_dm and is_dm_sandbox_world(sandbox_world_id):
        wn = sandbox_world_id
    else:
        wn = coerce_session_world_slug(
            meta.get("world"),
            context=ctx_data if isinstance(ctx_data, dict) else {},
            session_id=str(req.session_id),
        )
        if is_dm_sandbox_world(wn):
            sandbox_world_id = wn
        elif is_dm:
            # Never attach the default shared world to a Character DM save.
            if world_slug_looks_corrupt(wn):
                inferred = coerce_session_world_slug(
                    "",
                    context=ctx_data if isinstance(ctx_data, dict) else {},
                    session_id=str(req.session_id),
                )
                if inferred and not world_slug_looks_corrupt(inferred):
                    wn = inferred
        elif world_slug_looks_corrupt(wn):
            wn = _default_world_slug()

    state = StateManager(world_name=wn)
    installed = False
    try:
        context = create_context(
            state_manager=state,
            characters=ctx_data.get("characters", []),
            user_character=ctx_data.get("user_character", ""),
            scene=ctx_data.get("scene", ""),
            starting_scenario=str(ctx_data.get("starting_scenario") or "").strip(),
            mode=ctx_data.get("mode", "api"),
            token_economy_preset=None,
            rp_style=ctx_data.get("rp_style", "balanced"),
            use_inventory=ctx_data.get("use_inventory"),
        )
        if isinstance(ctx_data.get("systems"), dict):
            context["systems"] = dict(ctx_data.get("systems") or {})

        context["history"] = ctx_data.get("history", [])
        context["important"] = ctx_data.get("important", [])
        context["world_state"] = ctx_data.get("world_state", "")
        context["turn_count"] = ctx_data.get("turn_count", 0)
        context["seen_techniques"] = ctx_data.get("seen_techniques", [])
        context["characters"] = ctx_data.get("characters", [])
        event_log_restored = ctx_data.get("event_log", [])
        context["event_log"] = event_log_restored
        if ctx_data.get("max_his_size") is not None:
            context["max_his_size"] = int(ctx_data["max_his_size"])
        if ctx_data.get("token_economy") and isinstance(ctx_data["token_economy"], dict):
            context["token_economy"] = ctx_data["token_economy"]
        if isinstance(ctx_data.get("global_inventory"), list):
            context["global_inventory"] = ctx_data["global_inventory"]
        if isinstance(ctx_data.get("chrono"), dict):
            context["chrono"] = ctx_data["chrono"]
            from engine.context.prompt_blocks import normalize_chrono_pace

            normalize_chrono_pace(context["chrono"])
        if isinstance(ctx_data.get("session_prefs"), dict):
            context["session_prefs"] = ctx_data["session_prefs"]
        if isinstance(ctx_data.get("inference"), dict):
            context["inference"] = ctx_data["inference"]
        if "persona_id" in ctx_data:
            context["persona_id"] = ctx_data.get("persona_id")
        if "standalone" in ctx_data:
            context["standalone"] = bool(ctx_data.get("standalone"))
        if "standalone_world_context" in ctx_data:
            context["standalone_world_context"] = ctx_data.get("standalone_world_context")

        for dm_key in (
            "chat_mode",
            "target_character_id",
            "target_character_name",
            "target_world_id",
            "source_world_id",
            "sandbox_world_id",
        ):
            val = ctx_data.get(dm_key) or meta.get(dm_key)
            if val:
                context[dm_key] = val
        if is_dm and not context.get("sandbox_world_id") and is_dm_sandbox_world(wn):
            context["sandbox_world_id"] = wn
        if is_dm:
            context["memory_isolated"] = True
            _dm_systems = context.setdefault("systems", {})
            # Older Character DM sessions defaulted mechanics off; re-enable planning + combat loops.
            if _dm_systems.get("npc_intent") is False:
                _dm_systems["npc_intent"] = True
            for _key in ("inventory", "techniques", "rules_validation"):
                if _dm_systems.get(_key) is False:
                    _dm_systems[_key] = True
            _dm_systems.setdefault("analyst", True)
            _dm_systems.setdefault("memory", True)
        if "persona_id" in ctx_data:
            context["persona_id"] = ctx_data.get("persona_id")
        if "standalone" in ctx_data:
            context["standalone"] = bool(ctx_data.get("standalone"))
        if "standalone_world_context" in ctx_data:
            context["standalone_world_context"] = ctx_data.get("standalone_world_context")

        persona_seed = None
        persona_id_saved = str(ctx_data.get("persona_id") or "").strip()
        if persona_id_saved:
            try:
                from engine.studio.library_manager import find_persona_by_id

                persona_seed = (find_persona_by_id(persona_id_saved) or {}).get("character")
            except Exception:
                persona_seed = None
        if (
            not is_dm
            and not context.get("standalone")
            and persona_id_saved
        ):
            from engine.player_instance import hydrate_persona_instance_in_state

            hydrate_persona_instance_in_state(state, wn, persona_id_saved)

        ensure_runtime_user_character(
            state=state,
            active_chars=context["characters"],
            user_character_id=context.get("user_character") or "",
            persona_character=persona_seed,
            persona_id=persona_id_saved,
        )
        if (
            not is_dm
            and not context.get("standalone")
            and persona_seed
            and persona_id_saved
            and str(context.get("user_character") or "").strip().lower() != persona_id_saved.lower()
        ):
            from api.init_runtime import conjoin_player_persona_on_roster

            conjoin_player_persona_on_roster(
                state,
                context["characters"],
                user_character_id=str(context.get("user_character") or ""),
                persona_character=persona_seed,
                persona_id=persona_id_saved,
            )

        mem_sid = str((ctx_data or {}).get("memory_session_id") or "").strip()
        if not mem_sid:
            import uuid as _uuid

            mem_sid = str(_uuid.uuid4())
        context["memory_session_id"] = mem_sid
        if (ctx_data or {}).get("memory_event_id") is not None:
            context["memory_event_id"] = ctx_data.get("memory_event_id")
        memory_mode = str(meta.get("memory_mode") or ctx_data.get("memory_mode") or "").strip()
        if memory_mode:
            context["memory_mode"] = memory_mode
        if meta.get("parent_session_id") or ctx_data.get("parent_session_id"):
            context["parent_session_id"] = meta.get("parent_session_id") or ctx_data.get("parent_session_id")
        fork_turn = meta.get("fork_turn_number")
        if fork_turn is None:
            fork_turn = meta.get("branch_point_turn")
        if fork_turn is None:
            fork_turn = ctx_data.get("fork_turn_number") or ctx_data.get("branch_point_turn")
        if fork_turn is not None:
            context["fork_turn_number"] = int(fork_turn)
        if isinstance((ctx_data or {}).get("nce_active"), list):
            context["nce_active"] = list(ctx_data.get("nce_active") or [])
        if isinstance((ctx_data or {}).get("nce_muted_entries"), dict):
            context["nce_muted_entries"] = dict(ctx_data.get("nce_muted_entries") or {})
        from engine.memory_store import ensure_memory_event_id

        ensure_memory_event_id(context)
        context["memory_migrated"] = bool(ctx_data.get("memory_migrated"))
        context["style_sample"] = (ctx_data.get("style_sample") or "").strip() or context.get("style_sample", "")
        context["memory_router_tier"] = ctx_data.get("memory_router_tier") or (
            "A" if context.get("mode") == "api" else "B"
        )
        if "memory_embeddings_enabled" in ctx_data:
            context["memory_embeddings_enabled"] = bool(ctx_data["memory_embeddings_enabled"])
        else:
            try:
                from engine.memory.policy import resolve_memory_embeddings_enabled

                context["memory_embeddings_enabled"] = resolve_memory_embeddings_enabled(state.config)
            except Exception:
                context["memory_embeddings_enabled"] = bool(context.get("memory_embeddings_enabled"))

        try:
            from engine.memory_store import (
                backfill_episodic_from_event_log,
                count_episodic_for_session,
                resolve_memory_event_id,
            )

            if not context.get("memory_migrated"):
                msid = str(resolve_memory_event_id(context) or "")
                if msid and count_episodic_for_session(msid) == 0 and event_log_restored:
                    backfill_episodic_from_event_log(msid, event_log_restored)
                context["memory_migrated"] = True
        except Exception as ex:
            print(f"[memory] migration skip: {ex}")

        from engine.memory.policy import enable_event_sourced_mode, is_event_sourced_session
        from engine.memory.replay import hydrate_event_sourced_session, write_checkpoint

        had_ese = is_event_sourced_session(context, meta)
        if is_dm:
            enable_event_sourced_mode(context)
        if had_ese:
            try:
                hydrate_event_sourced_session(
                    context,
                    save_session_id=str(req.session_id),
                    metadata=meta,
                    target_turn=int(context.get("turn_count") or 0),
                )
            except Exception as ex:
                print(f"[memory] event-sourced replay on load: {ex}")
        elif is_dm:
            # Snapshot stays canonical for old RAM-only Talk saves; later turns persist ESE.
            try:
                write_checkpoint(context, turn_number=int(context.get("turn_count") or 0))
            except Exception as ex:
                print(f"[memory] character DM checkpoint seed: {ex}")

        lbl = ctx_data.get("user_character_label")
        if isinstance(lbl, str) and lbl.strip():
            context["user_character_label"] = lbl.strip()
        else:
            ensure_user_character_label(context)

        play_world = _play_world_id(context)
        context["characters"] = sanitize_characters_for_client(
            context.get("characters") or [],
            play_world,
            user_character=str(context.get("user_character") or ""),
            persona_id=str(context.get("persona_id") or ""),
            memory_isolated=bool(context.get("memory_isolated")),
            play_context=context,
        )

        set_game_session_context(context)
        installed = True
    finally:
        if not installed:
            close_state_manager(state)
    GAME_SESSION["turn_log"] = session_data.get("turn_log", [])
    GAME_SESSION["session_id"] = req.session_id
    GAME_SESSION["session_label"] = meta.get("label", "")
    GAME_SESSION["latest_turn_runtime"] = None
    if GAME_SESSION["turn_log"]:
        latest_loaded = GAME_SESSION["turn_log"][-1]
        if isinstance(latest_loaded, dict):
            _coerce_latest_runtime(latest_loaded)
    loaded_inf = context.get("inference")
    GAME_SESSION["inference"] = dict(loaded_inf) if isinstance(loaded_inf, dict) else {}
    sync_ui_prefs_into_context()

    if is_dm and world_was_placeholder and wn and not world_slug_looks_corrupt(wn):
        meta = {**meta, "world": wn}
        session_data["metadata"] = meta
        try:
            persist_session(session_data, bump_updated_at=False)
        except Exception as ex:
            print(f"[session] repair Character DM world slug: {ex}")

    client_turn_log = sanitize_turn_log_for_client(GAME_SESSION["turn_log"], play_world)

    persona_id_loaded = str(context.get("persona_id") or meta.get("persona_id") or "").strip()
    if persona_id_loaded:
        meta = {**meta, "persona_id": persona_id_loaded}

    return {
        "status": "loaded",
        "metadata": meta,
        "persona_id": persona_id_loaded or None,
        "user_character_label": str(context.get("user_character_label") or "").strip(),
        "characters": context["characters"],
        "scene": context["scene"],
        "scene_display": _scene_display(context),
        "turn_count": context["turn_count"],
        "turn_log": client_turn_log,
        "config": state.config,
        "world_state": context.get("world_state") or "",
        "event_log": event_log_restored,
        "chrono": context.get("chrono") or {},
        "session_prefs": context.get("session_prefs") or _default_session_prefs(),
        "global_inventory": context.get("global_inventory") or [],
        "systems": context.get("systems") or {},
    }


def _timeline_panels_to_text(panels: Any) -> str:
    if not isinstance(panels, list):
        return ""
    bits = []
    for p in panels:
        if not isinstance(p, dict):
            continue
        txt = str(p.get("text") or "").strip()
        if txt:
            bits.append(txt)
    return "\n".join(bits).strip()


def merge_snapshot_into_context(live: Dict[str, Any], snap: Optional[Dict[str, Any]], truncated: list) -> Dict[str, Any]:
    if isinstance(snap, dict):
        merged = copy.deepcopy({k: v for k, v in snap.items() if k != "state_manager"})
        merged["state_manager"] = live.get("state_manager")
    else:
        merged = deepcopy_context(live)
    merged["history"] = rebuild_history_from_turn_log(truncated, panels_to_text=_timeline_panels_to_text)
    for keep in (
        "mode",
        "chat_mode",
        "target_character_id",
        "target_character_name",
        "target_world_id",
        "source_world_id",
        "sandbox_world_id",
        "memory_session_id",
        "memory_event_id",
        "memory_mode",
        "parent_session_id",
        "fork_turn_number",
        "memory_migrated",
        "memory_router_tier",
        "memory_embeddings_enabled",
        "nce_active",
        "nce_muted_entries",
        "session_prefs",
        "inference",
        "rp_style",
        "use_inventory",
        "systems",
        "token_economy",
        "style_sample",
        "user_character",
        "user_character_label",
    ):
        if keep in live and keep not in merged:
            merged[keep] = copy.deepcopy(live.get(keep))
    return merged


def _timeline_apply_to_active(max_turn: int) -> Dict[str, Any]:
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    raw_log = GAME_SESSION.get("turn_log") or []
    ok, err = validate_rewind_target(raw_log, max_turn)
    if not ok:
        raise HTTPException(status_code=400, detail=err)
    if max_turn == 0:
        truncated = []
        snap = None
    else:
        anchor = find_anchor_entry(raw_log, max_turn)
        if not anchor:
            raise HTTPException(status_code=400, detail=f"Turn {max_turn} not found.")
        snap = post_turn_snapshot_from_entry(anchor)
        truncated = truncate_turn_log(raw_log, max_turn)
    live = GAME_SESSION["context"]
    sid = str(GAME_SESSION.get("session_id") or "").strip()
    from engine.memory.policy import is_event_sourced_context
    from engine.memory.replay import apply_event_sourced_rewind

    if is_event_sourced_context(live) and sid:
        merged = deepcopy_context(live)
        merged["history"] = rebuild_history_from_turn_log(truncated, panels_to_text=_timeline_panels_to_text)
        merged["turn_count"] = int(max_turn)
        merged["event_log"] = truncate_event_log(
            merged.get("event_log") or live.get("event_log") or [],
            max_turn,
        )
        merged["memory_session_id"] = sid
        try:
            apply_event_sourced_rewind(merged, save_session_id=sid, target_turn=max_turn)
        except Exception as ex:
            print(f"[timeline] event-sourced rewind replay: {ex}")
    else:
        merged = merge_snapshot_into_context(live, snap, truncated)
        merged["turn_count"] = int(max_turn)
        merged["event_log"] = truncate_event_log(
            merged.get("event_log") or live.get("event_log") or [],
            max_turn,
        )
    set_game_session_context(merged)
    restored_inf = merged.get("inference")
    GAME_SESSION["inference"] = dict(restored_inf) if isinstance(restored_inf, dict) else {}
    GAME_SESSION["turn_log"] = truncated
    GAME_SESSION["latest_turn_runtime"] = None
    if truncated:
        latest_loaded = truncated[-1]
        if isinstance(latest_loaded, dict):
            _coerce_latest_runtime(latest_loaded)
    sid = str(GAME_SESSION.get("session_id") or "").strip()
    if sid:
        loaded = load_session(sid) or {}
        meta = loaded.get("metadata") or {}
        meta["turn_count"] = int(max_turn)
        meta["updated_at"] = datetime.now().isoformat()
        persist_pkg = {
            "metadata": meta,
            "context": {k: v for k, v in merged.items() if k != "state_manager"},
            "turn_log": truncated,
        }
        from engine.session_store import persist_session

        persist_session(persist_pkg)
        replace_session_turn_index(sid, truncated)
    return {
        "turn_count": int(max_turn),
        "turn_log": truncated,
        "event_log": merged.get("event_log") or [],
        "characters": merged.get("characters") or [],
        "chrono": merged.get("chrono") or {},
        "global_inventory": merged.get("global_inventory") or [],
    }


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
    snap = post_turn_snapshot_from_entry(anchor)
    if not snap:
        # Legacy saves without per-turn checkpoints — history-only fork (degraded NCE rewind).
        snap = None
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
    sm = live.get("state_manager")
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
            branch_sandbox_id = ""

    new_sid = _generate_session_id(world, scene, label)
    merged = merge_snapshot_into_context(live, snap, truncated)
    merged["turn_count"] = int(max_turn)
    merged["memory_session_id"] = new_sid
    if branch_sandbox_id:
        merged["sandbox_world_id"] = branch_sandbox_id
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
    }
    from engine.memory.policy import enable_event_sourced_mode, is_event_sourced_session
    from engine.memory.replay import write_checkpoint
    from engine.memory_store import ensure_memory_event_id

    parent_event_sourced = is_event_sourced_session(live, parent_meta)
    is_dm_branch = str(merged.get("chat_mode") or "").lower() == "character_dm"
    if parent_event_sourced or is_dm_branch or str(parent_meta.get("memory_mode") or "").strip() == "event_sourced":
        enable_event_sourced_mode(merged)
        merged["memory_session_id"] = new_sid
        merged.pop("memory_event_id", None)
        ensure_memory_event_id(merged)
        meta["memory_mode"] = "event_sourced"
        meta["memory_event_id"] = merged.get("memory_event_id")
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
    if str(meta.get("memory_mode") or "") == "event_sourced":
        try:
            write_checkpoint(merged, turn_number=max_turn)
        except Exception as ex:
            print(f"[timeline] branch checkpoint: {ex}")
    elif parent_mem := str(live.get("memory_session_id") or parent_sid or "").strip():
        try:
            from engine.memory_store import clone_session_memory_upto

            clone_session_memory_upto(parent_mem, new_sid, max_turn)
        except Exception as ex:
            print(f"[timeline] branch memory: {ex}")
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
        return {"status": "updated"}
    raise HTTPException(status_code=404, detail="Session not found")


@router.delete("/sessions/{session_id}")
def remove_session(session_id: str):
    """Delete a saved session."""
    if delete_session(session_id):
        return {"status": "deleted"}
    raise HTTPException(status_code=404, detail="Session not found")


@router.get("/export/{session_id}")
def export_game(session_id: str):
    """Export a session as a downloadable JSON payload."""
    data = export_session(session_id)
    if not data:
        raise HTTPException(status_code=404, detail="Session not found")
    return data


class ImportRequest(BaseModel):
    session_data: dict
    overwrite: bool = False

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


class MigrateEventSourcedBody(BaseModel):
    session_id: Optional[str] = None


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
    from engine.memory.replay import seed_event_sourced_session, write_checkpoint
    from engine.memory_store import ensure_memory_event_id

    if is_event_sourced_context(ctx):
        return {"status": "already_event_sourced", "session_id": sid or GAME_SESSION.get("session_id")}
    enable_event_sourced_mode(ctx)
    if sid:
        ctx["memory_session_id"] = sid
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


@router.post("/sync_progression")
def sync_progression():
    """Push current session character state into the universe layer."""
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="No active session")
    
    ctx = GAME_SESSION["context"]
    world_name = "unknown"
    if hasattr(ctx.get("state_manager"), "world_name"):
        world_name = ctx["state_manager"].world_name
    
    synced = sync_character_progression(
        world_name,
        ctx.get("characters", []),
        session_id=GAME_SESSION.get("session_id")
    )
    return {"status": "synced", "changes": synced}


