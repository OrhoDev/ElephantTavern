from __future__ import annotations

import copy
import logging
from datetime import datetime
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

from fastapi import HTTPException
from pydantic import BaseModel

from api.play_runtime import _coerce_latest_runtime, replace_turn_analyst_ledger
from api.state import GAME_SESSION, deepcopy_context, set_game_session_context
from engine.context import load_session
from engine.session_store import persist_session, replace_session_turn_index
from engine.timeline_ops import (
    find_anchor_entry,
    post_turn_snapshot_from_entry,
    rebuild_history_from_turn_log,
    truncate_event_log,
    truncate_turn_log,
    validate_rewind_target,
)


class TimelineTurnBody(BaseModel):
    """Rewind or branch at an engine turn number (inclusive keep)."""

    turn: int
    label: Optional[str] = None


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


_SLOT_OVERLAY_KEYS = (
    "characters",
    "scene",
    "world_state",
    "global_inventory",
    "chrono",
    "music_mood",
    "turn_count",
    "event_log",
)


def _draft_index(entry: Dict[str, Any]) -> int:
    try:
        idx = int(entry.get("active_draft_index") or 0)
    except (TypeError, ValueError):
        idx = 0
    drafts = entry.get("drafts")
    if isinstance(drafts, list) and drafts and (idx < 0 or idx >= len(drafts)):
        return 0
    return idx


def _active_draft(entry: Dict[str, Any]) -> Dict[str, Any]:
    drafts = entry.get("drafts")
    idx = _draft_index(entry)
    if isinstance(drafts, list) and 0 <= idx < len(drafts) and isinstance(drafts[idx], dict):
        return drafts[idx]
    return {}


def _draft_has_overlay(entry: Dict[str, Any]) -> bool:
    draft = _active_draft(entry)
    return any(key in draft and draft.get(key) is not None for key in _SLOT_OVERLAY_KEYS)


