from __future__ import annotations

import copy
import threading
import traceback
from datetime import datetime
from typing import Any, Dict, List, Optional

from engine.context import save_session
from engine.roster_merge import merge_character_roster_from_snapshot

from api.init_runtime import (
    _play_world_id,
    sanitize_characters_for_client,
)
from api.state import (
    GAME_SESSION,
    GLOBAL_STATUS,
    _rehydrate_runtime_context,
    deepcopy_context,
)
from api.validators import default_world_slug as _default_world_slug

_TURN_DRAFT_FIELDS = (
    "scene",
    "panels",
    "narration_text",
    "characters",
    "world_state",
    "music_mood",
    "api_status",
    "tokens",
    "turn_count",
    "event_log",
    "diagnostics",
    "chrono",
    "global_inventory",
)


def _draft_payload_from_turn_data(turn_data: Dict[str, Any]) -> Dict[str, Any]:
    return {k: copy.deepcopy(turn_data.get(k)) for k in _TURN_DRAFT_FIELDS}


def _active_draft_from_entry(turn_entry: Dict[str, Any]) -> tuple[Optional[Dict[str, Any]], int]:
    drafts = turn_entry.get("drafts")
    if not isinstance(drafts, list) or not drafts:
        return None, 0
    idx = int(turn_entry.get("active_draft_index") or 0)
    if idx < 0:
        idx = 0
    if idx >= len(drafts):
        idx = len(drafts) - 1
    turn_entry["active_draft_index"] = idx
    return drafts[idx], idx


def _sync_turn_entry_active_fields(turn_entry: Dict[str, Any]) -> None:
    active_draft, _idx = _active_draft_from_entry(turn_entry)
    if not active_draft:
        return
    for field in _TURN_DRAFT_FIELDS:
        turn_entry[field] = copy.deepcopy(active_draft.get(field))


def ensure_turn_entry_drafts(turn_entry: Dict[str, Any]) -> None:
    """Bootstrap / legacy turns may only have top-level panels - promote to editable drafts."""
    if isinstance(turn_entry.get("drafts"), list) and turn_entry["drafts"]:
        return
    panels = turn_entry.get("panels")
    if not isinstance(panels, list) or not panels:
        return
    turn_entry["drafts"] = [
        {
            "panels": copy.deepcopy(panels),
            "scene": str(turn_entry.get("scene") or ""),
        }
    ]
    turn_entry["active_draft_index"] = 0
    _sync_turn_entry_active_fields(turn_entry)


_ensure_turn_entry_drafts = ensure_turn_entry_drafts


