from __future__ import annotations

import copy
import logging
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional

from engine.context import save_session
from engine.roster_merge import merge_character_roster_from_snapshot

from api.context_validators import context_has_valid_state_manager as _context_has_valid_state_manager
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
    refresh_pins_frozen_on_context,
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
from engine.turn_numbering import next_story_turn_number, sync_turn_count_from_turn_log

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


_PROMPT_DUMP_KEYS = ("narration_prompt", "decision_prompt", "prompt_blocks", "system_prompt")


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
    """Drop prompt dumps from the durable turn log; keep per-draft runtime snapshots.

    Recent turns still carrying ``_runtime`` in live RAM (see ``prune_live_turn_log_runtime``)
    are written to disk so load/regen/draft-select can restore slots without guessing
    from live context alone.
    """
    sanitized: list[Dict[str, Any]] = []
    for entry in turn_log or []:
        if not isinstance(entry, dict):
            continue
        row = copy.deepcopy(entry)
        runtime = row.pop("_runtime", None)
        if isinstance(runtime, dict) and runtime:
            row["_runtime"] = _sanitize_runtime_for_persistence(runtime)
        _strip_prompt_dumps(row)
        sanitized.append(row)
    return sanitized


def _sanitize_runtime_for_persistence(runtime: Dict[str, Any]) -> Dict[str, Any]:
    """Disk-safe runtime blob (no state_manager handles, no prompt dumps)."""
    if not isinstance(runtime, dict):
        return {}
    out = _clone_runtime_dict(runtime)
    _strip_prompt_dumps(out)
    pre = out.get("pre_context")
    if isinstance(pre, dict):
        _strip_prompt_dumps(pre)
    for ctx in out.get("draft_contexts") or []:
        if isinstance(ctx, dict):
            _strip_prompt_dumps(ctx)
    return out


def _flush_latest_runtime_to_turn_log() -> None:
    """Mirror ``latest_turn_runtime`` onto the latest turn_log row before autosave."""
    log = GAME_SESSION.get("turn_log") or []
    if not log:
        return
    runtime = GAME_SESSION.get("latest_turn_runtime")
    if not isinstance(runtime, dict):
        return
    latest = log[-1]
    if not isinstance(latest, dict):
        return
    try:
        if int(latest.get("turn") or 0) != int(runtime.get("turn") or -1):
            return
    except (TypeError, ValueError):
        return
    latest["_runtime"] = _clone_runtime_dict(runtime)


_sanitize_turn_log_for_persistence = sanitize_turn_log_for_persistence