def anchor_slot_context(entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Stored end-of-turn context for this turn's active draft.

    Same source draft select installs: ``_runtime.draft_contexts[i]``, or a
    rebuild from the draft overlay when that blob was pruned.
    """
    snap = post_turn_snapshot_from_entry(entry)
    if isinstance(snap, dict) and snap:
        return snap
    if not _draft_has_overlay(entry):
        return None
    runtime = _coerce_latest_runtime(entry)
    if not isinstance(runtime, dict):
        return None
    drafts = runtime.get("draft_contexts")
    idx = _draft_index(entry)
    if isinstance(drafts, list) and 0 <= idx < len(drafts) and isinstance(drafts[idx], dict) and drafts[idx]:
        return drafts[idx]
    return None


def _draft_ledger(entry: Dict[str, Any]) -> tuple[Optional[Dict[str, Any]], bool]:
    draft = _active_draft(entry)
    diag = draft.get("diagnostics") if isinstance(draft.get("diagnostics"), dict) else {}
    if not diag and isinstance(entry.get("diagnostics"), dict):
        diag = entry["diagnostics"]
    pipeline = diag.get("analyst_pipeline") if isinstance(diag.get("analyst_pipeline"), dict) else {}
    status = str(pipeline.get("status") or "").strip().lower()
    pending = bool(
        pipeline.get("deferred") or pipeline.get("reason") == "queued_background"
    ) and status not in ("success", "skipped", "error", "failed")
    ledger = pipeline.get("ese_ledger")
    if isinstance(ledger, dict):
        return ledger, pending
    return None, pending


def _align_rewind_memory(merged: Dict[str, Any], anchor: Optional[Dict[str, Any]], max_turn: int) -> None:
    """Make the anchor ledger match the stored slot, then drop rows after it.

    The ledger replace can fail after its own writes. Forward rows are deleted
    only once that step has returned, so a failure here cannot leave SQLite
    truncated while the live session still shows the old turn.
    """
    if not str(merged.get("memory_session_id") or "").strip():
        return
    from engine.memory.replay import purge_session_memory_after_turn
    from engine.memory_store import ensure_memory_event_id

    try:
        session_event_id = int(ensure_memory_event_id(merged))
        if anchor is not None and int(max_turn) > 0:
            ledger, pending = _draft_ledger(anchor)
            if pending or ledger is not None:
                ok = replace_turn_analyst_ledger(
                    live_ctx=merged,
                    ese_ledger={} if pending or ledger is None else ledger,
                    turn_no=int(max_turn),
                )
                if not ok:
                    raise RuntimeError("replace_turn_analyst_ledger failed")
    except HTTPException:
        raise
    except Exception as ex:
        logger.exception("snapshot rewind memory align failed")
        raise HTTPException(
            status_code=500,
            detail="Could not rewind memory; the save was not changed.",
        ) from ex
    try:
        purge_session_memory_after_turn(session_event_id, int(max_turn))
    except Exception as ex:
        logger.exception("snapshot rewind memory trim failed")
        raise HTTPException(
            status_code=500,
            detail="Memory could not be trimmed.",
        ) from ex


def _rewind_client_payload(merged: Dict[str, Any], truncated: list, max_turn: int) -> Dict[str, Any]:
    from api.init_runtime import _play_world_id, sanitize_characters_for_client
    from api.routers.session_prefs import _scene_display

    characters = sanitize_characters_for_client(
        merged.get("characters") or [],
        _play_world_id(merged),
        user_character=str(merged.get("user_character") or ""),
        persona_id=str(merged.get("persona_id") or ""),
        memory_isolated=bool(merged.get("memory_isolated")),
        play_context=merged,
    )
    return {
        "turn_count": int(max_turn),
        "turn_log": truncated,
        "event_log": merged.get("event_log") or [],
        "characters": characters,
        "chrono": merged.get("chrono") or {},
        "global_inventory": merged.get("global_inventory") or [],
        "scene": str(merged.get("scene") or ""),
        "scene_display": _scene_display(merged),
        "world_state": merged.get("world_state") if isinstance(merged.get("world_state"), str) else "",
    }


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
    anchor = None
    truncated: list = []
    if max_turn != 0:
        anchor = find_anchor_entry(raw_log, max_turn)
        if not anchor:
            raise HTTPException(status_code=400, detail=f"Turn {max_turn} not found.")
        truncated = truncate_turn_log(raw_log, max_turn)
    live = GAME_SESSION["context"]
    sid = str(GAME_SESSION.get("session_id") or "").strip()
    slot = anchor_slot_context(anchor) if isinstance(anchor, dict) else None
    from engine.memory.policy import is_event_sourced_context

    if isinstance(slot, dict):
        from api.routers.session_prefs import overlay_session_scoped_prefs

        merged = merge_snapshot_into_context(live, slot, truncated)
        overlay_session_scoped_prefs(live, merged)
        merged["turn_count"] = int(max_turn)
        merged["event_log"] = truncate_event_log(
            merged.get("event_log") or live.get("event_log") or [],
            max_turn,
        )
        _align_rewind_memory(merged, anchor, max_turn)
    elif is_event_sourced_context(live) and sid:
        from engine.memory.replay import MemoryTrimError, apply_event_sourced_rewind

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
        except MemoryTrimError as ex:
            logger.exception("event-sourced rewind trim failed")
            raise HTTPException(
                status_code=500,
                detail="Memory could not be trimmed.",
            ) from ex
        except Exception as ex:
            logger.exception("event-sourced rewind replay failed")
            raise HTTPException(
                status_code=500,
                detail="Could not rewind memory; the save was not changed.",
            ) from ex
    else:
        # No per-turn slot, and this session cannot rebuild the turn from events.
        # Do not copy the live head, delete forward rows, or move the session.
        raise HTTPException(
            status_code=400,
            detail=(
                f"Turn {max_turn} has no saved snapshot. "
                "Refusing to rewind from the live session state."
            ),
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
    return _rewind_client_payload(merged, truncated, max_turn)
