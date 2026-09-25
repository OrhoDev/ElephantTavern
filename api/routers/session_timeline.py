from __future__ import annotations

import copy
import logging
from datetime import datetime
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

from fastapi import HTTPException
from pydantic import BaseModel

from api.play_runtime import _coerce_latest_runtime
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
        if str(merged.get("memory_session_id") or "").strip():
            try:
                from engine.memory.replay import purge_session_memory_after_turn
                from engine.memory_store import ensure_memory_event_id

                purge_session_memory_after_turn(
                    int(ensure_memory_event_id(merged)),
                    int(max_turn),
                )
            except Exception as ex:
                logger.exception("snapshot rewind memory purge failed")
                raise HTTPException(
                    status_code=500,
                    detail="Could not rewind memory; the save was not changed.",
                ) from ex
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
