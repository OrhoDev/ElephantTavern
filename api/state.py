from __future__ import annotations

import asyncio
import copy
import threading
from collections import OrderedDict
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

from fastapi import HTTPException

from engine.prompt_overrides import TALK, set_world_source
from engine.state_manager import StateManager

from api.validators import default_world_slug as _default_world_slug
from api.context_validators import context_has_valid_state_manager as _context_has_valid_state_manager

# Global session - fine for single-player local use.
GAME_SESSION: Dict[str, Any] = {}


def get_game_context() -> Dict[str, Any]:
    """Return active play context or raise 400 if the session is not initialized."""
    ctx = GAME_SESSION.get("context")
    if not ctx:
        raise HTTPException(status_code=400, detail="Game not initialized")
    return ctx


def _world_being_played() -> str:
    """For the tuning set of a world. Talk chats have a sandbox world each, so they count as one."""
    manager = (GAME_SESSION.get("context") or {}).get("state_manager")
    world = str(getattr(manager, "world_name", "") or "").strip().lower()
    return TALK if world.startswith("dm_") else world


set_world_source(_world_being_played)

GLOBAL_STATUS: Dict[str, Any] = {"groq": "ACTIVE", "reset_time": ""}

# Single-session lock: reject overlapping mutations.
_MUTATION_GUARD = threading.Lock()
_ACTIVE_MUTATION: Optional[str] = None

# Deferred analyst idle gate: timeline routes may wait; later beats stay queued
# until the worker drains them. The queue does not drop a turn to bound RAM.
ANALYST_IDLE_TIMEOUT_S = 180.0
_ANALYST_IDLE = threading.Event()
_ANALYST_IDLE.set()
_ANALYST_JOB_LOCK = threading.Lock()
_ANALYST_JOB_SEQ = 0
_ANALYST_JOB_DRAFT: Optional[int] = None
_ANALYST_JOB_GENERATION: Optional[int] = None
_COALESCED_ANALYST_LOCK = threading.Lock()
_COALESCED_ANALYST: List[Dict[str, Any]] = []
_QUEUE_UNSET = object()

_MAX_REMEMBERED_REQUESTS = 32


class SessionBusyError(RuntimeError):
    """Raised when a session mutation is attempted while another is in flight."""

    def __init__(self, active_operation: Optional[str]) -> None:
        self.active_operation = active_operation or "another operation"
        super().__init__(f"Session is busy with {self.active_operation}")


def acquire_session_mutation(
    operation: str,
    *,
    blocking: bool = False,
    timeout: float = 0.0,
) -> None:
    """Claim exclusive access to the live session, or raise SessionBusyError.

    Play routes use the non-blocking form so a second click 409s immediately.
    The deferred analyst worker may block briefly for its publish window so a
    god-mode patch that sneaks in between idle-wait and lock does not drop a
    valid merge on the floor.
    """
    global _ACTIVE_MUTATION
    if blocking:
        wait = None if timeout <= 0 else timeout
        if not _MUTATION_GUARD.acquire(blocking=True, timeout=wait):
            raise SessionBusyError(_ACTIVE_MUTATION)
    elif not _MUTATION_GUARD.acquire(blocking=False):
        raise SessionBusyError(_ACTIVE_MUTATION)
    _ACTIVE_MUTATION = operation


def release_session_mutation() -> None:
    global _ACTIVE_MUTATION
    if _MUTATION_GUARD.locked():
        _ACTIVE_MUTATION = None
        _MUTATION_GUARD.release()


def session_mutation_active() -> bool:
    return _MUTATION_GUARD.locked()


def refresh_pins_frozen_on_context(ctx: Optional[Dict[str, Any]]) -> None:
    if not isinstance(ctx, dict):
        return
    from engine.session_locks import sync_pins_frozen_flag

    sync_pins_frozen_flag(
        ctx,
        analyst_pending=analyst_pending_for_live(),
        session_busy=session_mutation_active(),
    )


@contextmanager
def session_mutation(operation: str) -> Iterator[None]:
    acquire_session_mutation(operation)
    try:
        yield
    finally:
        release_session_mutation()


def current_analyst_generation() -> int:
    """Monotonic token invalidated by rewind/load/init/regen — not draft select."""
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
    # A bump invalidates the take the player is on. Earlier beats already queued
    # stay in the FIFO; their own turn row decides whether they may still commit.
    # An empty log or a missing/unparsable turn number is not that take, so it
    # must not discard the other beats.
    turn_log = GAME_SESSION.get("turn_log") or []
    latest = turn_log[-1] if isinstance(turn_log, list) and turn_log else None
    raw_turn = latest.get("turn") if isinstance(latest, dict) else None
    if raw_turn is not None and raw_turn != "":
        try:
            drop_coalesced_for_turn(int(raw_turn))
        except (TypeError, ValueError):
            pass
    # Unstick waiters on rewind/load/regen when no worker holds the gate. A live
    # worker keeps the gate cleared until its finally drains the coalesce queue.
    if not analyst_worker_busy():
        mark_analyst_idle()
    return n


