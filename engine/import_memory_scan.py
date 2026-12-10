"""Opt-in retroactive Character DM analyst over imported chat history.

Walks a parked Character DM turn_log in chunks, runs the sandbox-only analyst
(persist_changes=False), persists ESE onto that parked session's memory id,
promotes lore into the dm_* sandbox, and saves the session snapshot. Never
writes shared world ESE. Live-roster merge uses an optional ``live_session_fn``
from the API; this module never imports ``GAME_SESSION``.
"""

from __future__ import annotations

import copy
import threading
import uuid
from typing import Any, Callable, Dict, List, Optional, Sequence

CHUNK_SIZE = 10
MAX_TURNS_SCANNED = 200

_JOBS: Dict[str, Dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()


class ImportMemoryScanError(ValueError):
    """User-facing scan failure."""


def chunk_turn_log(
    turn_log: Sequence[Any],
    *,
    chunk_size: int = CHUNK_SIZE,
    max_turns: int = MAX_TURNS_SCANNED,
) -> List[List[Dict[str, Any]]]:
    """Split imported turns into analyst-sized batches. Skips empty entries."""
    size = max(1, int(chunk_size or CHUNK_SIZE))
    cap = max(1, int(max_turns or MAX_TURNS_SCANNED))
    usable: List[Dict[str, Any]] = []
    for entry in turn_log or []:
        if not isinstance(entry, dict):
            continue
        if not _turn_has_text(entry):
            continue
        usable.append(entry)
        if len(usable) >= cap:
            break
    chunks: List[List[Dict[str, Any]]] = []
    for i in range(0, len(usable), size):
        chunks.append(usable[i : i + size])
    return chunks


def start_import_memory_scan(
    session_id: str,
    *,
    live_session_fn: Optional[Callable[[], Any]] = None,
) -> Dict[str, Any]:
    """Queue a background scan. Idempotent while a job is queued or running."""
    sid = str(session_id or "").strip()
    if not sid:
        raise ImportMemoryScanError("Missing session id.")
    with _JOBS_LOCK:
        existing = _JOBS.get(sid)
        if existing and str(existing.get("status") or "") in {"queued", "running"}:
            return _public_job(existing)
    pkg = _load_character_dm_package(sid)
    chunks = chunk_turn_log(pkg.get("turn_log") or [])
    job = {
        "job_id": str(uuid.uuid4()),
        "session_id": sid,
        "status": "queued",
        "turns_total": sum(len(c) for c in chunks),
        "turns_scanned": 0,
        "chunks_done": 0,
        "chunks_total": len(chunks),
        "extraction_count": 0,
        "error": "",
    }
    with _JOBS_LOCK:
        existing = _JOBS.get(sid)
        if existing and str(existing.get("status") or "") in {"queued", "running"}:
            return _public_job(existing)
        _JOBS[sid] = job
    threading.Thread(
        target=_run_job,
        args=(sid,),
        kwargs={"live_session_fn": live_session_fn},
        daemon=True,
    ).start()
    return _public_job(job)


def get_import_memory_scan(session_id: str) -> Optional[Dict[str, Any]]:
    sid = str(session_id or "").strip()
    if not sid:
        return None
    with _JOBS_LOCK:
        job = _JOBS.get(sid)
        if not job:
            return None
        return _public_job(job)


def run_import_memory_scan_now(
    session_id: str,
    *,
    ask_fn: Optional[Callable] = None,
    live_session_fn: Optional[Callable[[], Any]] = None,
) -> Dict[str, Any]:
    """Run a scan on this thread (tests / workers). Seeds job metadata first."""
    sid = str(session_id or "").strip()
    if not sid:
        raise ImportMemoryScanError("Missing session id.")
    pkg = _load_character_dm_package(sid)
    chunks = chunk_turn_log(pkg.get("turn_log") or [])
    job = {
        "job_id": str(uuid.uuid4()),
        "session_id": sid,
        "status": "queued",
        "turns_total": sum(len(c) for c in chunks),
        "turns_scanned": 0,
        "chunks_done": 0,
        "chunks_total": len(chunks),
        "extraction_count": 0,
        "error": "",
    }
    with _JOBS_LOCK:
        _JOBS[sid] = job
    _run_job(sid, ask_fn=ask_fn, live_session_fn=live_session_fn)
    out = get_import_memory_scan(sid)
    if not out:
        raise ImportMemoryScanError("Memory scan produced no status.")
    if out.get("status") == "failed":
        raise ImportMemoryScanError(str(out.get("error") or "Memory scan failed."))
    return out


def _public_job(job: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "job_id": str(job.get("job_id") or ""),
        "session_id": str(job.get("session_id") or ""),
        "status": str(job.get("status") or "queued"),
        "turns_total": int(job.get("turns_total") or 0),
        "turns_scanned": int(job.get("turns_scanned") or 0),
        "chunks_done": int(job.get("chunks_done") or 0),
        "chunks_total": int(job.get("chunks_total") or 0),
        "extraction_count": int(job.get("extraction_count") or 0),
        "error": str(job.get("error") or ""),
    }


def _patch_job(session_id: str, **fields: Any) -> None:
    with _JOBS_LOCK:
        job = _JOBS.get(session_id)
        if not job:
            return
        job.update(fields)


def _load_character_dm_package(session_id: str) -> Dict[str, Any]:
    from engine.context import load_session

    pkg = load_session(session_id)
    if not isinstance(pkg, dict):
        raise ImportMemoryScanError("Session not found.")
    ctx = pkg.get("context") if isinstance(pkg.get("context"), dict) else {}
    meta = pkg.get("metadata") if isinstance(pkg.get("metadata"), dict) else {}
    chat_mode = str(ctx.get("chat_mode") or meta.get("chat_mode") or "").strip().lower()
    if chat_mode != "character_dm":
        raise ImportMemoryScanError("Memory scan is only for Character DM sessions.")
    if not bool(ctx.get("memory_isolated", True)):
        raise ImportMemoryScanError("Memory scan is only for isolated Character DM sessions.")
    turn_log = pkg.get("turn_log")
    if not isinstance(turn_log, list):
        raise ImportMemoryScanError("Session has no turn history.")
    return pkg


def _turn_has_text(entry: Dict[str, Any]) -> bool:
    if str(entry.get("user_input") or "").strip():
        return True
    return bool(_panels_narration(entry.get("panels")))


def _panels_narration(panels: Any) -> str:
    bits: List[str] = []
    for panel in panels or []:
        if not isinstance(panel, dict):
            continue
        if str(panel.get("type") or "") == "user_action":
            continue
        text = str(panel.get("text") or "").strip()
        if text:
            bits.append(text)
    return "\n".join(bits)


def _chunk_analyst_message(chunk: Sequence[Dict[str, Any]], player_label: str) -> str:
    from engine.message_format import format_analyst_turn_message

    parts: List[str] = []
    for entry in chunk:
        if not isinstance(entry, dict):
            continue
        user = str(entry.get("user_input") or "").strip()
        narr = _panels_narration(entry.get("panels"))
        line = format_analyst_turn_message(player_label, user, narr)
        if line.strip():
            parts.append(line.strip())
    return "\n\n".join(parts)


def _chunk_turn_number(chunk: Sequence[Dict[str, Any]]) -> int:
    n = 0
    for entry in chunk:
        if not isinstance(entry, dict):
            continue
        try:
            n = max(n, int(entry.get("turn") or 0))
        except (TypeError, ValueError):
            continue
    return n


def _count_extractions(analyst_out: Any) -> int:
    if not isinstance(analyst_out, dict):
        return 0
    rows = analyst_out.get("extractions") or []
    n = 0
    for row in rows:
        if isinstance(row, dict) and row.get("committed"):
            n += 1
    return n


def _maybe_merge_live_session(
    session_id: str,
    work_ctx: Dict[str, Any],
    live_session_fn: Optional[Callable[[], Any]] = None,
) -> None:
    if not callable(live_session_fn):
        return
    try:
        live = live_session_fn()
    except Exception:
        return
    if not isinstance(live, dict):
        return
    from engine.roster_merge import merge_character_roster_from_snapshot

    live_sid = str(live.get("session_id") or "").strip()
    if live_sid != session_id:
        return
    live_ctx = live.get("context")
    if not isinstance(live_ctx, dict):
        return
    try:
        scan_turn = int(work_ctx.get("turn_count") or 0)
    except (TypeError, ValueError):
        scan_turn = 0
    # Roster merge already refuses when the live turn is not this scan turn.
    # Passing it stops a scan that started earlier from writing those vitals
    # onto a session the player has since advanced.
    merge_character_roster_from_snapshot(live_ctx, work_ctx, turn_no=scan_turn)


def _run_job(
    session_id: str,
    *,
    ask_fn: Optional[Callable] = None,
    live_session_fn: Optional[Callable[[], Any]] = None,
) -> None:
    from engine.analyst import execute_analyst_pipeline
    from engine.context import save_session, user_character_label_for_prompt
    from engine.dm_sandbox import (
        is_dm_sandbox_world,
        maybe_mint_sandbox_location,
        maybe_promote_sandbox_lore,
    )
    from engine.ese_apply import persist_applied_ese_ops
    from engine.llm_router import make_analyst_ask_fns, make_classifier_ask_fns
    from engine.memory.policy import enable_event_sourced_mode
    from engine.memory_store import ensure_memory_event_id
    from engine.model_config import get_routing_config
    from engine.state_manager import StateManager, close_state_manager

    _patch_job(session_id, status="running")
    sm = None
    try:
        pkg = _load_character_dm_package(session_id)
        ctx = copy.deepcopy(pkg.get("context") or {})
        turn_log = list(pkg.get("turn_log") or [])
        label = str((pkg.get("metadata") or {}).get("label") or ctx.get("scene") or "").strip()
        wid = str(ctx.get("sandbox_world_id") or "").strip().lower()
        if is_dm_sandbox_world(wid):
            try:
                sm = StateManager(world_name=wid)
                ctx["state_manager"] = sm
            except Exception:
                sm = None
        enable_event_sourced_mode(ctx)
        ensure_memory_event_id(ctx)
        from engine.context.session_lifecycle import seed_episodic_turns_from_turn_log

        seed_episodic_turns_from_turn_log(ctx, turn_log)
        chunks = chunk_turn_log(turn_log)
        ctx["_dpr_mode"] = "social"
        player_label = user_character_label_for_prompt(ctx)
        routing_cfg = get_routing_config()
        analyst_fn = ask_fn or make_analyst_ask_fns(routing_cfg)
        classifier_fn = make_classifier_ask_fns(routing_cfg) if ask_fn is None else ask_fn
        extracted = 0
        scanned = 0
        for i, chunk in enumerate(chunks):
            message = _chunk_analyst_message(chunk, player_label)
            last_turn = _chunk_turn_number(chunk)
            if last_turn:
                ctx["turn_count"] = last_turn
            if message.strip():
                out = execute_analyst_pipeline(
                    message,
                    ctx,
                    analyst_fn,
                    classifier_ask_fn=classifier_fn,
                    persist_changes=False,
                )
                extracted += _count_extractions(out)
                try:
                    persist_applied_ese_ops(
                        (out or {}).get("ese_ledger") or {},
                        ctx,
                        session_id=ensure_memory_event_id(ctx),
                        turn_number=int(last_turn or ctx.get("turn_count") or 0),
                    )
                except Exception:
                    pass
                try:
                    maybe_promote_sandbox_lore(ctx, list((out or {}).get("extractions") or []))
                except Exception:
                    pass
                try:
                    scene_label = str(ctx.get("scene") or "").strip()
                    if scene_label:
                        maybe_mint_sandbox_location(ctx, scene_label)
                    for ext in (out or {}).get("extractions") or []:
                        if not isinstance(ext, dict) or not ext.get("committed"):
                            continue
                        if str(ext.get("attribute") or "") == "location.current":
                            maybe_mint_sandbox_location(ctx, str(ext.get("new_value") or ""))
                except Exception:
                    pass
            scanned += len(chunk)
            save_session(ctx, session_id=session_id, label=label or None, turn_log=turn_log)
            _patch_job(
                session_id,
                status="running",
                turns_scanned=scanned,
                chunks_done=i + 1,
                extraction_count=extracted,
            )
        _maybe_merge_live_session(session_id, ctx, live_session_fn)
        try:
            from engine.memory.replay import write_checkpoint

            write_checkpoint(ctx)
        except Exception:
            pass
        _patch_job(
            session_id,
            status="done",
            turns_scanned=scanned,
            chunks_done=len(chunks),
            extraction_count=extracted,
        )
    except ImportMemoryScanError as ex:
        _patch_job(session_id, status="failed", error=str(ex))
    except Exception as ex:
        _patch_job(session_id, status="failed", error=str(ex) or "Memory scan failed.")
    finally:
        if sm is not None:
            try:
                close_state_manager(sm)
            except Exception:
                pass
