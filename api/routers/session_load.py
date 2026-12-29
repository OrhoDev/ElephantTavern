from __future__ import annotations

import time
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel

from api.init_runtime import (
    _play_world_id,
    build_turn_index_for_client,
    package_client_turn_log,
    sanitize_characters_for_client,
)
from api.play_runtime import _coerce_latest_runtime
from api.routers.session_prefs import _default_session_prefs, _scene_display
from api.state import GAME_SESSION, set_game_session_context, sync_ui_prefs_into_context
from api.validators import default_world_slug as _default_world_slug
from engine.context import create_context, ensure_user_character_label, load_session
from engine.runtime_roster import ensure_runtime_user_character
from engine.session_store import (
    coerce_session_world_slug,
    persist_session,
    world_slug_looks_corrupt,
)
from engine.state_manager import StateManager, close_state_manager


class SaveRequest(BaseModel):
    label: Optional[str] = None


class LoadRequest(BaseModel):
    session_id: str


class TurnSliceRequest(BaseModel):
    before_turn: int
    limit: int = 30


class SessionPatchBody(BaseModel):
    """Partial update for a saved session (metadata only)."""

    label: str


class ImportRequest(BaseModel):
    session_data: dict
    overwrite: bool = False


class MigrateEventSourcedBody(BaseModel):
    session_id: Optional[str] = None


def _apply_document_groq_override(document: object) -> None:
    """Keep a Groq key only when this save stored one.

    ``sync_ui_prefs_into_context`` copies ``GAME_SESSION["groq_api_key_override"]``
    into the active context whenever the key is present. The process session
    keeps that key across loads, so the next save would otherwise bill it.
    """
    if isinstance(document, dict) and "groq_api_key_override" in document:
        GAME_SESSION["groq_api_key_override"] = document.get("groq_api_key_override")
        return
    GAME_SESSION.pop("groq_api_key_override", None)


def _adopt_branch_past(context: dict, turn_log) -> None:
    """Give a branch made before 1.0 its own memory of the turns before the fork.

    Those branches were meant to read the parent's turns and never found them. The
    parent may have been replayed since, so the branch's own log is the record.
    """
    if not context.get("parent_session_id") or context.get("memory_self_contained"):
        return
    from engine.context.session_lifecycle import seed_episodic_turns_from_turn_log
    from engine.memory_store import count_episodic_for_session, resolve_memory_event_id

    fork = int(context.get("fork_turn_number") or 0)
    past = [e for e in turn_log or [] if isinstance(e, dict) and 0 < int(e.get("turn") or 0) <= fork]
    try:
        own = str(resolve_memory_event_id(context) or "")
        if own and past and not count_episodic_for_session(own, upto_turn=fork):
            seed_episodic_turns_from_turn_log(context, past)
    except Exception as ex:
        print(f"[memory] branch history skipped: {ex}")