def set_coalesced_analyst(
    deferred_payload: Dict[str, Any],
    context_snapshot: Dict[str, Any],
    turn_no: int,
    *,
    prepared_analyst_out: Optional[Dict[str, Any]] = None,
    prepared_scene_tail: Optional[Dict[str, Any]] = None,
    lock_retries: int = 0,
    generation: Any = _QUEUE_UNSET,
    session_id: Any = _QUEUE_UNSET,
) -> None:
    """Queue a deferred-analyst job until the worker drains it.

    Narration for the turn is already saved. A long queue must not discard that
    turn's extract. A hung worker still times out on its own; this list does not
    block the player.
    """
    if generation is _QUEUE_UNSET:
        generation = current_analyst_generation()
    else:
        try:
            generation = int(generation)
        except (TypeError, ValueError):
            generation = current_analyst_generation()
    if session_id is _QUEUE_UNSET:
        session_id = GAME_SESSION.get("session_id")
    try:
        retries = int(lock_retries or 0)
    except (TypeError, ValueError):
        retries = 0
    job = {
        "deferred_payload": deferred_payload,
        "context_snapshot": context_snapshot,
        "turn_no": int(turn_no),
        "session_id": session_id,
        "generation": generation,
        "lock_retries": retries,
    }
    if isinstance(prepared_analyst_out, dict):
        job["prepared_analyst_out"] = prepared_analyst_out
    if isinstance(prepared_scene_tail, dict):
        job["prepared_scene_tail"] = prepared_scene_tail
    with _COALESCED_ANALYST_LOCK:
        _COALESCED_ANALYST.append(job)


def take_coalesced_analyst() -> Optional[Dict[str, Any]]:
    """Pop the oldest pending deferred-analyst job, if any."""
    global _COALESCED_ANALYST
    with _COALESCED_ANALYST_LOCK:
        if not _COALESCED_ANALYST:
            return None
        return _COALESCED_ANALYST.pop(0)


def drop_coalesced_for_turn(turn_no: int) -> None:
    """Drop queued jobs for one take. Earlier beats stay queued."""
    global _COALESCED_ANALYST
    try:
        target = int(turn_no)
    except (TypeError, ValueError):
        return
    with _COALESCED_ANALYST_LOCK:
        _COALESCED_ANALYST = [
            job for job in _COALESCED_ANALYST
            if int(job.get("turn_no") or 0) != target
        ]


def clear_coalesced_analyst() -> None:
    global _COALESCED_ANALYST
    with _COALESCED_ANALYST_LOCK:
        _COALESCED_ANALYST = []


def mark_analyst_busy(
    draft_index: int = 0,
    generation: Optional[int] = None,
) -> int:
    """Clear the idle event for a new deferred-analyst job. Returns that job id."""
    global _ANALYST_JOB_SEQ, _ANALYST_JOB_DRAFT, _ANALYST_JOB_GENERATION
    gen = current_analyst_generation() if generation is None else int(generation)
    try:
        draft = int(draft_index or 0)
    except (TypeError, ValueError):
        draft = 0
    with _ANALYST_JOB_LOCK:
        _ANALYST_JOB_SEQ += 1
        job_id = _ANALYST_JOB_SEQ
        _ANALYST_JOB_DRAFT = draft
        _ANALYST_JOB_GENERATION = gen
        _ANALYST_IDLE.clear()
        return job_id


def mark_analyst_idle(job_id: Optional[int] = None) -> None:
    """Set idle when ``job_id`` is current, or unconditionally when omitted."""
    global _ANALYST_JOB_DRAFT, _ANALYST_JOB_GENERATION
    with _ANALYST_JOB_LOCK:
        if job_id is None or job_id == _ANALYST_JOB_SEQ:
            _ANALYST_IDLE.set()
            _ANALYST_JOB_DRAFT = None
            _ANALYST_JOB_GENERATION = None


def analyst_gate_held_by(job_id: Optional[int]) -> bool:
    """True when ``job_id`` is the worker that currently keeps the gate closed."""
    with _ANALYST_JOB_LOCK:
        return job_id is not None and job_id == _ANALYST_JOB_SEQ and not _ANALYST_IDLE.is_set()


def analyst_worker_busy() -> bool:
    """True while a deferred-analyst thread holds the idle gate."""
    return not _ANALYST_IDLE.is_set()


