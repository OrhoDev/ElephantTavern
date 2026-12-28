"""God Mode HTTP: typed live-context + SQLite writes. Not a SQL console."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.init_runtime import _play_world_id, sanitize_characters_for_client
from api.play_runtime import (
    _sanitize_turn_log_for_persistence,
    abandon_pending_extract,
    write_mechanical_command_checkpoint,
)
from api.routers.session import _scene_display
from api.state import (
    GAME_SESSION,
    SessionBusyError,
    acquire_session_mutation,
    bump_analyst_generation,
    release_session_mutation,
)
from engine.context import save_session
from engine.god_mode import apply_god_edit_batch, god_snapshot

router = APIRouter(tags=["god"])


class GodEditBody(BaseModel):
    ops: List[Dict[str, Any]] = []


def _client_projection(ctx: Dict[str, Any]) -> Dict[str, Any]:
    snap = god_snapshot(ctx)
    return {
        "status": "ok",
        "god": snap,
        "characters": sanitize_characters_for_client(
            ctx.get("characters") or [],
            _play_world_id(ctx),
            user_character=str(ctx.get("user_character") or ""),
            persona_id=str(ctx.get("persona_id") or ""),
            memory_isolated=bool(ctx.get("memory_isolated")),
            play_context=ctx,
        ),
        "scene": str(ctx.get("scene") or ""),
        "scene_display": _scene_display(ctx),
        "chrono": ctx.get("chrono") or {},
        "session_prefs": ctx.get("session_prefs") or {},
        "combat_active": bool(ctx.get("combat_active")),
        "world_state": ctx.get("world_state") or "",
        "turn_count": int(ctx.get("turn_count") or 0),
        "session_id": GAME_SESSION.get("session_id"),
    }


@router.get("/god/state")
def get_god_state():
    ctx = GAME_SESSION.get("context")
    if not ctx:
        raise HTTPException(status_code=400, detail="Game not initialized")
    return _client_projection(ctx)


@router.post("/god/edit")
def post_god_edit(body: GodEditBody):
    """Apply one batch of typed ops.

    Any failed op rolls the batch back and skips save. A clean batch saves
    once. If that save fails, the batch is rolled back: no draft write and no
    analyst-generation bump. The error is returned.
    """
    ctx = GAME_SESSION.get("context")
    if not ctx:
        raise HTTPException(status_code=400, detail="Game not initialized")
    try:
        acquire_session_mutation("god edit")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex))
    try:
        def _save_committed_batch() -> None:
            sid = save_session(
                ctx,
                session_id=GAME_SESSION.get("session_id"),
                label=GAME_SESSION.get("session_label"),
                turn_log=_sanitize_turn_log_for_persistence(GAME_SESSION.get("turn_log", [])),
            )
            if sid and not GAME_SESSION.get("session_id"):
                GAME_SESSION["session_id"] = sid

        result = apply_god_edit_batch(
            ctx,
            body.ops or [],
            on_success=_save_committed_batch,
        )
        # A failed op or a failed save rolls the batch back. Do not publish it.
        if not result.get("committed"):
            payload = _client_projection(ctx)
            payload["applied"] = []
            payload["errors"] = result.get("errors") or []
            payload["status"] = "edited"
            return payload
        # Keep Unlock/God sim edits on the active draft take so select/rewind restore them.
        try:
            from api.play_runtime import store_live_on_active_draft

            store_live_on_active_draft(ctx, autosave=True)
        except Exception as ex:
            print(f"[API] god edit draft write-back warning: {ex}")
        write_mechanical_command_checkpoint(ctx)
        bump_analyst_generation()
        abandon_pending_extract()
        payload = _client_projection(ctx)
        payload["applied"] = result.get("applied") or []
        payload["errors"] = result.get("errors") or []
        payload["status"] = "edited"
        return payload
    finally:
        release_session_mutation()
