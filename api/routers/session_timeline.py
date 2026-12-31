from __future__ import annotations

import copy
import logging
from datetime import datetime
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

from fastapi import HTTPException
from pydantic import BaseModel

from api.play_runtime import (
    _coerce_latest_runtime,
    _rebuild_draft_context_from_entry,
    analyst_result_pending,
    replace_turn_analyst_ledger,
    take_ledger,
    write_mechanical_command_checkpoint,
)
from api.state import GAME_SESSION, deepcopy_context, set_game_session_context
from api.turn_log_hygiene import _context_for_runtime_snapshot
from engine.context import load_session
from engine.memory.session_copy import carry_session_identity
from engine.session_store import replace_session_turn_index
from engine.storylines.record import KEEP_KEY
from engine.timeline_ops import (
    find_anchor_entry,
    landing_turn,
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


def _checkpoint_slot(entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """End-of-turn context for a turn too old to keep its own snapshot.

    Starting from the live context would hand the past everything that was picked
    up or promised since. The nearest checkpoint is the past; the draft's own
    fields cover the turns between the two.
    """
    from engine.memory.policy import is_event_sourced_context
    from engine.memory.replay import CHECKPOINT_STATE_KEYS, find_checkpoint, load_checkpoint_into_context
    from engine.memory_store import resolve_memory_event_id

    live = GAME_SESSION.get("context")
    turn_no = int(entry.get("turn") or 0)
    if not isinstance(live, dict) or turn_no <= 0 or not is_event_sourced_context(live):
        return None
    found = find_checkpoint(int(resolve_memory_event_id(live) or 0), turn_no)
    if not found or not isinstance(found["state"].get("characters"), list):
        return None
    base = _context_for_runtime_snapshot(live)
    for key in (*CHECKPOINT_STATE_KEYS, *_FUTURE_STATE_KEYS):
        base.pop(key, None)
    load_checkpoint_into_context(found["state"], base)
    if int(found["turn_number"]) != turn_no:
        base.pop("_pending_turn", None)
        base = _rebuild_draft_context_from_entry(_active_draft(entry), pre_context=base, fallback_ctx=base)
    base["turn_count"] = turn_no
    return base


def anchor_slot_context(entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Stored end-of-turn context for this turn's active draft.

    Same source draft select installs: ``_runtime.draft_contexts[i]``, or a
    rebuild from the draft overlay when that blob was pruned.
    """
    snap = post_turn_snapshot_from_entry(entry)
    if isinstance(snap, dict) and snap:
        return snap
    snap = _checkpoint_slot(entry)
    if snap is not None:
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
    return take_ledger(diag), analyst_result_pending(diag)


def _align_rewind_memory(merged: Dict[str, Any], anchor: Optional[Dict[str, Any]], max_turn: int) -> None:
    """Drop rows after the anchor and make its ledger match the stored slot.

    Both happen in one transaction, so a failure cannot leave SQLite truncated
    while the live session still shows the old turn. The second purge is for an
    anchor that recorded no ledger.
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
                    ese_ledger=ledger or {},
                    turn_no=int(max_turn),
                    drop_later_turns=True,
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


def settle_rewound_history(merged: Dict[str, Any], truncated: list) -> None:
    """``<history>`` for the turns that are left.

    The latest turn waits in ``_pending_turn`` until the player answers it, so it
    is not in the history yet. Listing it twice shows the narrator the beat twice.
    """
    last = int((truncated[-1] or {}).get("turn") or 0) if truncated else 0
    pending = merged.get("_pending_turn")
    held = isinstance(pending, dict) and last > 0 and int(pending.get("turn_number") or 0) == last
    if not held:
        merged.pop("_pending_turn", None)
    merged["history"] = opening_history(merged, truncated) + rebuild_history_from_turn_log(
        [e for e in truncated if not e.get("bootstrap") and not (held and int(e.get("turn") or 0) == last)],
        panels_to_text=_timeline_panels_to_text,
    )


def opening_history(context: Dict[str, Any], turn_log: list) -> list:
    """The opening on screen as the first ``<history>`` row, once.

    Older clients send one text as both opening and ``<starting_scenario>``. While
    that block is in the prompt, the opening is already there.
    """
    entries = [e for e in turn_log if isinstance(e, dict) and e.get("bootstrap")]
    if context.get("starting_scenario_active") and str(context.get("starting_opening") or "").strip() == str(
        context.get("starting_scenario") or ""
    ).strip():
        entries = [
            {**e, "panels": [p for p in e.get("panels") or [] if p.get("subtype") != "world_intro"]}
            for e in entries
        ]
    return rebuild_history_from_turn_log(entries, panels_to_text=_timeline_panels_to_text)


# Story state a checkpoint leaves out when there was none yet. Without a snapshot the
# rewind starts from the live context, so what it still holds is from the abandoned turns.
_FUTURE_STATE_KEYS = (
    "session_commitments",
    "session_itinerary",
    "session_locations",
    "session_staged_npcs",
    "music_mood",
    "combat_active",
    "_social_commitments_snapshot",
    "_feedback_snapshot",
    "_pending_turn",
)


def keep_player_choices(live: Dict[str, Any], merged: Dict[str, Any], truncated: list) -> None:
    """Settings and pins are the player's. Going back in the story does not undo them."""
    from api.routers.session_prefs import overlay_session_scoped_prefs
    from engine.pins import carry_pins

    overlay_session_scoped_prefs(live, merged)
    carry_pins(live, merged, last_turn=int(truncated[-1].get("turn") or 0) if truncated else 0)
    chosen = GAME_SESSION.get("inference")
    if isinstance(chosen, dict) and chosen:
        merged["inference"] = {**(merged.get("inference") or {}), **chosen}


def merge_snapshot_into_context(live: Dict[str, Any], snap: Optional[Dict[str, Any]], truncated: list) -> Dict[str, Any]:
    if isinstance(snap, dict):
        merged = copy.deepcopy({k: v for k, v in snap.items() if k != "state_manager"})
        merged["state_manager"] = live.get("state_manager")
    else:
        merged = deepcopy_context(live)
    merged.pop(KEEP_KEY, None)  # only for switching drafts; the rows themselves are in place here
    settle_rewound_history(merged, truncated)
    keep_player_choices(live, merged, truncated)
    for keep in (
        "mode",
        "chat_mode",
        "target_character_id",
        "target_character_name",
        "target_world_id",
        "source_world_id",
        "memory_mode",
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
    carry_session_identity(live, merged)
    return merged


def _timeline_apply_to_active(max_turn: int) -> Dict[str, Any]:
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    raw_log = GAME_SESSION.get("turn_log") or []
    ok, err = validate_rewind_target(raw_log, max_turn)
    if not ok:
        raise HTTPException(status_code=400, detail=err)
    max_turn = landing_turn(raw_log, max_turn)
    truncated = truncate_turn_log(raw_log, max_turn)
    anchor = find_anchor_entry(raw_log, max_turn) if max_turn != 0 else None
    live = GAME_SESSION["context"]
    sid = str(GAME_SESSION.get("session_id") or "").strip()
    slot = anchor_slot_context(anchor) if isinstance(anchor, dict) else None
    from engine.memory.policy import is_event_sourced_context

    if isinstance(slot, dict):
        merged = merge_snapshot_into_context(live, slot, truncated)
        merged["turn_count"] = int(max_turn)
        merged["event_log"] = truncate_event_log(
            merged.get("event_log") or live.get("event_log") or [],
            max_turn,
        )
        _align_rewind_memory(merged, anchor, max_turn)
    elif is_event_sourced_context(live) and sid:
        from engine.memory.replay import MemoryTrimError, apply_event_sourced_rewind

        merged = deepcopy_context(live)
        for key in _FUTURE_STATE_KEYS:
            merged.pop(key, None)
        merged["turn_count"] = int(max_turn)
        merged["event_log"] = truncate_event_log(
            merged.get("event_log") or live.get("event_log") or [],
            max_turn,
        )
        try:
            apply_event_sourced_rewind(merged, save_session_id=sid, target_turn=max_turn)
            settle_rewound_history(merged, truncated)
            keep_player_choices(live, merged, truncated)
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
    from engine.director.promises import sync_promise_bonds
    from engine.dm_sandbox import drop_sandbox_lore

    sync_promise_bonds(merged)
    drop_sandbox_lore(merged, from_turn=int(max_turn) + 1)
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
    write_mechanical_command_checkpoint(merged)
    return _rewind_client_payload(merged, truncated, max_turn)