def analyst_pending_for_live() -> bool:
    """True when a deferred worker is busy for the currently selected draft.

    An extract still running for output 1 must not hold the HUD spinner after
    the player flips to output 2. Next turn still uses ``analyst_worker_busy``.
    """
    if not analyst_worker_busy():
        return False
    with _ANALYST_JOB_LOCK:
        job_draft = _ANALYST_JOB_DRAFT
        job_gen = _ANALYST_JOB_GENERATION
    if job_gen is not None and int(job_gen) != current_analyst_generation():
        return False
    turn_log = GAME_SESSION.get("turn_log") or []
    live_draft = 0
    if turn_log:
        try:
            live_draft = int((turn_log[-1] or {}).get("active_draft_index") or 0)
        except (TypeError, ValueError):
            live_draft = 0
    if job_draft is None:
        return True
    return int(job_draft) == live_draft


def wait_analyst_idle(timeout: float = ANALYST_IDLE_TIMEOUT_S) -> bool:
    """Block until the deferred analyst worker is idle. True if idle."""
    return bool(_ANALYST_IDLE.wait(timeout=timeout))


async def await_idle_analyst(timeout: float = ANALYST_IDLE_TIMEOUT_S) -> bool:
    """Async wait for the deferred analyst worker. True if idle before timeout."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None,
        lambda: bool(_ANALYST_IDLE.wait(timeout=timeout)),
    )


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
    live_sm = None
    if isinstance(live_ctx, dict):
        live_sm = live_ctx.get("state_manager")
        if not world_name and hasattr(live_sm, "world_name"):
            world_name = live_sm.world_name

    if not world_name:
        world_name = _default_world_slug()

    if (
        live_sm is not None
        and hasattr(live_sm, "config")
        and str(getattr(live_sm, "world_name", "") or "").strip() == str(world_name).strip()
    ):
        ctx["state_manager"] = live_sm
        return ctx

    state = StateManager(world_name=str(world_name))
    if bool(ctx.get("standalone")):
        state.world_rules = {}
    ctx["state_manager"] = state
    return ctx


def deepcopy_context(ctx: Dict[str, Any]) -> Dict[str, Any]:
    """
    Deep-copy play context. Reattach the same StateManager.

    Catalog FTS (NCE + techniques) lives on StateManager as rebuildable RAM
    indexes. Do not clone those handles; copy play fields only.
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
    if sm is not None and hasattr(sm, "config"):
        cloned["state_manager"] = sm
        if standalone:
            cloned["standalone"] = True
        return cloned
    out = _rehydrate_runtime_context(cloned)
    if standalone and out.get("state_manager") is not None:
        out["standalone"] = True
    return out


def copy_turn_runtime(runtime: Any) -> Any:
    """Rollback copy of a turn runtime. Its contexts hold the live StateManager,
    which cannot be deep-copied."""
    if not isinstance(runtime, dict):
        return copy.deepcopy(runtime)
    out = {
        key: copy.deepcopy(value)
        for key, value in runtime.items()
        if key not in ("pre_context", "draft_contexts")
    }

    def _context(ctx: Any) -> Any:
        if not isinstance(ctx, dict):
            return copy.deepcopy(ctx)
        cloned = copy.deepcopy({k: v for k, v in ctx.items() if k != "state_manager"})
        if "state_manager" in ctx:
            cloned["state_manager"] = ctx["state_manager"]
        return cloned

    if "pre_context" in runtime:
        out["pre_context"] = _context(runtime["pre_context"])
    if "draft_contexts" in runtime:
        drafts = runtime["draft_contexts"]
        out["draft_contexts"] = [_context(c) for c in drafts] if isinstance(drafts, list) else drafts
    return out


def set_game_session_context(ctx: Dict[str, Any]) -> None:
    """Install live context and close a displaced StateManager's FTS handles."""
    prev = GAME_SESSION.get("context")
    GAME_SESSION["context"] = ctx
    prev_sm = prev.get("state_manager") if isinstance(prev, dict) else None
    new_sm = ctx.get("state_manager") if isinstance(ctx, dict) else None
    if prev_sm is not None and prev_sm is not new_sm:
        from engine.state_manager import close_state_manager

        close_state_manager(prev_sm)


def _install_studio_engine_hooks() -> None:
    from engine.studio.world_authoring import (
        install_live_session_provider,
        install_session_mutation_hooks,
    )

    install_session_mutation_hooks(
        acquire_session_mutation,
        release_session_mutation,
        SessionBusyError,
    )
    install_live_session_provider(lambda: GAME_SESSION)


_install_studio_engine_hooks()
