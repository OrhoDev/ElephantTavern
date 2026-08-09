from __future__ import annotations

from typing import Any, Dict

from fastapi import HTTPException

from api.state import GAME_SESSION


def get_game_context() -> Dict[str, Any]:
    """Return active play context or raise 400 if the session is not initialized."""
    ctx = GAME_SESSION.get("context")
    if not ctx:
        raise HTTPException(status_code=400, detail="Game not initialized")
    return ctx


def require_context() -> Dict[str, Any]:
    """Alias for get_game_context()."""
    return get_game_context()
