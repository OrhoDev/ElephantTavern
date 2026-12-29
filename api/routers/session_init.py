from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from pydantic import BaseModel

from api.init_runtime import (
    _default_session_label_for_init,
    _derive_bootstrap_messages,
    _inject_persona_bootstrap,
    _play_world_id,
    sanitize_characters_for_client,
    sanitize_session_scene,
)
from api.play_runtime import _autosave_game_session_turn_log
from api.routers.session_prefs import (
    SessionPlayPrefsBody,
    _apply_play_prefs_patch,
    _default_session_prefs,
    _scene_display,
)
from api.state import GAME_SESSION, sync_ui_prefs_into_context
from engine.chapter_prefs import apply_init_chapter_names, chapter_names_from_prefs
from engine.context import create_context, ensure_user_character_label
from engine.message_format import opening_message_to_panels
from engine.play_profile import (
    apply_play_profile_to_context,
    merge_systems,
)
from engine.runtime_roster import (
    dedupe_active_chars,
    ensure_runtime_user_character,
    finalize_character_dm_roster,
    inject_runtime_npc_character,
    resolve_runtime_character_token,
    tag_init_scene_locals,
    tag_session_roster,
    upsert_active_char,
)
from engine.state_manager import StateManager, close_state_manager
from engine.turn_drafts import _ensure_turn_entry_drafts


class InitRequest(BaseModel):
    world: str = "standalone"
    mode: str = "api"
    characters: list[str]
    user_character: str
    scene: str
    starting_scenario: Optional[str] = None
    # Player-visible opening. None = legacy client: reuse starting_scenario for both.
    starting_opening: Optional[str] = None
    session_label: Optional[str] = None
    chapters_enabled: Optional[bool] = None
    start_chapter_name: Optional[str] = None
    chapter_names: Optional[Dict[str, str]] = None
    token_economy_preset: Optional[str] = None  # ignored; packing sizes prompts per model
    rp_style: Optional[str] = "balanced"
    use_inventory: Optional[bool] = None
    systems: Optional[Dict[str, Any]] = None
    play_profile: Optional[str] = None  # adaptive (legacy: casual | simulation)
    persona_only: Optional[bool] = None
    persona_id: Optional[str] = None
    user_character_label: Optional[str] = None
    standalone: Optional[bool] = False
    chat_mode: Optional[str] = None
    target_character_id: Optional[str] = None
    target_world_id: Optional[str] = None
    start_day: Optional[int] = None
    start_clock_minutes: Optional[int] = None
    start_weekday: Optional[int] = None
    weather: Optional[str] = None
    temp: Optional[str] = None
    author_note: Optional[str] = None


def _normalize_rp_style(raw: Optional[str]) -> str:
    """Session RP style: balanced | romance | slice | tactical."""
    s = str(raw or "balanced").strip().lower()
    if s == "slice_of_life":
        return "slice"
    if s in {"balanced", "romance", "slice", "tactical"}:
        return s
    return "balanced"


def _snapshot_live_session() -> Dict[str, Any]:
    return {
        "context": GAME_SESSION.get("context"),
        "turn_log": GAME_SESSION.get("turn_log"),
        "session_id": GAME_SESSION.get("session_id"),
        "session_label": GAME_SESSION.get("session_label"),
        "latest_turn_runtime": GAME_SESSION.get("latest_turn_runtime"),
    }


def _restore_live_session(previous: Dict[str, Any], new_state: Any) -> None:
    """Put the previous session back and drop the state manager this init opened."""
    new_ctx = GAME_SESSION.get("context")
    new_sm = new_ctx.get("state_manager") if isinstance(new_ctx, dict) else None
    GAME_SESSION["context"] = previous.get("context")
    GAME_SESSION["turn_log"] = previous.get("turn_log")
    GAME_SESSION["session_id"] = previous.get("session_id")
    GAME_SESSION["session_label"] = previous.get("session_label")
    GAME_SESSION["latest_turn_runtime"] = previous.get("latest_turn_runtime")
    if previous.get("context") is None:
        GAME_SESSION.pop("context")  # nothing was open: routes test for the key
    prev_ctx = previous.get("context")
    prev_sm = prev_ctx.get("state_manager") if isinstance(prev_ctx, dict) else None
    if new_sm is not None and new_sm is not prev_sm:
        close_state_manager(new_sm)
    elif new_state is not None and new_state is not prev_sm:
        close_state_manager(new_state)


def _retire_previous_state_manager(previous: Dict[str, Any], new_ctx: Dict[str, Any]) -> None:
    prev_ctx = previous.get("context")
    prev_sm = prev_ctx.get("state_manager") if isinstance(prev_ctx, dict) else None
    new_sm = new_ctx.get("state_manager") if isinstance(new_ctx, dict) else None
    if prev_sm is not None and prev_sm is not new_sm:
        close_state_manager(prev_sm)


def run_init_game(req: InitRequest):
    previous = _snapshot_live_session()
    try:
        return _run_init_game(req)
    except Exception:
        # Refused half way: the open story must not be left with the new one's context.
        if GAME_SESSION.get("context") is not previous.get("context"):
            _restore_live_session(previous, None)
        raise


