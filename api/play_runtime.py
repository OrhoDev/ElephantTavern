from __future__ import annotations

import copy
import logging
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional

from engine.context import save_session
from engine.sqlite_connect import write_back

from api.context_validators import context_has_valid_state_manager as _context_has_valid_state_manager
from api.init_runtime import (
    _play_world_id,
    sanitize_characters_for_client,
)
from api.turn_log_hygiene import (
    _clone_runtime_dict,
    _context_for_runtime_snapshot,
    prune_live_turn_log_runtime,
    sanitize_turn_log_for_persistence,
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
        write_back()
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
    try:
        from engine.resource_bars import sync_resource_bars_into_context

        sync_resource_bars_into_context(ctx)
    except Exception:
        pass
    if "characters" in payload:
        payload["characters"] = sanitize_characters_for_client(
            payload.get("characters") or [],
            _play_world_id(ctx),
            user_character=str(ctx.get("user_character") or ""),
            persona_id=str(ctx.get("persona_id") or ""),
            memory_isolated=bool(ctx.get("memory_isolated")),
            play_context=ctx,
        )
    sm = ctx.get("state_manager")
    cfg = getattr(sm, "config", None) if sm is not None else None
    if isinstance(cfg, dict):
        payload["config"] = cfg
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
            abandon_pending_extract()
        # Slash mutates live RAM (scene/cast/chrono) but does not append a turn.
        # Flush onto the active draft so /session/live HUD overlay is not stale.
        store_live_on_active_draft(ctx, autosave=False)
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
    # The analyst may already be extracting. It must not write SQLite for a
    # turn the save file does not contain. The lock is still held here, so
    # the worker cannot commit before this flag is set.
    turn_entry["durable_save"] = bool(sid)
    payload = public_turn_payload(turn_entry)
    payload = enrich_turn_payload(payload, sid)
    if not deferred_payload:
        write_turn_checkpoint(GAME_SESSION["context"])
        # The analyst starts this when it is done. A turn it skipped still has to be read.
        from engine.memory.turn_notes import schedule_turn_notes

        schedule_turn_notes(GAME_SESSION["context"])
    for raw in list((turn_data.get("diagnostics") or {}).get("vitals_persist_errors") or []):
        if not isinstance(raw, dict) or not raw.get("error"):
            continue
        record_persist_failure(
            str(raw.get("stage") or "vitals_push"),
            turn_no,
            RuntimeError(str(raw.get("error"))),
            ctx,
        )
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
    """Persist live RAM after a change that is not a turn: a slash command, a hand
    edit, a rewind, a draft flip. Loading a save prefers its checkpoint, so a change
    without one is undone by quitting."""
    try:
        from engine.memory.replay import write_checkpoint

        return bool(write_checkpoint(context))
    except Exception as ex:
        record_persist_failure("command_checkpoint", (context or {}).get("turn_count"), ex, context)
        return False


_persist_turn_from_data = persist_turn_from_data


def abandon_pending_extract() -> None:
    """The player corrected the world by hand. Reopening the save must not read the
    old narration again and write over the correction."""
    turn_log = GAME_SESSION.get("turn_log") or []
    latest = turn_log[-1] if turn_log and isinstance(turn_log[-1], dict) else {}
    drafts = latest.get("drafts") if isinstance(latest.get("drafts"), list) else []
    for row in (latest, *drafts):
        diag = row.get("diagnostics") if isinstance(row, dict) else None
        if analyst_result_pending(diag):
            diag["analyst_pipeline"] = {
                **diag["analyst_pipeline"], "deferred": False, "status": "skipped", "reason": "hand_edit",
            }


def analyst_result_pending(diagnostics: Any) -> bool:
    """True while this take's background analyst has not reported."""
    diag = diagnostics if isinstance(diagnostics, dict) else {}
    pipeline = diag.get("analyst_pipeline") if isinstance(diag.get("analyst_pipeline"), dict) else {}
    status = str(pipeline.get("status") or "").strip().lower()
    return bool(
        pipeline.get("deferred") or pipeline.get("reason") == "queued_background"
    ) and status not in ("success", "skipped", "error", "failed")


def take_ledger(diagnostics: Any) -> Optional[Dict[str, Any]]:
    """Everything a take made durable: narrator ledger ops, then analyst ops.

    None when neither has recorded anything for the take. A pending analyst
    contributes nothing yet.
    """
    diag = diagnostics if isinstance(diagnostics, dict) else {}
    pipeline = diag.get("analyst_pipeline") if isinstance(diag.get("analyst_pipeline"), dict) else {}
    analyst = pipeline.get("ese_ledger") if isinstance(pipeline.get("ese_ledger"), dict) else None
    if analyst_result_pending(diag):
        analyst = None
    narrator = diag.get("narrator_ledger_ops")
    if analyst is None and not isinstance(narrator, list):
        return None
    out = dict(analyst or {})
    out["applied_ops"] = [*(narrator or []), *(out.get("applied_ops") or [])]
    return out


def replace_turn_analyst_ledger(
    *,
    live_ctx: Dict[str, Any],
    ese_ledger: Dict[str, Any],
    turn_no: int,
    drop_later_turns: bool = False,
) -> bool:
    """Replace this turn's durable rows with ``ese_ledger`` (see ``take_ledger``).

    ``drop_later_turns`` is a rewind: the abandoned turns go first, in the same
    transaction. Restating this turn on top of them would supersede a later fact
    with an earlier one, and deleting that later fact would revive what it replaced.

    The previous same-turn rows and the replacement ledger commit together.
    If the write fails, that transaction rolls back and the anchor rows stay.
    """
    from engine.agenda_manager import purge_agenda_state_at_turn
    from engine.ese_apply import persist_applied_ese_ops
    from engine.memory.archive import purge_archive_at_turn
    from engine.memory.replay import (
        _delete_event_side_tables,
        _relation_ids_at_turn,
        _restore_superseded_attributes,
        _restore_superseded_relations,
        history_changed,
        invalidate_cached_from_turn,
        purge_rows_after_turn,
    )
    from engine.memory_store import ensure_memory_event_id, memory_transaction

    if not isinstance(live_ctx, dict):
        return False
    try:
        persisted_sid = ensure_memory_event_id(live_ctx)
        session_event_id = int(persisted_sid)
        turn_number = int(turn_no)
        # A rewind lands on the draft that was played, so what became of its storylines after
        # the reply still holds. Between drafts, engine/storylines/record.py carries it.
        kept_types = ("turn", "storyline") if drop_later_turns else ("turn", "turn")
        with memory_transaction() as conn:
            history_changed(session_event_id)
            if drop_later_turns:
                purge_rows_after_turn(conn, session_event_id, turn_number)
            # Analyst rows only. Canonical type=turn narration stays searchable.
            # A failed ledger write rolls this delete back with it.
            cur = conn.execute(
                """
                SELECT id FROM events
                WHERE session_id = ? AND COALESCE(turn_number, 0) = ?
                  AND type NOT IN (?, ?)
                """,
                (session_event_id, turn_number, *kept_types),
            )
            doomed_ids = [int(r["id"]) for r in cur.fetchall()]
            row_bounds = conn.execute(
                """
                SELECT MIN(created_at) AS lo, MAX(created_at) AS hi
                FROM events
                WHERE session_id = ? AND COALESCE(turn_number, 0) = ?
                """,
                (session_event_id, turn_number),
            ).fetchone()
            lo = row_bounds["lo"] if row_bounds else None
            hi = row_bounds["hi"] if row_bounds else None
            prev_hi = conn.execute(
                """
                SELECT MAX(created_at) AS ts FROM events
                WHERE session_id = ? AND COALESCE(turn_number, 0) < ?
                """,
                (session_event_id, turn_number),
            ).fetchone()
            prev_cutoff = prev_hi["ts"] if prev_hi and prev_hi["ts"] is not None else None
            _delete_event_side_tables(conn, doomed_ids)
            conn.execute(
                """
                DELETE FROM events
                WHERE session_id = ? AND COALESCE(turn_number, 0) = ?
                  AND type NOT IN (?, ?)
                """,
                (session_event_id, turn_number, *kept_types),
            )
            conn.execute(
                "DELETE FROM checkpoints WHERE session_id = ? AND turn_number = ?",
                (session_event_id, turn_number),
            )
            attr_rows = conn.execute(
                """
                SELECT id FROM attributes
                WHERE session_id = ? AND COALESCE(turn_number, 0) = ?
                """,
                (session_event_id, turn_number),
            ).fetchall()
            doomed_attr_ids = [int(r["id"]) for r in attr_rows]
            _restore_superseded_attributes(conn, doomed_attr_ids)
            conn.execute(
                """
                DELETE FROM attributes
                WHERE session_id = ? AND COALESCE(turn_number, 0) = ?
                """,
                (session_event_id, turn_number),
            )
            doomed_rel_ids = _relation_ids_at_turn(
                conn, session_event_id, turn_number, lo, hi, prev_cutoff
            )
            if doomed_rel_ids:
                _restore_superseded_relations(conn, doomed_rel_ids)
                placeholders = ",".join("?" * len(doomed_rel_ids))
                conn.execute(
                    f"DELETE FROM relations WHERE id IN ({placeholders})",
                    doomed_rel_ids,
                )
            purge_agenda_state_at_turn(session_event_id, turn_number, conn=conn)
            purge_archive_at_turn(session_event_id, turn_number, conn=conn)
            persist_applied_ese_ops(
                ese_ledger if isinstance(ese_ledger, dict) else {},
                live_ctx,
                session_id=persisted_sid,
                turn_number=turn_number,
                push_character_vitals=True,
                conn=conn,
            )
        from engine.story_objects import restore_turn_cards

        restore_turn_cards(
            live_ctx, (ese_ledger or {}).get("applied_ops") or [], turn_number=turn_number
        )
        from engine.director.promises import sync_promise_bonds

        sync_promise_bonds(live_ctx)
        invalidate_cached_from_turn(session_event_id, turn_number)
        from engine.memory.retrieval import _embed_and_store_event
        from engine.memory.schema import _connect, spawn_db_thread

        read = _connect()
        try:
            written = read.execute(
                """
                SELECT id, content FROM events
                WHERE session_id = ? AND COALESCE(turn_number, 0) = ?
                  AND type = 'milestone'
                  AND TRIM(COALESCE(content, '')) != ''
                """,
                (session_event_id, turn_number),
            ).fetchall()
        finally:
            read.close()
        sm_cfg = getattr(live_ctx.get("state_manager"), "config", None)
        for row in written:
            event_id = int(row["id"])
            content = str(row["content"])
            spawn_db_thread(
                lambda eid=event_id, text=content, cfg=sm_cfg: _embed_and_store_event(eid, text, cfg),
                name="event-embed",
            )
        return True
    except Exception as ex:
        record_persist_failure("replace_turn_ledger", turn_no, ex, live_ctx)
        return False


from api.deferred_analyst import launch_deferred_analyst
from api.deferred_analyst import _draft_committed_player_location
from api.draft_slots import store_live_on_active_draft, store_live_on_draft_slot

_launch_deferred_analyst = launch_deferred_analyst
