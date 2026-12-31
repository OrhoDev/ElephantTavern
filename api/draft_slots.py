"""Draft-slot write-back: live RAM onto turn drafts and runtime snapshots."""
from __future__ import annotations

import copy
from typing import Any, Dict, Optional

from api.init_runtime import _play_world_id, sanitize_characters_for_client
from api.state import GAME_SESSION
from engine.turn_drafts import sync_turn_entry_active_fields as _sync_turn_entry_active_fields


def _overlay_draft_payload_from_live(
    draft: Dict[str, Any],
    live_ctx: Dict[str, Any],
    *,
    diagnostics: Optional[Dict[str, Any]] = None,
) -> None:
    """Copy draft-scoped simulation fields from live RAM onto one ``drafts[i]`` row."""
    if diagnostics is not None:
        # Deferred analyst overlays analyst keys onto the turn's existing
        # diagnostics. A replace would drop memory_retrieval / nce / llm_stages.
        prior = draft.get("diagnostics") if isinstance(draft.get("diagnostics"), dict) else {}
        merged = dict(prior)
        merged.update(diagnostics)
        draft["diagnostics"] = copy.deepcopy(merged)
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
    from api.play_runtime import (
        _clone_runtime_dict,
        _context_for_runtime_snapshot,
        autosave_game_session_turn_log,
        record_persist_failure,
    )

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
    from engine.storylines.record import KEEP_KEY

    kept = draft_contexts[idx].get(KEEP_KEY) if isinstance(draft_contexts[idx], dict) else None
    draft_contexts[idx] = _context_for_runtime_snapshot(live_ctx)
    if kept is not None:  # the analyst may finish after the player left this draft
        draft_contexts[idx].setdefault(KEEP_KEY, kept)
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


def store_post_analyst_draft_context(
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


_store_post_analyst_draft_context = store_post_analyst_draft_context