def _run_init_game(req: InitRequest):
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
        active_chars = tag_init_scene_locals(
            active_chars,
            scene=init_scene,
            state_manager=state,
        )
        scenario_oil = str(req.starting_scenario or "").strip()
        if req.starting_opening is None:
            # Legacy Deploy: one field was both player opening and narrator oil.
            scenario_opening = scenario_oil
        else:
            scenario_opening = str(req.starting_opening or "").strip()
        previous_session = _snapshot_live_session()
        # Keep the previous state manager open until this session is on disk.
        # set_game_session_context would close it before the save can fail.
        GAME_SESSION["context"] = create_context(
            state_manager=state,
            characters=active_chars,
            user_character=req.user_character,
            scene=init_scene,
            starting_scenario=scenario_oil,
            mode=req.mode,
            rp_style=rp_style,
            use_inventory=bool(systems.get("inventory", True)),
        )
        GAME_SESSION["context"]["starting_opening"] = scenario_opening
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
        sp.setdefault("chapters_enabled", True)
    if req.author_note is not None:
        from engine.ooc import normalize_author_note

        sp["author_note"] = normalize_author_note(req.author_note)
    if any(
        v is not None
        for v in (
            req.start_day,
            req.start_clock_minutes,
            req.start_weekday,
            req.weather,
            req.temp,
        )
    ):
        _apply_play_prefs_patch(
            GAME_SESSION["context"],
            SessionPlayPrefsBody(
                day=req.start_day,
                minutes=req.start_clock_minutes,
                start_weekday=req.start_weekday,
                weather=req.weather,
                temp=req.temp,
            ),
        )
    if is_character_dm:
        GAME_SESSION["context"]["chat_mode"] = "character_dm"
        GAME_SESSION["context"]["target_character_id"] = target_char_id
        GAME_SESSION["context"]["target_character_name"] = target_name
        GAME_SESSION["context"]["target_world_id"] = source_world_id
        GAME_SESSION["context"]["sandbox_world_id"] = sandbox_world_id
        GAME_SESSION["context"]["memory_isolated"] = True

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
        try:
            _inject_persona_bootstrap(GAME_SESSION["context"], (found or {}).get("character") or {})
        except HTTPException:
            raise
        except Exception as ex:
            raise HTTPException(status_code=500, detail=f"Persona bootstrap failed: {ex}") from ex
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
    # Init has no Groq override. Drop the previous session's key before sync
    # copies GAME_SESSION["groq_api_key_override"] into this context.
    GAME_SESSION.pop("groq_api_key_override", None)
    fresh = GAME_SESSION.get("context")
    if isinstance(fresh, dict):
        fresh.pop("groq_api_key_override", None)
    sync_ui_prefs_into_context()
    try:
        from engine.memory.policy import resolve_memory_router_tier, resolve_memory_embeddings_enabled

        GAME_SESSION["context"]["memory_router_tier"] = resolve_memory_router_tier(
            req.mode, os.getenv("MEMORY_ROUTER_TIER")
        )
        GAME_SESSION["context"]["memory_embeddings_enabled"] = resolve_memory_embeddings_enabled(state.config)
    except Exception:
        pass

    _ctx = GAME_SESSION.get("context") or {}
    bootstrap = _derive_bootstrap_messages(
        state=state,
        standalone_mode=standalone_mode or is_character_dm,
        is_character_dm=is_character_dm,
        target_seed=target_seed,
        user_display_name=str(_ctx.get("user_character_label") or "").strip(),
        starting_opening=(
            str(_ctx.get("starting_opening") or "")
            if "starting_opening" in _ctx
            else None
        ),
        starting_scenario=str(_ctx.get("starting_scenario") or "").strip(),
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
        from api.routers.session_timeline import opening_history

        _ctx["history"] = opening_history(_ctx, [bootstrap_entry])

    try:
        init_sid = _autosave_game_session_turn_log()
    except Exception as ex:
        print(f"[API] init autosave: {ex}")
        init_sid = None
    if not init_sid:
        _restore_live_session(previous_session, state)
        raise HTTPException(status_code=500, detail="Could not save the new session.")
    GAME_SESSION["session_id"] = init_sid
    ctx_init = GAME_SESSION["context"]
    ctx_init["session_id"] = init_sid
    ctx_init["memory_session_id"] = init_sid
    try:
        from engine.memory_store import ensure_memory_event_id
        from engine.memory.replay import seed_event_sourced_session

        ensure_memory_event_id(ctx_init)
        seed_event_sourced_session(ctx_init, turn_number=0)
    except Exception as ex:
        print(f"[API] init autosave: {ex}")
        _restore_live_session(previous_session, state)
        raise HTTPException(status_code=500, detail="Could not save the new session.") from ex
    _retire_previous_state_manager(previous_session, ctx_init)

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
    try:
        from engine.player_attitude import seed_player_attitudes

        seed_player_attitudes(GAME_SESSION["context"])
    except Exception as ex:
        print(f"[API] player attitude seed: {ex}")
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