def prune_live_turn_log_runtime(turn_log: Any, *, keep_last: Optional[int] = None) -> None:
    """Drop in-RAM ``_runtime`` from older turn_log entries before autosave.

    The latest ``keep_last`` rows keep snapshots for regen; autosave persists those
    blobs on disk. Older rows rely on ``drafts[i]`` fields + coerce rebuild.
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


_DRAFT_RUNTIME_OVERLAY_FIELDS = (
    "characters",
    "scene",
    "world_state",
    "global_inventory",
    "chrono",
    "music_mood",
    "turn_count",
    "event_log",
)


def _rebuild_draft_context_from_entry(
    draft: Optional[Dict[str, Any]],
    *,
    pre_context: Dict[str, Any],
    fallback_ctx: Dict[str, Any],
    stored_runtime_ctx: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Rebuild one draft slot when ``_runtime`` was pruned or state managers are stale.

    Never clone the *active* live context into every draft index — that erases
    per-take roster/scene stored on ``drafts[i]`` and ``draft_contexts[i]``.
    """
    if isinstance(stored_runtime_ctx, dict) and stored_runtime_ctx:
        base = _context_for_runtime_snapshot(stored_runtime_ctx)
    elif isinstance(pre_context, dict) and pre_context:
        base = _context_for_runtime_snapshot(pre_context)
    else:
        base = _context_for_runtime_snapshot(fallback_ctx)
    snap = copy.deepcopy(base)
    if not isinstance(draft, dict):
        return snap
    for key in _DRAFT_RUNTIME_OVERLAY_FIELDS:
        if key not in draft:
            continue
        val = draft.get(key)
        if val is None:
            continue
        snap[key] = copy.deepcopy(val)
    return snap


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
    pre_seed = None
    entry_runtime = latest_entry.get("_runtime")
    if isinstance(entry_runtime, dict) and isinstance(entry_runtime.get("pre_context"), dict):
        pre_seed = entry_runtime.get("pre_context")
    if pre_seed is None and latest_turn_no > 1:
        from engine.timeline_ops import post_turn_snapshot_from_entry

        turn_log = GAME_SESSION.get("turn_log") or []
        for entry in turn_log:
            if not isinstance(entry, dict):
                continue
            if int(entry.get("turn") or 0) == latest_turn_no - 1:
                prev_snap = post_turn_snapshot_from_entry(entry)
                if isinstance(prev_snap, dict):
                    pre_seed = _context_for_runtime_snapshot(prev_snap)
                break
    if pre_seed is None:
        pre_seed = _context_for_runtime_snapshot(current_ctx)
    if bool(latest_entry.get("continuation")):
        from engine.continuation import CONTINUATION_SENTINEL

        runtime_user_input = CONTINUATION_SENTINEL
    else:
        runtime_user_input = str(latest_entry.get("user_input") or "")
    old_dcs: List[Any] = []
    if isinstance(entry_runtime, dict) and isinstance(entry_runtime.get("draft_contexts"), list):
        old_dcs = entry_runtime["draft_contexts"]
    pre_ctx = pre_seed if isinstance(pre_seed, dict) else {}
    rebuilt_dcs: List[Dict[str, Any]] = []
    for i, draft in enumerate(drafts):
        stored = old_dcs[i] if i < len(old_dcs) and isinstance(old_dcs[i], dict) else None
        rebuilt_dcs.append(
            _rebuild_draft_context_from_entry(
                draft if isinstance(draft, dict) else None,
                pre_context=pre_ctx,
                fallback_ctx=current_ctx,
                stored_runtime_ctx=stored,
            )
        )
    rebuilt_dcs = [
        _rehydrate_runtime_context(dc) if isinstance(dc, dict) else dc
        for dc in rebuilt_dcs
    ]
    fallback = _build_runtime_snapshot(
        turn_no=latest_turn_no,
        user_input=runtime_user_input,
        pre_context=pre_ctx,
        draft_contexts=rebuilt_dcs,
        degraded=True,
    )
    latest_entry["_runtime"] = _clone_runtime_dict(fallback)
    GAME_SESSION["latest_turn_runtime"] = fallback
    return fallback


_coerce_latest_runtime = coerce_latest_runtime


