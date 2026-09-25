from __future__ import annotations

import copy
import logging
import threading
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
    SessionBusyError,
    _rehydrate_runtime_context,
    acquire_session_mutation,
    deepcopy_context,
    release_session_mutation,
)
from api.validators import default_world_slug as _default_world_slug
from api.routers.session_prefs import _default_session_prefs
from engine.turn_drafts import (
    TURN_DRAFT_FIELDS as _TURN_DRAFT_FIELDS,
    active_draft_from_entry as _active_draft_from_entry,
    draft_payload_from_turn_data as _draft_payload_from_turn_data,
    ensure_turn_entry_drafts,
    sync_turn_entry_active_fields as _sync_turn_entry_active_fields,
)

_ensure_turn_entry_drafts = ensure_turn_entry_drafts

logger = logging.getLogger("api.play_runtime")

_PERSIST_FAILURE_LIMIT = 20


def record_persist_failure(
    stage: str,
    turn: Any,
    error: BaseException,
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Log a durable-write failure and keep it visible on the live session."""
    ctx = context if isinstance(context, dict) else GAME_SESSION.get("context")
    try:
        turn_no = int(turn or 0)
    except (TypeError, ValueError):
        turn_no = 0
    entry = {
        "stage": str(stage),
        "turn": turn_no,
        "error": f"{type(error).__name__}: {error}",
        "memory_session_id": str((ctx or {}).get("memory_session_id") or "") if isinstance(ctx, dict) else "",
        "at": datetime.now().isoformat(),
    }
    failures = GAME_SESSION.setdefault("persist_failures", [])
    failures.append(entry)
    del failures[:-_PERSIST_FAILURE_LIMIT]
    logger.error("[persist] %s failed at turn %s", stage, turn_no, exc_info=error)
    return entry


def persist_failures_for(context: Any, *, turn: Optional[int] = None) -> List[Dict[str, Any]]:
    """Failures recorded for ``context``'s memory session (GAME_SESSION outlives loads)."""
    mem_sid = str((context or {}).get("memory_session_id") or "") if isinstance(context, dict) else ""
    out: List[Dict[str, Any]] = []
    for entry in GAME_SESSION.get("persist_failures") or []:
        if not isinstance(entry, dict) or str(entry.get("memory_session_id") or "") != mem_sid:
            continue
        if turn is not None and int(entry.get("turn") or 0) != int(turn):
            continue
        out.append(dict(entry))
    return out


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


def prune_live_turn_log_runtime(turn_log: Any, *, keep_last: Optional[int] = None) -> None:
    """Drop in-RAM rewind snapshots from older live turn_log entries.

    Durable saves already omit ``_runtime``. Live RAM still needs recent
    snapshots for regen and rewind; older entries degrade to history-only.
    """
    if not isinstance(turn_log, list):
        return
    from engine.memory.replay import DENSE_RETENTION_TURNS

    keep = DENSE_RETENTION_TURNS if keep_last is None else int(keep_last)
    if keep < 1:
        keep = 1
    cutoff = max(0, len(turn_log) - keep)
    for i in range(cutoff):
        entry = turn_log[i]
        if isinstance(entry, dict):
            entry.pop("_runtime", None)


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
        log = GAME_SESSION.get("turn_log") or []
        prune_live_turn_log_runtime(log)
        sid = save_session(
            ctx,
            session_id=GAME_SESSION.get("session_id"),
            label=GAME_SESSION.get("session_label"),
            turn_log=sanitize_turn_log_for_persistence(log),
        )
        if not GAME_SESSION.get("session_id"):
            GAME_SESSION["session_id"] = sid
        return sid
    except Exception as ex:
        record_persist_failure("autosave", ctx.get("turn_count") if isinstance(ctx, dict) else 0, ex, ctx)
        return None


_autosave_game_session_turn_log = autosave_game_session_turn_log


def enrich_turn_payload(payload: Dict[str, Any], sid: Optional[str] = None) -> Dict[str, Any]:
    ctx = GAME_SESSION["context"]
    payload["chrono"] = copy.deepcopy(ctx.get("chrono") or {})
    payload["session_prefs"] = copy.deepcopy(ctx.get("session_prefs") or _default_session_prefs())
    payload["scene"] = ctx.get("scene", payload.get("scene", ""))
    try:
        from engine.location_context import scene_display_from_context

        payload["scene_display"] = scene_display_from_context(ctx) or payload.get("scene") or ""
    except Exception:
        payload["scene_display"] = payload.get("scene") or ""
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
        try:
            deferred_payload["active_draft_index"] = int(turn_entry.get("active_draft_index") or 0)
        except (TypeError, ValueError):
            deferred_payload["active_draft_index"] = 0
        launch_deferred_analyst(
            deferred_payload=deferred_payload,
            context_snapshot=deepcopy_context(GAME_SESSION["context"]),
            turn_no=int(payload.get("turn") or payload.get("turn_count") or 0),
        )
    else:
        write_turn_checkpoint(GAME_SESSION["context"])
    return attach_persist_failures(payload, int(turn_entry.get("turn") or 0))


def attach_persist_failures(payload: Dict[str, Any], turn_no: int) -> Dict[str, Any]:
    failures = persist_failures_for(GAME_SESSION.get("context"), turn=turn_no)
    if failures:
        diagnostics = payload.get("diagnostics")
        if not isinstance(diagnostics, dict):
            diagnostics = {}
            payload["diagnostics"] = diagnostics
        diagnostics["persist_failures"] = failures
    return payload


def write_turn_checkpoint(context: Dict[str, Any]) -> bool:
    """Write an interval checkpoint once every writer for the turn has committed."""
    try:
        from engine.memory.replay import maybe_write_checkpoint

        return bool(maybe_write_checkpoint(context))
    except Exception as ex:
        record_persist_failure("checkpoint", (context or {}).get("turn_count"), ex, context)
        return False


_persist_turn_from_data = persist_turn_from_data


def _store_post_analyst_draft_context(
    *,
    turn_no: int,
    draft_index: int,
    live_ctx: Dict[str, Any],
    latest_diag: Dict[str, Any],
) -> None:
    """Persist post-analyst RAM + diagnostics onto ``drafts[draft_index]``.

    The slot is that take's file: write even when another draft is selected.
    """
    turn_log = GAME_SESSION.get("turn_log") or []
    if not turn_log:
        return
    latest = turn_log[-1]
    if int(latest.get("turn") or 0) != int(turn_no):
        return
    drafts = latest.get("drafts")
    if isinstance(drafts, list) and 0 <= draft_index < len(drafts) and isinstance(drafts[draft_index], dict):
        drafts[draft_index]["diagnostics"] = copy.deepcopy(latest_diag)
        try:
            drafts[draft_index]["characters"] = sanitize_characters_for_client(
                live_ctx.get("characters") or [],
                _play_world_id(live_ctx),
                user_character=str(live_ctx.get("user_character") or ""),
                persona_id=str(live_ctx.get("persona_id") or ""),
                memory_isolated=bool(live_ctx.get("memory_isolated")),
                play_context=live_ctx,
            )
        except Exception:
            drafts[draft_index]["characters"] = copy.deepcopy(live_ctx.get("characters") or [])
        if isinstance(live_ctx.get("scene"), str):
            drafts[draft_index]["scene"] = live_ctx.get("scene")
        if "world_state" in live_ctx:
            drafts[draft_index]["world_state"] = copy.deepcopy(live_ctx.get("world_state"))
        if "global_inventory" in live_ctx:
            drafts[draft_index]["global_inventory"] = copy.deepcopy(live_ctx.get("global_inventory"))
        if "chrono" in live_ctx:
            drafts[draft_index]["chrono"] = copy.deepcopy(live_ctx.get("chrono"))

    runtime = latest.get("_runtime")
    if not isinstance(runtime, dict):
        runtime = GAME_SESSION.get("latest_turn_runtime")
    if not isinstance(runtime, dict):
        return
    draft_contexts = runtime.setdefault("draft_contexts", [])
    if not isinstance(draft_contexts, list):
        draft_contexts = []
        runtime["draft_contexts"] = draft_contexts
    while len(draft_contexts) <= draft_index:
        draft_contexts.append({})
    draft_contexts[draft_index] = _context_for_runtime_snapshot(live_ctx)
    latest["_runtime"] = _clone_runtime_dict(runtime)
    GAME_SESSION["latest_turn_runtime"] = runtime
    _sync_turn_entry_active_fields(latest)


def _draft_committed_player_location(analyst_out: Dict[str, Any], live_ctx: Dict[str, Any]) -> bool:
    """True when this draft's ledger actually relocated the session player."""
    from engine.context import get_active_character
    from engine.context.runtime import is_session_player

    ledger = analyst_out.get("ese_ledger") if isinstance(analyst_out, dict) else None
    ops = (ledger or {}).get("applied_ops") if isinstance(ledger, dict) else None
    if not isinstance(ops, list):
        ops = analyst_out.get("extractions") if isinstance(analyst_out, dict) else None
    if not isinstance(ops, list):
        return False
    for op in ops:
        if not isinstance(op, dict) or not op.get("committed"):
            continue
        if str(op.get("type") or "").strip().lower() != "attribute":
            continue
        if str(op.get("attribute") or "").strip() != "location.current":
            continue
        name = str(op.get("entity") or "").strip()
        if not name:
            continue
        char = get_active_character(live_ctx, name)
        if char and is_session_player(char, live_ctx):
            return True
    return False


def replace_turn_analyst_ledger(
    *,
    live_ctx: Dict[str, Any],
    ese_ledger: Dict[str, Any],
    turn_no: int,
) -> bool:
    """Purge same-turn durable writes, then persist ``ese_ledger`` for turn ``turn_no``."""
    from engine.ese_apply import persist_applied_ese_ops
    from engine.memory.replay import purge_session_memory_at_turn
    from engine.memory_store import ensure_memory_event_id

    if not isinstance(live_ctx, dict):
        return False
    try:
        persisted_sid = ensure_memory_event_id(live_ctx)
        purge_session_memory_at_turn(int(persisted_sid), int(turn_no))
        persist_applied_ese_ops(
            ese_ledger if isinstance(ese_ledger, dict) else {},
            live_ctx,
            session_id=persisted_sid,
            turn_number=int(turn_no),
            push_character_vitals=True,
        )
        return True
    except Exception as ex:
        record_persist_failure("replace_turn_ledger", turn_no, ex, live_ctx)
        return False


def launch_deferred_analyst(deferred_payload: Dict[str, Any], context_snapshot: Dict[str, Any], turn_no: int) -> None:
    from api.state import current_analyst_generation, mark_analyst_busy, mark_analyst_idle

    launch_session_id = GAME_SESSION.get("session_id")
    launch_memory_sid = str(context_snapshot.get("memory_session_id") or "")
    launch_generation = current_analyst_generation()
    launch_regen_nonce = str(context_snapshot.get("_regen_nonce") or "")
    try:
        launch_draft_index = int(deferred_payload.get("active_draft_index") or 0)
    except (TypeError, ValueError):
        launch_draft_index = 0

    job_id = mark_analyst_busy(
        draft_index=launch_draft_index,
        generation=launch_generation,
    )

    def _still_same_session(live_ctx: Any) -> bool:
        """Guard against the session being swapped or rewound while the analyst ran."""
        if not isinstance(live_ctx, dict):
            return False
        if GAME_SESSION.get("session_id") != launch_session_id:
            return False
        return str(live_ctx.get("memory_session_id") or "") == launch_memory_sid

    def _identity_allows_slot_write(live_ctx: Any) -> bool:
        """True when this job may still fill ``drafts[launch_draft_index]``.

        Draft select does not bump generation, so a switched-away extract can
        land on its own slot. Regen/rewind/new-turn still abort the job.
        """
        if not _still_same_session(live_ctx):
            return False
        if current_analyst_generation() != launch_generation:
            return False
        if int(live_ctx.get("turn_count") or 0) != int(turn_no):
            return False
        if str(live_ctx.get("_regen_nonce") or "") != launch_regen_nonce:
            return False
        turn_log = GAME_SESSION.get("turn_log") or []
        if turn_log:
            latest = turn_log[-1]
            if int(latest.get("turn") or 0) != int(turn_no):
                return False
            drafts = latest.get("drafts")
            if isinstance(drafts, list) and drafts:
                if not (0 <= launch_draft_index < len(drafts)):
                    return False
        return True

    def _identity_allows_commit(live_ctx: Any) -> bool:
        if not _identity_allows_slot_write(live_ctx):
            return False
        turn_log = GAME_SESSION.get("turn_log") or []
        if turn_log:
            latest = turn_log[-1]
            if int(latest.get("turn") or 0) == int(turn_no):
                try:
                    live_draft = int(latest.get("active_draft_index") or 0)
                except (TypeError, ValueError):
                    live_draft = 0
                if live_draft != launch_draft_index:
                    return False
        return True

    def _worker():
        checkpoint_ctx = None
        try:
            from engine.analyst import execute_analyst_pipeline
            from engine.llm_router import make_analyst_ask_fns, make_classifier_ask_fns
            from engine.ese_apply import apply_ghost_commands_after_analyst, persist_applied_ese_ops
            from engine.memory.replay import purge_session_memory_at_turn, purge_session_memory_after_turn
            from engine.memory_store import (
                ensure_memory_event_id,
            )

            live_at_start = GAME_SESSION.get("context")
            if not _identity_allows_slot_write(live_at_start):
                return

            pipeline_scene = str(context_snapshot.get("scene") or "").strip()

            routing_cfg = deferred_payload.get("routing_config")
            message = str(deferred_payload.get("message") or "").strip()
            memory_sid = str(deferred_payload.get("memory_session_id") or "").strip()
            run_sandbox_only = bool(deferred_payload.get("run_sandbox_only"))
            is_character_dm = bool(deferred_payload.get("is_character_dm"))
            ghost_commands = list(deferred_payload.get("pending_ghost_commands") or [])

            analyst_usage: Dict[str, Any] = {}
            _routed_ask_fn = make_analyst_ask_fns(routing_cfg, usage=analyst_usage)
            _classifier_ask_fn = make_classifier_ask_fns(routing_cfg, usage=analyst_usage)

            analyst_out = execute_analyst_pipeline(
                message,
                context_snapshot,
                _routed_ask_fn,
                classifier_ask_fn=_classifier_ask_fn,
                persist_changes=False,
                intent_plan=str(deferred_payload.get("intent_plan") or ""),
            )
            analyst_out = dict(analyst_out)
            # Deferred work is off the request path, so its spend is otherwise invisible.
            analyst_out["analyst_tokens"] = analyst_usage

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
            from engine.pipeline.dpr import sync_combat_active_after_analyst

            sync_combat_active_after_analyst(
                context_snapshot,
                [e for e in (analyst_out.get("extractions") or []) if e.get("committed")],
            )
            sandbox_out = None
            persist_ok = False
            latest_diag: Optional[Dict[str, Any]] = None

            # Live GAME_SESSION writes stay off the LLM path and take the mutation
            # guard so a turn that waited for idle cannot interleave the merge.
            try:
                acquire_session_mutation(
                    "deferred analyst",
                    blocking=True,
                    timeout=30.0,
                )
            except SessionBusyError:
                return

            try:
                live_ctx = GAME_SESSION.get("context")
                persist_ok = False
                persisted_sid = None
                if _identity_allows_commit(live_ctx):
                    persist_ok = True
                    try:
                        ese_ledger = analyst_out.get("ese_ledger") or {}
                        persisted_sid = ensure_memory_event_id(live_ctx)
                        purge_session_memory_at_turn(int(persisted_sid), int(turn_no))
                        persist_applied_ese_ops(
                            ese_ledger,
                            context_snapshot,
                            session_id=persisted_sid,
                            turn_number=int(turn_no),
                            push_character_vitals=True,
                        )
                    except Exception as ex:
                        persist_ok = False
                        record_persist_failure("deferred_ese_persist", turn_no, ex, live_ctx)
                        if persisted_sid is not None:
                            # The purge may have dropped post-sync vitals for this turn.
                            try:
                                persist_applied_ese_ops(
                                    {},
                                    live_ctx,
                                    session_id=persisted_sid,
                                    turn_number=int(turn_no),
                                    push_character_vitals=True,
                                )
                            except Exception as repush_ex:
                                record_persist_failure("deferred_vitals_repush", turn_no, repush_ex, live_ctx)
                    if persist_ok and not _identity_allows_commit(GAME_SESSION.get("context")):
                        persist_ok = False
                        if persisted_sid is not None:
                            try:
                                purge_session_memory_after_turn(int(persisted_sid), int(turn_no) - 1)
                            except Exception as ex:
                                record_persist_failure("deferred_identity_purge", turn_no, ex, live_ctx)
                    if persist_ok and _identity_allows_commit(GAME_SESSION.get("context")):
                        live_ctx = GAME_SESSION.get("context")
                        checkpoint_ctx = live_ctx
                        merge_character_roster_from_snapshot(
                            live_ctx,
                            context_snapshot,
                            turn_no=int(turn_no),
                        )
                        if pipeline_scene and not _draft_committed_player_location(
                            analyst_out, live_ctx
                        ):
                            live_ctx["scene"] = pipeline_scene
                            context_snapshot["scene"] = pipeline_scene
                        snap_mutes = context_snapshot.get("nce_muted_entries")
                        if isinstance(snap_mutes, dict) and snap_mutes:
                            from engine.nce.session_overrides import merge_mute_maps

                            live_ctx["nce_muted_entries"] = merge_mute_maps(
                                live_ctx.get("nce_muted_entries"), snap_mutes
                            )
                        if is_character_dm:
                            try:
                                from engine.dm_sandbox import maybe_mint_sandbox_location, maybe_promote_sandbox_lore

                                sandbox_out = maybe_promote_sandbox_lore(
                                    live_ctx, list(analyst_out.get("extractions") or [])
                                )
                                scene_label = str(live_ctx.get("scene") or "").strip()
                                if scene_label:
                                    maybe_mint_sandbox_location(live_ctx, scene_label)
                                for ext in analyst_out.get("extractions") or []:
                                    if not isinstance(ext, dict) or not ext.get("committed"):
                                        continue
                                    if str(ext.get("attribute") or "") == "location.current":
                                        maybe_mint_sandbox_location(live_ctx, str(ext.get("new_value") or ""))
                            except Exception as ex:
                                sandbox_out = {"error": str(ex)}
                        try:
                            autosave_game_session_turn_log()
                        except Exception as ex:
                            record_persist_failure("deferred_autosave", turn_no, ex, live_ctx)

                latest_diag = {
                    "analyst_pipeline": analyst_out,
                    "ghost_fallback_applied": ghost_applied,
                    "vitals_applied": analyst_out.get("vitals_applied") or {},
                }
                if sandbox_out is not None:
                    latest_diag["sandbox_lore"] = sandbox_out
                if persist_ok:
                    latest_diag["deferred_state_merged"] = True
                    ap = dict(latest_diag.get("analyst_pipeline") or {})
                    ap["deferred_state_merged"] = True
                    latest_diag["analyst_pipeline"] = ap
                    analyst_identity = "sandbox" if run_sandbox_only else "world"
                    from engine.pipeline import patch_turn_rail_analyst

                    patch_turn_rail_analyst(latest_diag, analyst_identity)

                if _identity_allows_slot_write(GAME_SESSION.get("context")):
                    live_now = GAME_SESSION.get("context")
                    slot_ctx = live_now if persist_ok and isinstance(live_now, dict) else context_snapshot
                    _store_post_analyst_draft_context(
                        turn_no=int(turn_no),
                        draft_index=launch_draft_index,
                        live_ctx=slot_ctx if isinstance(slot_ctx, dict) else context_snapshot,
                        latest_diag=latest_diag,
                    )
                    if persist_ok:
                        turn_log = GAME_SESSION.get("turn_log") or []
                        if turn_log:
                            latest = turn_log[-1]
                            if int(latest.get("turn") or 0) == int(turn_no):
                                latest["diagnostics"] = latest_diag
                    else:
                        try:
                            autosave_game_session_turn_log()
                        except Exception as ex:
                            record_persist_failure("deferred_slot_autosave", turn_no, ex, context_snapshot)
            finally:
                release_session_mutation()

        except Exception as ex:
            record_persist_failure("deferred_analyst", turn_no, ex, context_snapshot)
        finally:
            try:
                if checkpoint_ctx is not None and _identity_allows_commit(checkpoint_ctx):
                    write_turn_checkpoint(checkpoint_ctx)
            finally:
                mark_analyst_idle(job_id)

    try:
        threading.Thread(target=_worker, daemon=True).start()
    except Exception:
        mark_analyst_idle(job_id)
        raise


_launch_deferred_analyst = launch_deferred_analyst
