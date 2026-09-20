"""God Mode HTTP: typed live-context + SQLite writes. Not a SQL console."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.init_runtime import _play_world_id, sanitize_characters_for_client
from api.play_runtime import _sanitize_turn_log_for_persistence
from api.routers.session import _scene_display
from api.state import (
    GAME_SESSION,
    SessionBusyError,
    acquire_session_mutation,
    bump_analyst_generation,
    release_session_mutation,
    wait_analyst_idle,
)
from engine.context import save_session
from engine.god_mode import apply_god_ops, god_snapshot

router = APIRouter(tags=["god"])

_ANALYST_WAIT = "Deferred analyst is still running; retry after it finishes."


class GodEditBody(BaseModel):
    ops: List[Dict[str, Any]] = []


def _wait_idle() -> None:
    if not wait_analyst_idle():
        bump_analyst_generation()
        raise HTTPException(status_code=409, detail=_ANALYST_WAIT)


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
    ctx = GAME_SESSION.get("context")
    if not ctx:
        raise HTTPException(status_code=400, detail="Game not initialized")
    _wait_idle()
    try:
        acquire_session_mutation("god edit")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex))
    try:
        result = apply_god_ops(ctx, body.ops or [])
        try:
            sid = save_session(
                ctx,
                session_id=GAME_SESSION.get("session_id"),
                label=GAME_SESSION.get("session_label"),
                turn_log=_sanitize_turn_log_for_persistence(GAME_SESSION.get("turn_log", [])),
            )
            if sid and not GAME_SESSION.get("session_id"):
                GAME_SESSION["session_id"] = sid
        except Exception as ex:
            print(f"[API] god edit save warning: {ex}")
        bump_analyst_generation()
        payload = _client_projection(ctx)
        payload["applied"] = result.get("applied") or []
        payload["errors"] = result.get("errors") or []
        payload["status"] = "edited"
        return payload
    finally:
        release_session_mutation()