def _load_game_unlocked(req: LoadRequest):
    from engine.dm_sandbox import is_dm_sandbox_world

    load_profile_ms: dict = {}
    t_total = time.perf_counter()

    t0 = time.perf_counter()
    session_data = load_session(req.session_id)
    load_profile_ms["load_session_ms"] = round((time.perf_counter() - t0) * 1000)
    if not session_data:
        raise HTTPException(status_code=404, detail="Session not found")

    memory_hydrate_info: dict = {}
    t_state = time.perf_counter()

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
            rp_style=ctx_data.get("rp_style", "balanced"),
            use_inventory=ctx_data.get("use_inventory"),
        )
        # Oil cleared by the first history epoch must not revive on load.
        if ctx_data.get("starting_scenario_active") is False:
            context["starting_scenario"] = ""
            context["starting_scenario_active"] = False
        if "starting_opening" in ctx_data:
            context["starting_opening"] = str(ctx_data.get("starting_opening") or "").strip()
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
            from engine.context.prompt_system import sanitize_token_economy

            context["token_economy"] = sanitize_token_economy(ctx_data["token_economy"])
        if isinstance(ctx_data.get("global_inventory"), list):
            context["global_inventory"] = ctx_data["global_inventory"]
        if isinstance(ctx_data.get("session_items"), list):
            context["session_items"] = ctx_data["session_items"]
        if isinstance(ctx_data.get("session_itinerary"), list):
            context["session_itinerary"] = ctx_data["session_itinerary"]
        if isinstance(ctx_data.get("session_locations"), list):
            context["session_locations"] = ctx_data["session_locations"]
        if isinstance(ctx_data.get("session_commitments"), list):
            context["session_commitments"] = ctx_data["session_commitments"]
        if isinstance(ctx_data.get("chrono"), dict):
            context["chrono"] = ctx_data["chrono"]
            from engine.chrono.tick import normalize_chrono_pace

            normalize_chrono_pace(context["chrono"])
        if isinstance(ctx_data.get("session_prefs"), dict):
            context["session_prefs"] = ctx_data["session_prefs"]
        # Session secrets live on the save document. A checkpoint miss must
        # not be the only path that puts them back on the loaded context.
        if isinstance(ctx_data.get("_session_secrets"), list):
            context["_session_secrets"] = ctx_data["_session_secrets"]
        if isinstance(ctx_data.get("_secret_discoveries"), dict):
            context["_secret_discoveries"] = ctx_data["_secret_discoveries"]
        saved_site = str(ctx_data.get("_encounter_last_location") or "").strip()
        if saved_site:
            context["_encounter_last_location"] = saved_site
        if isinstance(ctx_data.get("_encounter_state"), dict):
            context["_encounter_state"] = ctx_data["_encounter_state"]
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
        from engine.play_profile import apply_supplemental_guards

        _systems = context.get("systems")
        if not isinstance(_systems, dict):
            _systems = {}
            context["systems"] = _systems
        # Cores always on. DM topology forces encounters off. Keep supplemental choices.
        apply_supplemental_guards(_systems, character_dm=is_dm)
        context["use_inventory"] = bool(_systems.get("inventory"))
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
            mem_sid = str(req.session_id or "").strip()
        context["memory_session_id"] = mem_sid
        if (ctx_data or {}).get("memory_event_id") is not None:
            context["memory_event_id"] = ctx_data.get("memory_event_id")
        else:
            # create_context already bound an id for a session id it just minted.
            # The saved memory_session_id is the one graph rows were stored under.
            context.pop("memory_event_id", None)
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
        if meta.get("memory_self_contained") or ctx_data.get("memory_self_contained"):
            context["memory_self_contained"] = True
        if isinstance((ctx_data or {}).get("nce_active"), list):
            context["nce_active"] = list(ctx_data.get("nce_active") or [])
        if isinstance((ctx_data or {}).get("nce_muted_entries"), dict):
            context["nce_muted_entries"] = dict(ctx_data.get("nce_muted_entries") or {})
        from engine.memory_store import ensure_memory_event_id

        ensure_memory_event_id(context)
        from engine.agenda_manager import hydrate_agendas_for_context

        hydrate_agendas_for_context(context)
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

        _adopt_branch_past(context, session_data.get("turn_log"))

        from engine.memory.policy import enable_event_sourced_mode, is_event_sourced_session
        from engine.memory.replay import hydrate_event_sourced_session, write_checkpoint

        had_ese = is_event_sourced_session(context, meta)
        if is_dm:
            enable_event_sourced_mode(context)
        if had_ese:
            t_mem = time.perf_counter()
            try:
                memory_hydrate_info = hydrate_event_sourced_session(
                    context,
                    save_session_id=str(req.session_id),
                    metadata=meta,
                    target_turn=int(context.get("turn_count") or 0),
                )
            except Exception as ex:
                print(f"[memory] event-sourced replay on load: {ex}")
                raise HTTPException(
                    status_code=500,
                    detail="Could not restore memory for this session.",
                ) from ex
            load_profile_ms["memory_hydrate_ms"] = round((time.perf_counter() - t_mem) * 1000)
            # Older checkpoints omitted the occupancy stamps. The save document
            # still has the site this playthrough already entered.
            if not str(context.get("_encounter_last_location") or "").strip():
                saved_site = str((ctx_data or {}).get("_encounter_last_location") or "").strip()
                if saved_site:
                    context["_encounter_last_location"] = saved_site
            if not isinstance(context.get("_encounter_state"), dict) and isinstance(
                (ctx_data or {}).get("_encounter_state"), dict
            ):
                context["_encounter_state"] = (ctx_data or {}).get("_encounter_state")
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
        try:
            from engine.player_attitude import seed_player_attitudes

            seed_player_attitudes(context)
        except Exception as ex:
            print(f"[API] player attitude seed: {ex}")

        set_game_session_context(context)
        installed = True
        load_profile_ms["state_manager_ms"] = round((time.perf_counter() - t_state) * 1000)
    finally:
        if not installed:
            close_state_manager(state)
    GAME_SESSION["turn_log"] = session_data.get("turn_log", [])
    from engine.turn_numbering import sync_turn_count_from_turn_log

    sync_turn_count_from_turn_log(context, GAME_SESSION["turn_log"])
    GAME_SESSION["session_id"] = req.session_id
    context["session_id"] = str(req.session_id)
    GAME_SESSION["session_label"] = meta.get("label", "")
    GAME_SESSION["latest_turn_runtime"] = None
    if GAME_SESSION["turn_log"]:
        latest_loaded = GAME_SESSION["turn_log"][-1]
        if isinstance(latest_loaded, dict):
            _coerce_latest_runtime(latest_loaded)
    loaded_inf = context.get("inference")
    GAME_SESSION["inference"] = dict(loaded_inf) if isinstance(loaded_inf, dict) else {}
    _apply_document_groq_override(ctx_data if isinstance(ctx_data, dict) else None)
    sync_ui_prefs_into_context()
    # Restore last narrated turn for /good|/bad after reload (snapshot is not persisted).
    try:
        from engine.session_store import latest_narrated_session_turn

        _fb_row = latest_narrated_session_turn(str(req.session_id))
        if _fb_row and str(_fb_row.get("narration_text") or "").strip():
            context["_feedback_snapshot"] = {
                "user_input": _fb_row.get("user_input") or "",
                "narration_text": _fb_row.get("narration_text") or "",
                "turn_no": _fb_row.get("turn_no"),
            }
    except Exception as ex:
        print(f"[session] feedback snapshot restore skipped: {ex}")

    from engine.context.session_hygiene import reconcile_simulation_hygiene

    t_hygiene = time.perf_counter()
    hygiene_report = reconcile_simulation_hygiene(
        context,
        apply=True,
        turn_log=GAME_SESSION.get("turn_log"),
    )
    load_profile_ms["hygiene_ms"] = round((time.perf_counter() - t_hygiene) * 1000)
    if hygiene_report.get("fixes_applied"):
        load_profile_ms["hygiene_fixes"] = hygiene_report["fixes_applied"]

    if is_dm and world_was_placeholder and wn and not world_slug_looks_corrupt(wn):
        meta = {**meta, "world": wn}
        session_data["metadata"] = meta
        try:
            persist_session(session_data, bump_updated_at=False)
        except Exception as ex:
            print(f"[session] repair Character DM world slug: {ex}")

    from engine.context.session_lifecycle import embed_missing_turns

    embed_missing_turns(context)

    t_pkg = time.perf_counter()
    packaged = package_client_turn_log(GAME_SESSION["turn_log"], world_id=play_world)
    load_profile_ms["package_turn_log_ms"] = round((time.perf_counter() - t_pkg) * 1000)

    t_idx = time.perf_counter()
    turn_index = build_turn_index_for_client(
        str(req.session_id),
        GAME_SESSION.get("turn_log") or [],
    )
    load_profile_ms["turn_index_ms"] = round((time.perf_counter() - t_idx) * 1000)

    load_profile_ms["total_ms"] = round((time.perf_counter() - t_total) * 1000)
    if memory_hydrate_info:
        for key in ("cache_hit", "skipped", "reason", "turn"):
            if key in memory_hydrate_info:
                load_profile_ms[f"memory_{key}"] = memory_hydrate_info[key]
    if load_profile_ms["total_ms"] >= 500:
        print(f"[load] profile session={req.session_id} {load_profile_ms}")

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
        "turn_log": packaged["turn_log"],
        "turn_log_pagination": packaged["turn_log_pagination"],
        "turn_index": turn_index,
        "config": state.config,
        "world_state": context.get("world_state") or "",
        "event_log": event_log_restored,
        "chrono": context.get("chrono") or {},
        "session_prefs": context.get("session_prefs") or _default_session_prefs(),
        "global_inventory": context.get("global_inventory") or [],
        "systems": context.get("systems") or {},
        "load_profile_ms": load_profile_ms,
    }