def hud_context_for_session_live(ctx: Dict[str, Any], turn_log: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Prefer the active draft's runtime scene over stale live RAM on multi-draft turns."""
    if not isinstance(ctx, dict) or not turn_log:
        return ctx
    latest = turn_log[-1]
    if not isinstance(latest, dict):
        return ctx
    runtime = coerce_latest_runtime(latest)
    if not isinstance(runtime, dict):
        return ctx
    draft_contexts = runtime.get("draft_contexts")
    if not isinstance(draft_contexts, list) or not draft_contexts:
        return ctx
    try:
        idx = int(latest.get("active_draft_index") or 0)
    except (TypeError, ValueError):
        idx = 0
    if idx < 0 or idx >= len(draft_contexts):
        return ctx
    snap = draft_contexts[idx]
    if not isinstance(snap, dict):
        return ctx
    draft_scene = str(snap.get("scene") or "").strip()
    if not draft_scene or draft_scene == str(ctx.get("scene") or "").strip():
        return ctx
    out = dict(ctx)
    out["scene"] = draft_scene
    return out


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
    # Keep prompt_blocks for the Logs wing; drop assembled prompts that can
    # carry NPC-only secret bodies (intent) or private relation memos.
    _strip_assembled_prompt_dumps(out)
    return out


def _strip_assembled_prompt_dumps(obj: Any) -> None:
    """Remove full assembled prompts from a client-bound turn payload.

    ``prompt_blocks`` stay — Pulled Context parses those, and they do not
    include ``known_secrets`` / ``private_knowledge``.
    """
    if not isinstance(obj, dict):
        return
    for key in ("narration_prompt", "decision_prompt", "system_prompt"):
        obj.pop(key, None)
    diagnostics = obj.get("diagnostics")
    if isinstance(diagnostics, dict):
        for key in ("narration_prompt", "decision_prompt", "system_prompt"):
            diagnostics.pop(key, None)
    drafts = obj.get("drafts")
    if isinstance(drafts, list):
        for draft in drafts:
            _strip_assembled_prompt_dumps(draft)


_public_turn_payload = public_turn_payload


def autosave_game_session_turn_log() -> Optional[str]:
    try:
        ctx = GAME_SESSION["context"]
    except KeyError:
        return None
    try:
        log = GAME_SESSION.get("turn_log") or []
        _flush_latest_runtime_to_turn_log()
        prune_live_turn_log_runtime(log)
        sid = save_session(
            ctx,
            session_id=GAME_SESSION.get("session_id"),
            label=GAME_SESSION.get("session_label"),
            turn_log=sanitize_turn_log_for_persistence(log),
        )
        if not GAME_SESSION.get("session_id"):
            GAME_SESSION["session_id"] = sid
        if sid and isinstance(ctx, dict):
            ctx["session_id"] = sid
        return sid
    except Exception as ex:
        record_persist_failure("autosave", ctx.get("turn_count") if isinstance(ctx, dict) else 0, ex, ctx)
        return None


_autosave_game_session_turn_log = autosave_game_session_turn_log


def enrich_turn_payload(payload: Dict[str, Any], sid: Optional[str] = None) -> Dict[str, Any]:
    ctx = GAME_SESSION["context"]
    from api.state import refresh_pins_frozen_on_context

    refresh_pins_frozen_on_context(ctx)
    payload["chrono"] = copy.deepcopy(ctx.get("chrono") or {})
    payload["session_prefs"] = copy.deepcopy(ctx.get("session_prefs") or _default_session_prefs())
    payload["scene"] = ctx.get("scene", payload.get("scene", ""))
    try:
        from engine.location import scene_display_from_context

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
    try:
        from engine.ledger_view import project_play_ledger

        payload["ledger"] = project_play_ledger(ctx)
    except Exception:
        payload["ledger"] = None
    try:
        from engine.systems_view import project_play_systems

        payload["systems_live"] = project_play_systems(ctx, payload.get("diagnostics"))
    except Exception:
        payload["systems_live"] = None
    return payload


_enrich_turn_payload = enrich_turn_payload


def persist_turn_from_data(
    user_input: str,
    turn_data: Dict[str, Any],
    pre_turn_context: Dict[str, Any],
    *,
    continuation: bool = False,
    continuation_anchor: str = "",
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
    ctx = GAME_SESSION["context"]
    turn_log = GAME_SESSION.setdefault("turn_log", [])

    if command_mode:
        # Canon slash writes through God helpers. Drop an in-flight analyst so
        # the previous narration cannot merge over the correction.
        invalidate_analyst = False
        if isinstance(ctx, dict):
            invalidate_analyst = bool(ctx.pop("_canon_override_applied", None))
        if invalidate_analyst:
            from api.state import bump_analyst_generation

            bump_analyst_generation()
        sid = autosave_game_session_turn_log()
        write_mechanical_command_checkpoint(ctx)
        payload = {
            "panels": copy.deepcopy(turn_data.get("panels", [])),
            "scene": turn_data.get("scene", ctx.get("scene", "")),
            "characters": turn_data.get("characters", ctx.get("characters", [])),
            "diagnostics": copy.deepcopy(turn_data.get("diagnostics", {})),
            "command_mode": True,
        }
        return enrich_turn_payload(payload, sid)

    turn_no = next_story_turn_number(turn_log)
    ctx["turn_count"] = turn_no
    if turn_log and isinstance(turn_log[-1], dict):
        turn_log[-1].pop("story_choices", None)
    turn_entry = {
        "turn": turn_no,
        "user_input": "" if continuation else user_input,
        "continuation": bool(continuation),
        "scene": turn_data.get("scene", ""),
        "timestamp": datetime.now().isoformat(),
    }
    if continuation:
        anchor = str(continuation_anchor or "").strip()
        if anchor:
            turn_entry["continuation_anchor"] = anchor
    draft0 = _draft_payload_from_turn_data(turn_data)
    turn_entry["drafts"] = [draft0]
    turn_entry["active_draft_index"] = 0
    _sync_turn_entry_active_fields(turn_entry)
    runtime_snapshot = _build_runtime_snapshot(
        turn_no=int(turn_no),
        user_input=user_input,
        pre_context=pre_turn_context,
        draft_contexts=[_context_for_runtime_snapshot(ctx)],
        degraded=False,
    )
    turn_entry["_runtime"] = _clone_runtime_dict(runtime_snapshot)
    GAME_SESSION["latest_turn_runtime"] = runtime_snapshot
    turn_log.append(turn_entry)
    if deferred_payload:
        # Start extract/validate LLM work before the durable autosave so a large turn_log
        # save does not block the worker from starting (overlap wall-clock time).
        try:
            deferred_payload["active_draft_index"] = int(turn_entry.get("active_draft_index") or 0)
        except (TypeError, ValueError):
            deferred_payload["active_draft_index"] = 0
        launch_deferred_analyst(
            deferred_payload=deferred_payload,
            context_snapshot=deepcopy_context(GAME_SESSION["context"]),
            turn_no=turn_no,
        )

    sid = autosave_game_session_turn_log()
    payload = public_turn_payload(turn_entry)
    payload = enrich_turn_payload(payload, sid)
    if not deferred_payload:
        write_turn_checkpoint(GAME_SESSION["context"])
    return attach_persist_failures(payload, turn_no)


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


def write_mechanical_command_checkpoint(context: Dict[str, Any]) -> bool:
    """Persist live RAM after a slash command (interval checkpoints may skip this turn)."""
    try:
        from engine.memory.replay import write_checkpoint

        return bool(write_checkpoint(context))
    except Exception as ex:
        record_persist_failure("command_checkpoint", (context or {}).get("turn_count"), ex, context)
        return False


_persist_turn_from_data = persist_turn_from_data


def _overlay_draft_payload_from_live(
    draft: Dict[str, Any],
    live_ctx: Dict[str, Any],
    *,
    diagnostics: Optional[Dict[str, Any]] = None,
) -> None:
    """Copy draft-scoped simulation fields from live RAM onto one ``drafts[i]`` row."""
    if diagnostics is not None:
        draft["diagnostics"] = copy.deepcopy(diagnostics)
    try:
        draft["characters"] = sanitize_characters_for_client(
            live_ctx.get("characters") or [],
            _play_world_id(live_ctx),
            user_character=str(live_ctx.get("user_character") or ""),
            persona_id=str(live_ctx.get("persona_id") or ""),
            memory_isolated=bool(live_ctx.get("memory_isolated")),
            play_context=live_ctx,
        )
    except Exception:
        draft["characters"] = copy.deepcopy(live_ctx.get("characters") or [])
    if isinstance(live_ctx.get("scene"), str):
        draft["scene"] = live_ctx.get("scene")
    if "world_state" in live_ctx:
        draft["world_state"] = copy.deepcopy(live_ctx.get("world_state"))
    if "global_inventory" in live_ctx:
        draft["global_inventory"] = copy.deepcopy(live_ctx.get("global_inventory"))
    if "chrono" in live_ctx:
        draft["chrono"] = copy.deepcopy(live_ctx.get("chrono"))
    if "event_log" in live_ctx:
        draft["event_log"] = copy.deepcopy(live_ctx.get("event_log"))


def store_live_on_draft_slot(
    live_ctx: Optional[Dict[str, Any]],
    *,
    draft_index: Optional[int] = None,
    turn_no: Optional[int] = None,
    diagnostics: Optional[Dict[str, Any]] = None,
    autosave: bool = False,
) -> bool:
    """Persist live simulation RAM onto one draft take (scene/chrono/cast/…).

    Unlock edits, God Mode, character patch, and play_prefs mutate live context.
    Draft select restores ``draft_contexts[i]`` — without this write-back, those
    edits vanish when the player flips takes.
    """
    if not isinstance(live_ctx, dict):
        return False
    turn_log = GAME_SESSION.get("turn_log") or []
    if not turn_log:
        return False
    latest = turn_log[-1]
    if not isinstance(latest, dict):
        return False
    latest_turn = int(latest.get("turn") or 0)
    if turn_no is not None and latest_turn != int(turn_no):
        return False
    try:
        if draft_index is None:
            idx = int(latest.get("active_draft_index") or 0)
        else:
            idx = int(draft_index)
    except (TypeError, ValueError):
        idx = 0
    if idx < 0:
        idx = 0

    drafts = latest.get("drafts")
    if isinstance(drafts, list) and 0 <= idx < len(drafts) and isinstance(drafts[idx], dict):
        _overlay_draft_payload_from_live(drafts[idx], live_ctx, diagnostics=diagnostics)

    runtime = latest.get("_runtime")
    if not isinstance(runtime, dict):
        runtime = GAME_SESSION.get("latest_turn_runtime")
    if not isinstance(runtime, dict):
        return False
    draft_contexts = runtime.setdefault("draft_contexts", [])
    if not isinstance(draft_contexts, list):
        draft_contexts = []
        runtime["draft_contexts"] = draft_contexts
    while len(draft_contexts) <= idx:
        draft_contexts.append({})
    draft_contexts[idx] = _context_for_runtime_snapshot(live_ctx)
    latest["_runtime"] = _clone_runtime_dict(runtime)
    GAME_SESSION["latest_turn_runtime"] = runtime
    if int(latest.get("active_draft_index") or 0) == idx:
        _sync_turn_entry_active_fields(latest)
    if autosave:
        try:
            autosave_game_session_turn_log()
        except Exception as ex:
            record_persist_failure("draft_slot_autosave", latest_turn, ex, live_ctx)
    return True


def store_live_on_active_draft(
    live_ctx: Optional[Dict[str, Any]] = None,
    *,
    autosave: bool = False,
) -> bool:
    """Write-back helper for Unlock / God / prefs / patch onto the active take."""
    ctx = live_ctx if isinstance(live_ctx, dict) else GAME_SESSION.get("context")
    return store_live_on_draft_slot(ctx, autosave=autosave)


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
    store_live_on_draft_slot(
        live_ctx,
        draft_index=draft_index,
        turn_no=turn_no,
        diagnostics=latest_diag,
        autosave=True,
    )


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


def _apply_committed_ledger_to_live(
    live_ctx: Dict[str, Any],
    analyst_out: Dict[str, Any],
    *,
    turn_no: int,
    started_scene: str,
) -> None:
    """Patch committed mood, place, and stance onto the live cast.

    The worker snapshot is not copied over. A newer turn that already moved
    the scene keeps that scene.
    """
    if not isinstance(live_ctx, dict):
        return
    ledger = analyst_out.get("ese_ledger") if isinstance(analyst_out, dict) else None
    ops = (ledger or {}).get("applied_ops") if isinstance(ledger, dict) else None
    if not isinstance(ops, list):
        return
    try:
        live_turn = int(live_ctx.get("turn_count") or 0)
    except (TypeError, ValueError):
        live_turn = 0
    try:
        move_turn = int(live_ctx.get("_explicit_location_move_turn"))
    except (TypeError, ValueError):
        move_turn = 0
    live_scene = str(live_ctx.get("scene") or "").strip()
    newer_owns_scene = live_turn > int(turn_no) and (
        move_turn > int(turn_no)
        or bool(started_scene and live_scene and live_scene != started_scene)
    )
    from engine.context import get_active_character

    for op in ops:
        if not isinstance(op, dict) or not op.get("committed"):
            continue
        op_type = str(op.get("type") or "").strip().lower()
        if op_type == "combat_state" and "combat_active" in op:
            live_ctx["combat_active"] = bool(op.get("combat_active"))
            continue
        if op_type == "relation":
            name = str(op.get("subject") or op.get("entity") or "").strip()
            stance = str(op.get("valence") or op.get("predicate") or "").strip()
            if not name or not stance:
                continue
            who = get_active_character(live_ctx, name)
            if not isinstance(who, dict):
                continue
            state = who.get("state")
            if not isinstance(state, dict):
                state = {}
                who["state"] = state
            status = state.get("status")
            if not isinstance(status, dict):
                status = {}
                state["status"] = status
            status["stance"] = stance
            continue
        if op_type != "attribute":
            continue
        attribute = str(op.get("attribute") or op.get("key") or "").strip()
        name = str(op.get("entity") or "").strip()
        if not attribute or not name:
            continue
        if attribute == "location.current" and newer_owns_scene:
            continue
        who = get_active_character(live_ctx, name)
        if not isinstance(who, dict):
            continue
        new_val = op.get("new_value")
        if attribute == "location.current" and isinstance(new_val, str) and new_val.strip():
            label = new_val.strip()
            loc = who.get("location")
            if isinstance(loc, dict):
                loc["current"] = label
            else:
                who["location"] = {"current": label}
            if not newer_owns_scene:
                from engine.presence.boundary import apply_player_location_follow

                apply_player_location_follow(live_ctx, name, label)
            continue
        if attribute in ("status.mood", "status.emotional_state"):
            continue
        if attribute == "status.stance":
            state = who.get("state")
            if not isinstance(state, dict):
                state = {}
                who["state"] = state
            status = state.get("status")
            if not isinstance(status, dict):
                status = {}
                state["status"] = status
            status["stance"] = new_val


def _note_analyst_coalesced(*, dropped_turn: int, kept_turn: int) -> None:
    turn_log = GAME_SESSION.get("turn_log") or []
    if not turn_log:
        return
    latest = turn_log[-1]
    if int(latest.get("turn") or 0) != int(kept_turn):
        return
    diag = latest.setdefault("diagnostics", {})
    if not isinstance(diag, dict):
        return
    diag["analyst_coalesced"] = {
        "dropped_turn": int(dropped_turn),
        "kept_turn": int(kept_turn),
    }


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
    import os

    from api.state import (
        analyst_worker_busy,
        current_analyst_generation,
        mark_analyst_busy,
        mark_analyst_idle,
        set_coalesced_analyst,
        take_coalesced_analyst,
    )

    if analyst_worker_busy():
        dropped = set_coalesced_analyst(deferred_payload, context_snapshot, turn_no)
        if dropped is not None and int(dropped) != int(turn_no):
            _note_analyst_coalesced(dropped_turn=int(dropped), kept_turn=int(turn_no))
        return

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
    refresh_pins_frozen_on_context(GAME_SESSION.get("context"))

    def _still_same_session(live_ctx: Any) -> bool:
        """Guard against the session being swapped or rewound while the analyst ran."""
        if not isinstance(live_ctx, dict):
            return False
        if GAME_SESSION.get("session_id") != launch_session_id:
            return False
        return str(live_ctx.get("memory_session_id") or "") == launch_memory_sid

    def _turn_log_row() -> Optional[Dict[str, Any]]:
        for row in GAME_SESSION.get("turn_log") or []:
            if isinstance(row, dict) and int(row.get("turn") or 0) == int(turn_no):
                return row
        return None

    def _row_draft_index(row: Optional[Dict[str, Any]]) -> int:
        try:
            return int((row or {}).get("active_draft_index") or 0)
        except (TypeError, ValueError):
            return 0

    def _identity_allows_extract(live_ctx: Any) -> bool:
        """True when this beat is still in the log, even if the player already sent again."""
        if not _still_same_session(live_ctx):
            return False
        row = _turn_log_row()
        if row is None:
            return False
        drafts = row.get("drafts")
        if isinstance(drafts, list) and drafts and not (0 <= launch_draft_index < len(drafts)):
            return False
        return True

    def _identity_allows_draft_slot(live_ctx: Any) -> bool:
        """True when this job may still fill ``drafts[launch_draft_index]``.

        Per-draft snapshots must survive draft select and regen on the same turn:
        live ``_regen_nonce`` / analyst generation track the *active* take, not
        every in-flight worker. Only session swap, a missing row, or a missing
        draft slot aborts the slot write. A later send does not.
        """
        if not _identity_allows_extract(live_ctx):
            return False
        if int(live_ctx.get("turn_count") or 0) != int(turn_no):
            return False
        return True

    def _identity_allows_slot_write(live_ctx: Any) -> bool:
        return _identity_allows_draft_slot(live_ctx)

    def _identity_allows_commit(live_ctx: Any) -> bool:
        """Live merge for this take, including after the player has sent the next line.

        A regenerate of this same turn still refuses: generation and regen nonce
        must match while the player is on the turn. A later turn does not.
        """
        if not _identity_allows_extract(live_ctx):
            return False
        row = _turn_log_row()
        if _row_draft_index(row) != launch_draft_index:
            return False
        try:
            live_turn = int(live_ctx.get("turn_count") or 0)
        except (TypeError, ValueError):
            live_turn = 0
        if live_turn < int(turn_no):
            return False
        if live_turn == int(turn_no):
            if current_analyst_generation() != launch_generation:
                return False
            if str(live_ctx.get("_regen_nonce") or "") != launch_regen_nonce:
                return False
        return True

    def _worker():
        checkpoint_ctx = None
        console_outcome = "started"
        console_diag: Optional[Dict[str, Any]] = None
        console_merged = False
        import time as _time

        worker_started = _time.monotonic()

        def _emit_deferred_console() -> None:
            if console_outcome == "started" and not console_diag:
                return
            try:
                from engine.turn_console import log_deferred_analyst_console

                user_in = ""
                turn_log = GAME_SESSION.get("turn_log") or []
                if turn_log:
                    latest = turn_log[-1]
                    if int(latest.get("turn") or 0) == int(turn_no):
                        user_in = str(latest.get("user_input") or "")
                diag = console_diag
                if not isinstance(diag, dict):
                    if turn_log:
                        latest = turn_log[-1]
                        if int(latest.get("turn") or 0) == int(turn_no):
                            diag = dict(latest.get("diagnostics") or {})
                    else:
                        diag = {}
                log_deferred_analyst_console(
                    turn_no=int(turn_no),
                    user_input=user_in,
                    diagnostics=diag,
                    merged=console_merged,
                    outcome=console_outcome,
                    elapsed_ms=int((_time.monotonic() - worker_started) * 1000),
                )
            except Exception:
                pass

        try:
            from engine.analyst import execute_analyst_pipeline
            from engine.llm_router import make_analyst_ask_fns, make_classifier_ask_fns
            from engine.ese_apply import persist_applied_ese_ops
            from engine.memory.replay import purge_session_memory_at_turn, purge_session_memory_after_turn
            from engine.memory_store import (
                ensure_memory_event_id,
            )

            live_at_start = GAME_SESSION.get("context")
            if not _identity_allows_extract(live_at_start):
                console_outcome = "aborted_stale_identity"
                return

            pipeline_scene = str(context_snapshot.get("scene") or "").strip()

            routing_cfg = deferred_payload.get("routing_config")
            message = str(deferred_payload.get("message") or "").strip()
            memory_sid = str(deferred_payload.get("memory_session_id") or "").strip()
            run_sandbox_only = bool(deferred_payload.get("run_sandbox_only"))
            is_character_dm = bool(deferred_payload.get("is_character_dm"))
            analyst_usage: Dict[str, Any] = {}
            _routed_ask_fn = make_analyst_ask_fns(routing_cfg, usage=analyst_usage)
            _classifier_ask_fn = make_classifier_ask_fns(routing_cfg, usage=analyst_usage)

            _ANALYST_WORKER_TIMEOUT_S = float(
                os.environ.get("ANALYST_WORKER_TIMEOUT_S", "120")
            )

            def _run_extract():
                return execute_analyst_pipeline(
                    message,
                    context_snapshot,
                    _routed_ask_fn,
                    classifier_ask_fn=_classifier_ask_fn,
                    persist_changes=False,
                    intent_plan=str(deferred_payload.get("intent_plan") or ""),
                )

            import concurrent.futures

            pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            try:
                fut = pool.submit(_run_extract)
                try:
                    analyst_out = fut.result(timeout=_ANALYST_WORKER_TIMEOUT_S)
                except concurrent.futures.TimeoutError:
                    analyst_out = {
                        "status": "error",
                        "reason": "worker_timeout",
                        "extractions": [],
                        "ese_ledger": {"applied_ops": []},
                        "vitals_applied": {},
                    }
            finally:
                pool.shutdown(wait=False, cancel_futures=True)
            analyst_out = dict(analyst_out)
            # Deferred work is off the request path, so its spend is otherwise invisible.
            analyst_out["analyst_tokens"] = analyst_usage

            vitals_map: Dict[str, set] = {}
            for ent, kinds in (context_snapshot.get("_turn_vitals_committed") or {}).items():
                vitals_map[str(ent).strip().lower()] = set(kinds)
            for ent, kinds in (analyst_out.get("vitals_applied") or {}).items():
                vitals_map.setdefault(str(ent).strip().lower(), set()).update(kinds)
            analyst_out = dict(analyst_out)
            analyst_out["vitals_applied"] = {k: sorted(v) for k, v in vitals_map.items()}
            from engine.pipeline.dpr import sync_combat_active_after_analyst

            sync_combat_active_after_analyst(
                context_snapshot,
                [e for e in (analyst_out.get("extractions") or []) if e.get("committed")],
                user_input=str(deferred_payload.get("user_input") or ""),
                narration=str(deferred_payload.get("narration") or ""),
                is_combat_move=bool(deferred_payload.get("is_combat_move")),
            )
            from engine.location import (
                apply_resolved_turn_scene_move,
                extractions_committed_location,
                finalize_soft_travel_as_durable,
                player_location_label_from_extractions,
                resolve_turn_scene_move,
                scene_committed_this_turn,
            )

            narrator_scene_sync = None
            from engine.analyst.pipeline import analyst_commit_failed

            deferred_user = str(deferred_payload.get("user_input") or "")
            travel_fallback = analyst_commit_failed(analyst_out)
            if extractions_committed_location(analyst_out.get("extractions")):
                context_snapshot.pop("_soft_travel_label", None)
                if not scene_committed_this_turn(context_snapshot):
                    try:
                        context_snapshot["_explicit_location_move_turn"] = int(
                            context_snapshot.get("turn_count") or 0
                        )
                    except (TypeError, ValueError):
                        pass
            elif travel_fallback:
                soft_fin = finalize_soft_travel_as_durable(context_snapshot)
                if soft_fin:
                    analyst_out["soft_travel_finalize"] = soft_fin
                elif not scene_committed_this_turn(context_snapshot):
                    analyst_loc = player_location_label_from_extractions(
                        context_snapshot,
                        analyst_out.get("extractions"),
                        committed_only=True,
                    )
                    resolved = resolve_turn_scene_move(
                        context_snapshot,
                        user_input=deferred_user,
                        narration=str(deferred_payload.get("narration") or ""),
                        analyst_player_label=analyst_loc,
                    )
                    narrator_scene_sync = apply_resolved_turn_scene_move(
                        context_snapshot, resolved
                    )
                    analyst_out["location_resolve"] = resolved
            else:
                context_snapshot.pop("_soft_travel_label", None)
                if not scene_committed_this_turn(context_snapshot):
                    analyst_loc = player_location_label_from_extractions(
                        context_snapshot,
                        analyst_out.get("extractions"),
                        committed_only=True,
                    )
                    resolved = resolve_turn_scene_move(
                        context_snapshot,
                        user_input=deferred_user,
                        narration=str(deferred_payload.get("narration") or ""),
                        analyst_player_label=analyst_loc,
                    )
                    narrator_scene_sync = apply_resolved_turn_scene_move(
                        context_snapshot, resolved
                    )
                    analyst_out["location_resolve"] = resolved
            # Roster merge copies snapshot scene onto live. When this draft did not
            # commit location, keep the pipeline seed (pre-turn / regen baseline), not
            # a stale label left on the worker snapshot from another draft's analyst.
            if (
                not extractions_committed_location(analyst_out.get("extractions"))
                and not scene_committed_this_turn(context_snapshot)
                and not analyst_out.get("soft_travel_finalize")
                and pipeline_scene
            ):
                context_snapshot["scene"] = pipeline_scene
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
                console_outcome = "blocked_session_mutation"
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
                        try:
                            live_turn_now = int(live_ctx.get("turn_count") or 0)
                        except (TypeError, ValueError):
                            live_turn_now = 0
                        if live_turn_now > int(turn_no):
                            _apply_committed_ledger_to_live(
                                live_ctx,
                                analyst_out,
                                turn_no=int(turn_no),
                                started_scene=pipeline_scene,
                            )
                        else:
                            merge_character_roster_from_snapshot(
                                live_ctx,
                                context_snapshot,
                                turn_no=int(turn_no),
                            )
                            if (
                                pipeline_scene
                                and not _draft_committed_player_location(analyst_out, live_ctx)
                                and not (
                                    narrator_scene_sync
                                    and narrator_scene_sync.get("source") == "safety_net"
                                    and not narrator_scene_sync.get("skipped")
                                )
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
                            from engine.memory_store import sync_world_clock_from_chrono

                            sync_world_clock_from_chrono(live_ctx)
                        except Exception:
                            pass

                latest_diag = {
                    "analyst_pipeline": analyst_out,
                    "vitals_applied": analyst_out.get("vitals_applied") or {},
                }
                from engine.prompt_prefix_cache import merge_analyst_cache_into_diagnostics

                merge_analyst_cache_into_diagnostics(latest_diag, analyst_out)
                if narrator_scene_sync:
                    latest_diag["narrator_scene_sync"] = narrator_scene_sync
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

                console_diag = latest_diag
                console_merged = bool(persist_ok)
                console_outcome = "complete"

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
            finally:
                release_session_mutation()

        except Exception as ex:
            record_persist_failure("deferred_analyst", turn_no, ex, context_snapshot)
            console_outcome = "error"
        finally:
            try:
                if checkpoint_ctx is not None and _identity_allows_commit(checkpoint_ctx):
                    write_turn_checkpoint(checkpoint_ctx)
            finally:
                _emit_deferred_console()
                mark_analyst_idle(job_id)
                refresh_pins_frozen_on_context(GAME_SESSION.get("context"))
                try:
                    live_steer = GAME_SESSION.get("context")
                    if isinstance(live_steer, dict) and live_steer.get("style_steering_refresh_queued"):
                        from engine.style_steering import schedule_style_steering_refresh

                        schedule_style_steering_refresh(live_steer)
                except Exception:
                    pass
                pending = take_coalesced_analyst()
                while pending:
                    expected_sid = pending.get("session_id")
                    if expected_sid is not None and GAME_SESSION.get("session_id") != expected_sid:
                        pending = take_coalesced_analyst()
                        continue
                    launch_deferred_analyst(
                        pending["deferred_payload"],
                        pending["context_snapshot"],
                        int(pending["turn_no"]),
                    )
                    break

    try:
        threading.Thread(target=_worker, daemon=True).start()
    except Exception:
        mark_analyst_idle(job_id)
        raise


_launch_deferred_analyst = launch_deferred_analyst