def _context_for_runtime_snapshot(ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Persistable context slice for turn runtime (no live sqlite handles)."""
    if not isinstance(ctx, dict):
        return {}
    sm = ctx.get("state_manager")
    world_name = _default_world_slug()
    if sm is not None and hasattr(sm, "world_name") and str(sm.world_name or "").strip():
        world_name = str(sm.world_name).strip()
    elif isinstance(ctx.get("_rehydrate_world"), str) and ctx["_rehydrate_world"].strip():
        world_name = ctx["_rehydrate_world"].strip()
    stripped = {k: v for k, v in ctx.items() if k != "state_manager"}
    out = copy.deepcopy(stripped)
    out["_rehydrate_world"] = world_name
    return out


def _build_runtime_snapshot(
    *,
    turn_no: int,
    user_input: str,
    pre_context: Dict[str, Any],
    draft_contexts: list[Dict[str, Any]],
    degraded: bool = False,
) -> Dict[str, Any]:
    return {
        "turn": int(turn_no),
        "user_input": str(user_input or ""),
        "pre_context": _context_for_runtime_snapshot(pre_context),
        "draft_contexts": [_context_for_runtime_snapshot(c) for c in draft_contexts if isinstance(c, dict)],
        "degraded": bool(degraded),
    }


def _assistant_plain_from_panels(panels: Any) -> str:
    """Serialize panel list into a single string suitable for <history> tail repair."""
    lines: list[str] = []
    if not isinstance(panels, list):
        return ""
    for p in panels:
        if not isinstance(p, dict):
            continue
        t = str(p.get("type") or "")
        txt = str(p.get("text") or "").strip()
        if t == "user_action":
            continue
        if not txt and t not in ("system", "sys_event"):
            continue
        if t == "dialogue":
            sp = str(p.get("speaker") or "NPC").strip()
            lines.append(f'{sp}: "{txt}"')
        elif t == "thought":
            sp = str(p.get("speaker") or "").strip()
            if sp:
                lines.append(f"{sp}: '{txt}'")
            else:
                lines.append(f"'{txt}'")
        elif t in ("narration", "explanation"):
            lines.append(txt)
        elif t in ("impact", "exclamation"):
            lines.append(txt)
        elif t in ("system", "sys_event"):
            lines.append(f"[system] {txt}")
    return "\n\n".join(lines)


_PROMPT_DUMP_KEYS = ("narration_prompt", "prompt_blocks", "system_prompt")


def _strip_prompt_dumps(obj: Any) -> None:
    if not isinstance(obj, dict):
        return
    for key in _PROMPT_DUMP_KEYS:
        obj.pop(key, None)
    diagnostics = obj.get("diagnostics")
    if isinstance(diagnostics, dict):
        for key in _PROMPT_DUMP_KEYS:
            diagnostics.pop(key, None)
    drafts = obj.get("drafts")
    if isinstance(drafts, list):
        for draft in drafts:
            _strip_prompt_dumps(draft)


def sanitize_turn_log_for_persistence(turn_log: list[Dict[str, Any]]) -> list[Dict[str, Any]]:
    """Drop prompt dumps and rewind snapshots from the durable turn log.

    Player-visible diagnostics summaries (retrieval, waterfall, analyst_pipeline)
    stay. ``_runtime`` is reconstructed from the live session on load.
    """
    sanitized: list[Dict[str, Any]] = []
    for entry in turn_log or []:
        if not isinstance(entry, dict):
            continue
        row = copy.deepcopy(entry)
        row.pop("_runtime", None)
        _strip_prompt_dumps(row)
        sanitized.append(row)
    return sanitized


_sanitize_turn_log_for_persistence = sanitize_turn_log_for_persistence


def _context_has_valid_state_manager(ctx: Dict[str, Any]) -> bool:
    if not isinstance(ctx, dict):
        return False
    sm = ctx.get("state_manager")
    return sm is not None and hasattr(sm, "config")


def _clone_runtime_dict(runtime: Dict[str, Any]) -> Dict[str, Any]:
    """Copy a turn runtime blob without deep-copying sqlite-backed state managers."""
    if not isinstance(runtime, dict):
        return {}
    return {
        "turn": int(runtime.get("turn") or 0),
        "user_input": str(runtime.get("user_input") or ""),
        "pre_context": _context_for_runtime_snapshot(runtime.get("pre_context") or {}),
        "draft_contexts": [
            _context_for_runtime_snapshot(c)
            for c in (runtime.get("draft_contexts") or [])
            if isinstance(c, dict)
        ],
        "degraded": bool(runtime.get("degraded")),
    }


def _runtime_is_usable(runtime: Dict[str, Any]) -> bool:
    if not isinstance(runtime, dict):
        return False
    pre_ctx = runtime.get("pre_context")
    draft_ctxs = runtime.get("draft_contexts")
    if not isinstance(pre_ctx, dict) or not isinstance(draft_ctxs, list) or not draft_ctxs:
        return False
    if not _context_has_valid_state_manager(pre_ctx):
        return False
    for c in draft_ctxs:
        if not isinstance(c, dict) or not _context_has_valid_state_manager(c):
            return False
    return True


def coerce_latest_runtime(latest_entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    latest_turn_no = int(latest_entry.get("turn") or 0)
    runtime = GAME_SESSION.get("latest_turn_runtime")
    if isinstance(runtime, dict) and int(runtime.get("turn") or -1) == latest_turn_no and _runtime_is_usable(runtime):
        return runtime

    entry_runtime = latest_entry.get("_runtime")
    if isinstance(entry_runtime, dict) and int(entry_runtime.get("turn") or -1) == latest_turn_no:
        cloned = _build_runtime_snapshot(
            turn_no=latest_turn_no,
            user_input=str(entry_runtime.get("user_input") or latest_entry.get("user_input") or ""),
            pre_context=entry_runtime.get("pre_context") if isinstance(entry_runtime.get("pre_context"), dict) else {},
            draft_contexts=entry_runtime.get("draft_contexts") if isinstance(entry_runtime.get("draft_contexts"), list) else [],
            degraded=bool(entry_runtime.get("degraded")),
        )
        if isinstance(cloned.get("pre_context"), dict):
            cloned["pre_context"] = _rehydrate_runtime_context(cloned["pre_context"])
        if isinstance(cloned.get("draft_contexts"), list):
            cloned["draft_contexts"] = [
                _rehydrate_runtime_context(dc)
                for dc in cloned["draft_contexts"]
                if isinstance(dc, dict)
            ]
        if _runtime_is_usable(cloned):
            GAME_SESSION["latest_turn_runtime"] = cloned
            return cloned

    drafts = latest_entry.get("drafts")
    if not isinstance(drafts, list) or not drafts:
        return None

    current_ctx = deepcopy_context(GAME_SESSION.get("context") or {})
    fallback = _build_runtime_snapshot(
        turn_no=latest_turn_no,
        user_input=str(latest_entry.get("user_input") or ""),
        pre_context=current_ctx,
        draft_contexts=[_context_for_runtime_snapshot(current_ctx) for _ in range(len(drafts))],
        degraded=True,
    )
    latest_entry["_runtime"] = _clone_runtime_dict(fallback)
    GAME_SESSION["latest_turn_runtime"] = fallback
    return fallback


_coerce_latest_runtime = coerce_latest_runtime


def public_turn_payload(turn_entry: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(turn_entry)
    out.pop("_runtime", None)
    _sync_turn_entry_active_fields(out)
    drafts = out.get("drafts")
    if isinstance(drafts, list):
        out["drafts"] = [
            {k: copy.deepcopy(d.get(k)) for k in _TURN_DRAFT_FIELDS}
            for d in drafts
            if isinstance(d, dict)
        ]
        out["draft_count"] = len(out["drafts"])
    else:
        out["draft_count"] = 0
    return out


_public_turn_payload = public_turn_payload


def autosave_game_session_turn_log() -> Optional[str]:
    try:
        ctx = GAME_SESSION["context"]
    except KeyError:
        return None
    try:
        sid = save_session(
            ctx,
            session_id=GAME_SESSION.get("session_id"),
            label=GAME_SESSION.get("session_label"),
            turn_log=sanitize_turn_log_for_persistence(GAME_SESSION.get("turn_log", [])),
        )
        if not GAME_SESSION.get("session_id"):
            GAME_SESSION["session_id"] = sid
        return sid
    except Exception as ex:
        print(f"[API] Auto-save error: {ex}")
        print(traceback.format_exc())
        return None


_autosave_game_session_turn_log = autosave_game_session_turn_log


def _default_session_prefs() -> Dict[str, Any]:
    return {
        "chapter_turns": 20,
        "chapter_names": {},
        "weather": "",
        "temp": "",
        "narration_verbosity": "normal",
    }


def enrich_turn_payload(payload: Dict[str, Any], sid: Optional[str] = None) -> Dict[str, Any]:
    ctx = GAME_SESSION["context"]
    payload["chrono"] = copy.deepcopy(ctx.get("chrono") or {})
    payload["session_prefs"] = copy.deepcopy(ctx.get("session_prefs") or _default_session_prefs())
    payload["scene"] = ctx.get("scene", payload.get("scene", ""))
    payload["turn_count"] = ctx.get("turn_count", payload.get("turn", 0))
    if "characters" in payload:
        payload["characters"] = sanitize_characters_for_client(
            payload.get("characters") or [],
            _play_world_id(ctx),
            user_character=str(ctx.get("user_character") or ""),
            persona_id=str(ctx.get("persona_id") or ""),
            memory_isolated=bool(ctx.get("memory_isolated")),
            play_context=ctx,
        )
    if sid:
        payload["session_id"] = sid
    return payload


_enrich_turn_payload = enrich_turn_payload


def persist_turn_from_data(
    user_input: str,
    turn_data: Dict[str, Any],
    pre_turn_context: Dict[str, Any],
    *,
    continuation: bool = False,
) -> Dict[str, Any]:
    deferred_payload = None
    diagnostics = turn_data.get("diagnostics")
    if isinstance(diagnostics, dict):
        deferred_payload = copy.deepcopy(diagnostics.pop("_deferred_analyst_payload", None))

    if "api_status" in turn_data:
        GLOBAL_STATUS["groq"] = turn_data["api_status"]
    if "error" in turn_data:
        return {"error": turn_data["error"], "diagnostics": turn_data.get("diagnostics")}

    command_mode = bool((turn_data.get("diagnostics") or {}).get("command_mode"))
    turn_entry = {
        "turn": GAME_SESSION["context"].get("turn_count", 0),
        "user_input": "" if continuation else user_input,
        "continuation": bool(continuation),
        "scene": turn_data.get("scene", ""),
        "timestamp": datetime.now().isoformat(),
    }
    if command_mode:
        turn_entry.update(
            {
                "panels": copy.deepcopy(turn_data.get("panels", [])),
                "diagnostics": copy.deepcopy(turn_data.get("diagnostics", {})),
            }
        )
        GAME_SESSION["latest_turn_runtime"] = None
    else:
        draft0 = _draft_payload_from_turn_data(turn_data)
        turn_entry["drafts"] = [draft0]
        turn_entry["active_draft_index"] = 0
        _sync_turn_entry_active_fields(turn_entry)
        runtime_snapshot = _build_runtime_snapshot(
            turn_no=int(turn_entry.get("turn") or 0),
            user_input=user_input,
            pre_context=pre_turn_context,
            draft_contexts=[_context_for_runtime_snapshot(GAME_SESSION["context"])],
            degraded=False,
        )
        turn_entry["_runtime"] = _clone_runtime_dict(runtime_snapshot)
        GAME_SESSION["latest_turn_runtime"] = runtime_snapshot
    GAME_SESSION.setdefault("turn_log", []).append(turn_entry)

    sid = autosave_game_session_turn_log()
    payload = public_turn_payload(turn_entry)
    payload = enrich_turn_payload(payload, sid)
    if deferred_payload:
        # The checkpoint must include the analyst's writes for this turn. Replay skips the
        # ledger at or below the checkpoint turn, so checkpointing before the deferred
        # analyst commits would drop its effects permanently.
        launch_deferred_analyst(
            deferred_payload=deferred_payload,
            context_snapshot=deepcopy_context(GAME_SESSION["context"]),
            turn_no=int(payload.get("turn") or payload.get("turn_count") or 0),
        )
    else:
        write_turn_checkpoint(GAME_SESSION["context"])
    return payload


def write_turn_checkpoint(context: Dict[str, Any]) -> bool:
    """Write an interval checkpoint once every writer for the turn has committed."""
    try:
        from engine.memory_replay import maybe_write_checkpoint

        return bool(maybe_write_checkpoint(context))
    except Exception as ex:
        print(f"[memory] checkpoint: {ex}")
        return False


_persist_turn_from_data = persist_turn_from_data


def launch_deferred_analyst(deferred_payload: Dict[str, Any], context_snapshot: Dict[str, Any], turn_no: int) -> None:
    launch_session_id = GAME_SESSION.get("session_id")
    launch_memory_sid = str(context_snapshot.get("memory_session_id") or "")

    def _still_same_session(live_ctx: Any) -> bool:
        """Guard against the session being swapped or rewound while the analyst ran."""
        if not isinstance(live_ctx, dict):
            return False
        if GAME_SESSION.get("session_id") != launch_session_id:
            return False
        return str(live_ctx.get("memory_session_id") or "") == launch_memory_sid

    def _worker():
        checkpoint_ctx = None
        try:
            from engine.analyst import execute_analyst_pipeline
            from engine.agenda_manager import tick_agendas
            from engine.analyst_routing import make_analyst_ask_fns, make_classifier_ask_fns
            from engine.ese_apply import apply_ghost_commands_after_analyst
            from engine.memory_store import push_state_to_db, world_id_from_context

            live_at_start = GAME_SESSION.get("context")
            if not _still_same_session(live_at_start):
                return

            routing_cfg = deferred_payload.get("routing_config")
            message = str(deferred_payload.get("message") or "").strip()
            memory_sid = str(deferred_payload.get("memory_session_id") or "").strip()
            run_sandbox_only = bool(deferred_payload.get("run_sandbox_only"))
            is_character_dm = bool(deferred_payload.get("is_character_dm"))
            ghost_commands = list(deferred_payload.get("pending_ghost_commands") or [])

            _routed_ask_fn = make_analyst_ask_fns(routing_cfg)
            _classifier_ask_fn = make_classifier_ask_fns(routing_cfg)

            analyst_out = execute_analyst_pipeline(
                message,
                context_snapshot,
                _routed_ask_fn,
                classifier_ask_fn=_classifier_ask_fn,
                persist_changes=not run_sandbox_only,
                intent_plan=str(deferred_payload.get("intent_plan") or ""),
            )

            vitals_map: Dict[str, set] = {}
            for ent, kinds in (analyst_out.get("vitals_applied") or {}).items():
                vitals_map[str(ent).strip().lower()] = set(kinds)
            ghost_applied, vitals_map = apply_ghost_commands_after_analyst(
                ghost_commands,
                context_snapshot,
                vitals_map,
            )
            analyst_out = dict(analyst_out)
            analyst_out["ghost_fallback_applied"] = ghost_applied
            analyst_out["vitals_applied"] = {k: sorted(v) for k, v in vitals_map.items()}
            agenda_out = []
            sandbox_out = None

            if is_character_dm:
                try:
                    from engine.dm_sandbox import maybe_promote_sandbox_lore

                    sandbox_out = maybe_promote_sandbox_lore(
                        context_snapshot, list(analyst_out.get("extractions") or [])
                    )
                except Exception as ex:
                    sandbox_out = {"error": str(ex)}

            if tick_agendas and not run_sandbox_only:
                try:
                    agenda_out = tick_agendas(memory_sid, context_snapshot, _routed_ask_fn)
                except Exception:
                    agenda_out = []

            live_ctx = GAME_SESSION.get("context")
            state_merged = False
            if _still_same_session(live_ctx):
                checkpoint_ctx = live_ctx
                state_merged = merge_character_roster_from_snapshot(
                    live_ctx,
                    context_snapshot,
                    turn_no=int(turn_no),
                )
                snap_mutes = context_snapshot.get("nce_muted_entries")
                if isinstance(snap_mutes, dict) and snap_mutes:
                    from engine.nce.session_overrides import merge_mute_maps

                    live_ctx["nce_muted_entries"] = merge_mute_maps(
                        live_ctx.get("nce_muted_entries"), snap_mutes
                    )
                if not run_sandbox_only:
                    mem_isolated = bool(live_ctx.get("memory_isolated"))
                    if not mem_isolated:
                        for char in live_ctx.get("characters") or []:
                            try:
                                push_state_to_db(
                                    char,
                                    session_id=live_ctx.get("memory_session_id"),
                                    turn_number=int(turn_no),
                                    world_id=world_id_from_context(live_ctx),
                                )
                            except Exception as ex:
                                print(f"[analyst] deferred push_state_to_db: {ex}")
                    try:
                        autosave_game_session_turn_log()
                    except Exception as ex:
                        print(f"[analyst] deferred autosave: {ex}")

            turn_log = GAME_SESSION.get("turn_log") or []
            if turn_log:
                latest = turn_log[-1]
                latest_turn = int(latest.get("turn") or 0)
                if latest_turn == int(turn_no):
                    latest_diag = dict(latest.get("diagnostics") or {})
                    latest_diag["analyst_pipeline"] = analyst_out
                    latest_diag["agenda_tick"] = agenda_out
                    latest_diag["ghost_fallback_applied"] = ghost_applied
                    latest_diag["vitals_applied"] = analyst_out.get("vitals_applied") or {}
                    if sandbox_out is not None:
                        latest_diag["sandbox_lore"] = sandbox_out
                    if state_merged:
                        latest_diag["deferred_state_merged"] = True
                    latest["diagnostics"] = latest_diag
                    drafts = latest.get("drafts")
                    idx = int(latest.get("active_draft_index") or 0)
                    if isinstance(drafts, list) and 0 <= idx < len(drafts) and isinstance(drafts[idx], dict):
                        drafts[idx]["diagnostics"] = copy.deepcopy(latest_diag)
        except Exception as ex:
            print(f"[analyst] deferred worker failed: {ex}")
        finally:
            if checkpoint_ctx is not None and _still_same_session(checkpoint_ctx):
                write_turn_checkpoint(checkpoint_ctx)

    threading.Thread(target=_worker, daemon=True).start()


_launch_deferred_analyst = launch_deferred_analyst
