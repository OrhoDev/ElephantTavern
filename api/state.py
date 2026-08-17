from __future__ import annotations

import copy
import threading
from collections import OrderedDict
from contextlib import contextmanager
from typing import Any, Dict, Iterator, Optional

from engine.state_manager import StateManager

from api.validators import default_world_slug as _default_world_slug

# Global session - fine for single-player local use.
GAME_SESSION: Dict[str, Any] = {}

GLOBAL_STATUS: Dict[str, Any] = {"groq": "ACTIVE", "reset_time": ""}

# One process-global session means two overlapping mutations interleave reads and writes
# on the same context dict, so the loser silently overwrites the winner. The guard admits
# one mutation at a time and rejects the rest rather than queueing them: a queued second
# turn would have been composed against state the player never saw.
_MUTATION_GUARD = threading.Lock()
_ACTIVE_MUTATION: Optional[str] = None

# Bounded because it lives for the process lifetime; only recent retries need to hit.
_MAX_REMEMBERED_REQUESTS = 32


class SessionBusyError(RuntimeError):
    """Raised when a session mutation is attempted while another is in flight."""

    def __init__(self, active_operation: Optional[str]) -> None:
        self.active_operation = active_operation or "another operation"
        super().__init__(f"Session is busy with {self.active_operation}")


def acquire_session_mutation(operation: str) -> None:
    """Claim exclusive access to the live session, or raise SessionBusyError."""
    global _ACTIVE_MUTATION
    if not _MUTATION_GUARD.acquire(blocking=False):
        raise SessionBusyError(_ACTIVE_MUTATION)
    _ACTIVE_MUTATION = operation


def release_session_mutation() -> None:
    global _ACTIVE_MUTATION
    if _MUTATION_GUARD.locked():
        _ACTIVE_MUTATION = None
        _MUTATION_GUARD.release()


@contextmanager
def session_mutation(operation: str) -> Iterator[None]:
    acquire_session_mutation(operation)
    try:
        yield
    finally:
        release_session_mutation()


def current_analyst_generation() -> int:
    """Monotonic token invalidated by rewind/load/init/regen/draft switch."""
    try:
        return int(GAME_SESSION.get("analyst_generation") or 0)
    except (TypeError, ValueError):
        return 0


def bump_analyst_generation() -> int:
    """Invalidate in-flight deferred analysts. Call when live identity changes."""
    n = current_analyst_generation() + 1
    GAME_SESSION["analyst_generation"] = n
    ctx = GAME_SESSION.get("context")
    if isinstance(ctx, dict):
        ctx["_analyst_generation"] = n
    return n


def _request_cache() -> "OrderedDict[str, Dict[str, Any]]":
    cache = GAME_SESSION.get("_completed_requests")
    if not isinstance(cache, OrderedDict):
        cache = OrderedDict()
        GAME_SESSION["_completed_requests"] = cache
    return cache


def recall_completed_request(request_id: str) -> Optional[Dict[str, Any]]:
    """
    Return the stored result of an already-applied request.

    A turn is not a safe operation to repeat: a client retry after a dropped connection
    would advance the turn counter and re-apply mechanics a second time.
    """
    key = str(request_id or "").strip()
    if not key:
        return None
    return _request_cache().get(key)


def remember_completed_request(request_id: str, payload: Dict[str, Any]) -> None:
    key = str(request_id or "").strip()
    if not key:
        return
    cache = _request_cache()
    cache[key] = payload
    cache.move_to_end(key)
    while len(cache) > _MAX_REMEMBERED_REQUESTS:
        cache.popitem(last=False)


def get_groq_api_key_override() -> Optional[str]:
    v = GAME_SESSION.get("groq_api_key_override")
    return str(v).strip() if isinstance(v, str) and str(v).strip() else None


def has_groq_session_override() -> bool:
    return bool(get_groq_api_key_override())


def sync_ui_prefs_into_context() -> None:
    """Merge runtime UI inference prefs + optional API key override into active context."""
    ctx = GAME_SESSION.get("context")
    if not ctx:
        return
    base = dict(ctx.get("inference") or {})
    overlay = GAME_SESSION.get("inference")
    if overlay:
        base.update(overlay)
    ctx["inference"] = base
    if "groq_api_key_override" in GAME_SESSION:
        ctx["groq_api_key_override"] = GAME_SESSION["groq_api_key_override"]


def _context_has_valid_state_manager(ctx: Dict[str, Any]) -> bool:
    if not isinstance(ctx, dict):
        return False
    sm = ctx.get("state_manager")
    return sm is not None and hasattr(sm, "config")


def _rehydrate_runtime_context(ctx: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(ctx, dict):
        ctx = {}
    if _context_has_valid_state_manager(ctx):
        return ctx

    world_name = None
    hint = ctx.pop("_rehydrate_world", None)
    if isinstance(hint, str) and hint.strip():
        world_name = hint.strip()

    candidate = ctx.get("state_manager")
    if not world_name and hasattr(candidate, "world_name"):
        world_name = candidate.world_name
    elif not world_name and isinstance(candidate, str) and candidate.strip():
        world_name = candidate.strip()

    live_ctx = GAME_SESSION.get("context")
    if not world_name and isinstance(live_ctx, dict):
        live_sm = live_ctx.get("state_manager")
        if hasattr(live_sm, "world_name"):
            world_name = live_sm.world_name

    if not world_name:
        world_name = _default_world_slug()

    state = StateManager(world_name=str(world_name))
    if bool(ctx.get("standalone")):
        state.world_rules = {}
    ctx["state_manager"] = state
    return ctx


def deepcopy_context(ctx: Dict[str, Any]) -> Dict[str, Any]:
    """
    Deep-copy a play context and attach a fresh StateManager.

    ``state_manager`` embeds in-memory SQLite FTS handles (NCE + techniques)
    that cannot be pickled or ``copy.deepcopy``'d - strip before copy, then
    rehydrate from ``_rehydrate_world`` (or live session / default).
    """
    if not isinstance(ctx, dict):
        return {}
    sm = ctx.get("state_manager")
    world_name = None
    if sm is not None:
        if hasattr(sm, "world_name"):
            world_name = str(getattr(sm, "world_name", "") or "").strip() or None
        elif isinstance(sm, str) and sm.strip():
            world_name = sm.strip()
    standalone = bool(ctx.get("standalone"))
    hint = ctx.get("_rehydrate_world")
    if not world_name and isinstance(hint, str) and hint.strip():
        world_name = hint.strip()
    stripped = {k: v for k, v in ctx.items() if k != "state_manager"}
    cloned = copy.deepcopy(stripped)
    if world_name:
        cloned["_rehydrate_world"] = world_name
    out = _rehydrate_runtime_context(cloned)
    if standalone and out.get("state_manager") is not None:
        out["standalone"] = True
        out["state_manager"].world_rules = {}
    return out
