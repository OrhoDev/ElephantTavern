"""Deferred analyst worker: off-request-path extract, persist, and draft-slot write."""
from __future__ import annotations

import copy
import threading
from typing import Any, Dict, Optional

from engine import roster_merge as _roster_merge

from api.draft_slots import _store_post_analyst_draft_context
from api.state import (
    GAME_SESSION,
    SessionBusyError,
    acquire_session_mutation,
    refresh_pins_frozen_on_context,
    release_session_mutation,
)


def _apply_callback_promises_to_live(
    live_ctx: Dict[str, Any],
    analyst_out: Dict[str, Any],
) -> None:
    """Land callback promises from a late beat without replacing later notes."""
    if not isinstance(live_ctx, dict) or not isinstance(analyst_out, dict):
        return
    blob = analyst_out.get("callback_promises")
    rows = (blob or {}).get("rows") if isinstance(blob, dict) else None
    if not isinstance(rows, list):
        return
    from engine.director.promises import record_ledger_promise

    for row in rows:
        if not isinstance(row, dict) or not row.get("committed"):
            continue
        record_ledger_promise(
            live_ctx,
            who=str(row.get("who") or ""),
            other=str(row.get("with") or row.get("to") or ""),
            what=str(row.get("what") or ""),
            status=str(row.get("status") or "open"),
        )


def _draft_committed_player_location(analyst_out: Dict[str, Any], live_ctx: Dict[str, Any]) -> bool:
    """True when this draft's ledger actually relocated the session player."""
    from engine.context import get_active_character
    from engine.context.runtime import is_session_player

    ledger = analyst_out.get("ese_ledger") if isinstance(analyst_out, dict) else None
    ops = (ledger or {}).get("applied_ops") if isinstance(ledger, dict) else None
    if not isinstance(ops, list):
        ops = analyst_out.get("extractions") if isinstance(analyst_out, dict) else None
    if not isinstance(ops, list):
        return False
    for op in ops:
        if not isinstance(op, dict) or not op.get("committed"):
            continue
        if str(op.get("type") or "").strip().lower() != "attribute":
            continue
        if str(op.get("attribute") or "").strip() != "location.current":
            continue
        name = str(op.get("entity") or "").strip()
        if not name:
            continue
        char = get_active_character(live_ctx, name)
        if char and is_session_player(char, live_ctx):
            return True
    return False


def _apply_committed_ledger_to_live(
    live_ctx: Dict[str, Any],
    analyst_out: Dict[str, Any],
    *,
    turn_no: int,
    started_scene: str,
) -> None:
    """Patch a late beat onto the live cast without clobbering a newer turn.

    The worker snapshot is not copied over. When ``live_turn > turn_no``, combat,
    relations, and stance stay with the turn that already owns the session.
    Location still applies unless that newer turn already owns the scene.
    """
    if not isinstance(live_ctx, dict):
        return
    ledger = analyst_out.get("ese_ledger") if isinstance(analyst_out, dict) else None
    ops = (ledger or {}).get("applied_ops") if isinstance(ledger, dict) else None
    if not isinstance(ops, list):
        return
    try:
        live_turn = int(live_ctx.get("turn_count") or 0)
    except (TypeError, ValueError):
        live_turn = 0
    try:
        move_turn = int(live_ctx.get("_explicit_location_move_turn"))
    except (TypeError, ValueError):
        move_turn = 0
    live_scene = str(live_ctx.get("scene") or "").strip()
    newer_turn_owns_live = live_turn > int(turn_no)
    newer_owns_scene = newer_turn_owns_live and (
        move_turn > int(turn_no)
        or bool(started_scene and live_scene and live_scene != started_scene)
    )
    from engine.context import get_active_character

    for op in ops:
        if not isinstance(op, dict) or not op.get("committed"):
            continue
        op_type = str(op.get("type") or "").strip().lower()
        if op_type == "combat_state" and "combat_active" in op:
            if newer_turn_owns_live:
                continue
            live_ctx["combat_active"] = bool(op.get("combat_active"))
            continue
        if op_type == "relation":
            if newer_turn_owns_live:
                continue
            name = str(op.get("subject") or op.get("entity") or "").strip()
            stance = str(op.get("valence") or op.get("predicate") or "").strip()
            if not name or not stance:
                continue
            who = get_active_character(live_ctx, name)
            if not isinstance(who, dict):
                continue
            state = who.get("state")
            if not isinstance(state, dict):
                state = {}
                who["state"] = state
            status = state.get("status")
            if not isinstance(status, dict):
                status = {}
                state["status"] = status
            status["stance"] = stance
            continue
        if op_type in {"spawn_entity", "despawn_entity"} and op.get("source") == "analyst_cast":
            # Somebody the last beat brought in or let go, while the place is the same.
            if not newer_owns_scene:
                from engine.presence import add_entity_to_active_scene, remove_entity_from_active_scene

                who_id = str(op.get("entity_id") or "")
                if op_type == "spawn_entity":
                    add_entity_to_active_scene(who_id, live_ctx)
                else:
                    remove_entity_from_active_scene(who_id, live_ctx)
            continue
        if op_type != "attribute":
            continue
        attribute = str(op.get("attribute") or op.get("key") or "").strip()
        name = str(op.get("entity") or "").strip()
        if not attribute or not name:
            continue
        if attribute == "location.current" and newer_owns_scene:
            continue
        who = get_active_character(live_ctx, name)
        if not isinstance(who, dict):
            continue
        new_val = op.get("new_value")
        if attribute == "location.current" and isinstance(new_val, str) and new_val.strip():
            label = new_val.strip()
            loc = who.get("location")
            if isinstance(loc, dict):
                loc["current"] = label
            else:
                who["location"] = {"current": label}
            if not newer_owns_scene:
                from engine.presence.boundary import apply_player_location_follow

                apply_player_location_follow(live_ctx, name, label)
            continue
        if attribute in ("status.mood", "status.emotional_state"):
            continue
        if attribute == "status.stance":
            if newer_turn_owns_live:
                continue
            state = who.get("state")
            if not isinstance(state, dict):
                state = {}
                who["state"] = state
            status = state.get("status")
            if not isinstance(status, dict):
                status = {}
                state["status"] = status
            status["stance"] = new_val


# One requeue after the publish lock times out. A second timeout does not
# enqueue again, so a held lock cannot spin the worker.
_LOCK_TIMEOUT_REQUEUE_LIMIT = 1


def launch_deferred_analyst(
    deferred_payload: Dict[str, Any],
    context_snapshot: Dict[str, Any],
    turn_no: int,
    *,
    prepared_analyst_out: Optional[Dict[str, Any]] = None,
    prepared_scene_tail: Optional[Dict[str, Any]] = None,
    lock_retries: int = 0,
    queued_generation: Optional[int] = None,
    holding_job: Optional[int] = None,
) -> None:
    """Read one beat in the background. ``holding_job`` is the finishing worker's id
    when it hands over the gate it still holds."""
    import os

    from api.state import (
        analyst_gate_held_by,
        analyst_worker_busy,
        current_analyst_generation,
        mark_analyst_busy,
        mark_analyst_idle,
        set_coalesced_analyst,
        take_coalesced_analyst,
    )

    if analyst_worker_busy() and not analyst_gate_held_by(holding_job):
        # Keep every accepted turn. Passing the prepared extract through matters
        # when a lock-timeout retry lands while another worker is still busy.
        gen_kw: Dict[str, Any] = {}
        if queued_generation is not None:
            gen_kw["generation"] = queued_generation
        set_coalesced_analyst(
            deferred_payload,
            context_snapshot,
            turn_no,
            prepared_analyst_out=prepared_analyst_out,
            prepared_scene_tail=prepared_scene_tail,
            lock_retries=lock_retries,
            **gen_kw,
        )
        return

    launch_session_id = GAME_SESSION.get("session_id")
    launch_memory_sid = str(context_snapshot.get("memory_session_id") or "")
    if queued_generation is None:
        launch_generation = current_analyst_generation()
    else:
        try:
            launch_generation = int(queued_generation)
        except (TypeError, ValueError):
            launch_generation = current_analyst_generation()
    launch_regen_nonce = str(context_snapshot.get("_regen_nonce") or "")
    try:
        launch_draft_index = int(deferred_payload.get("active_draft_index") or 0)
    except (TypeError, ValueError):
        launch_draft_index = 0

    def _next_queued() -> Optional[Dict[str, Any]]:
        while True:
            job = take_coalesced_analyst()
            if job is None:
                return None
            wanted = job.get("session_id")
            if wanted is None or GAME_SESSION.get("session_id") == wanted:
                return job

    job_id = mark_analyst_busy(
        draft_index=launch_draft_index,
        generation=launch_generation,
    )
    refresh_pins_frozen_on_context(GAME_SESSION.get("context"))

    def _still_same_session(live_ctx: Any) -> bool:
        """Guard against the session being swapped or rewound while the analyst ran."""
        if not isinstance(live_ctx, dict):
            return False
        if GAME_SESSION.get("session_id") != launch_session_id:
            return False
        return str(live_ctx.get("memory_session_id") or "") == launch_memory_sid

    def _turn_log_row() -> Optional[Dict[str, Any]]:
        for row in GAME_SESSION.get("turn_log") or []:
            if isinstance(row, dict) and int(row.get("turn") or 0) == int(turn_no):
                return row
        return None

    def _row_draft_index(row: Optional[Dict[str, Any]]) -> int:
        try:
            return int((row or {}).get("active_draft_index") or 0)
        except (TypeError, ValueError):
            return 0

    def _identity_allows_extract(live_ctx: Any) -> bool:
        """True when this beat is still in the log, even if the player already sent again."""
        if not _still_same_session(live_ctx):
            return False
        row = _turn_log_row()
        if row is None:
            return False
        drafts = row.get("drafts")
        if isinstance(drafts, list) and drafts and not (0 <= launch_draft_index < len(drafts)):
            return False
        return True

    def _identity_allows_draft_slot(live_ctx: Any) -> bool:
        """True when this job may still fill ``drafts[launch_draft_index]``.

        Per-draft snapshots must survive draft select and regen on the same turn:
        live ``_regen_nonce`` / analyst generation track the *active* take, not
        every in-flight worker. Only session swap, a missing row, or a missing
        draft slot aborts the slot write. A later send does not.
        """
        if not _identity_allows_extract(live_ctx):
            return False
        if int(live_ctx.get("turn_count") or 0) != int(turn_no):
            return False
        return True

    def _identity_allows_slot_write(live_ctx: Any) -> bool:
        return _identity_allows_draft_slot(live_ctx)

    def _identity_allows_commit(live_ctx: Any) -> bool:
        """Live merge for this take, including after the player has sent the next line.

        A regenerate of this same turn still refuses: generation and regen nonce
        must match while the player is on the turn. A later turn does not.
        """
        if not _identity_allows_extract(live_ctx):
            return False
        row = _turn_log_row()
        # Missing means an older caller. Explicit False means this beat's save
        # failed, so the extract must not become session truth.
        if isinstance(row, dict) and row.get("durable_save") is False:
            return False
        if _row_draft_index(row) != launch_draft_index:
            return False
        try:
            live_turn = int(live_ctx.get("turn_count") or 0)
        except (TypeError, ValueError):
            live_turn = 0
        if live_turn < int(turn_no):
            return False
        if live_turn == int(turn_no):
            if current_analyst_generation() != launch_generation:
                return False
            if str(live_ctx.get("_regen_nonce") or "") != launch_regen_nonce:
                return False
        return True

    def _worker():
        # Lazy: avoid import-time cycle with play_runtime's re-export of this module.
        import api.play_runtime as _play_runtime

        checkpoint_ctx = None
        console_outcome = "started"
        console_diag: Optional[Dict[str, Any]] = None
        console_merged = False
        import time as _time

        worker_started = _time.monotonic()
        requeue_after_lock_timeout = False
        requeue_analyst_out: Optional[Dict[str, Any]] = None
        requeue_scene_tail: Optional[Dict[str, Any]] = None

        def _emit_deferred_console() -> None:
            if console_outcome == "started" and not console_diag:
                return
            try:
                from engine.turn_console import log_deferred_analyst_console

                user_in = ""
                turn_log = GAME_SESSION.get("turn_log") or []
                if turn_log:
                    latest = turn_log[-1]
                    if int(latest.get("turn") or 0) == int(turn_no):
                        user_in = str(latest.get("user_input") or "")
                diag = console_diag
                if not isinstance(diag, dict):
                    if turn_log:
                        latest = turn_log[-1]
                        if int(latest.get("turn") or 0) == int(turn_no):
                            diag = dict(latest.get("diagnostics") or {})
                    else:
                        diag = {}
                log_deferred_analyst_console(
                    turn_no=int(turn_no),
                    user_input=user_in,
                    diagnostics=diag,
                    merged=console_merged,
                    outcome=console_outcome,
                    elapsed_ms=int((_time.monotonic() - worker_started) * 1000),
                )
            except Exception:
                pass

        try:
            from engine.analyst import execute_analyst_pipeline
            from engine.llm_router import make_analyst_ask_fns, make_classifier_ask_fns
            from engine.ese_apply import persist_applied_ese_ops
            from engine.memory.replay import purge_session_memory_after_turn
            from engine.memory_store import (
                ensure_memory_event_id,
            )

            live_at_start = GAME_SESSION.get("context")
            if not _identity_allows_extract(live_at_start):
                console_outcome = "aborted_stale_identity"
                return

            pipeline_scene = str(context_snapshot.get("scene") or "").strip()

            run_sandbox_only = bool(deferred_payload.get("run_sandbox_only"))
            is_character_dm = bool(deferred_payload.get("is_character_dm"))
            # A lock-timeout retry already finished extract and finalize. Run that
            # merge again instead of calling the model a second time.
            if isinstance(prepared_analyst_out, dict):
                analyst_out = dict(prepared_analyst_out)
                scene_tail = dict(prepared_scene_tail) if isinstance(prepared_scene_tail, dict) else {}
            else:
                routing_cfg = deferred_payload.get("routing_config")
                message = str(deferred_payload.get("message") or "").strip()
                analyst_usage: Dict[str, Any] = {}
                _routed_ask_fn = make_analyst_ask_fns(routing_cfg, usage=analyst_usage)
                _classifier_ask_fn = make_classifier_ask_fns(routing_cfg, usage=analyst_usage)

                from engine.local_pace import ANALYST_S, local_model

                _ANALYST_WORKER_TIMEOUT_S = float(
                    os.environ.get("ANALYST_WORKER_TIMEOUT_S")
                    or (ANALYST_S if local_model("analyst", routing_cfg) else 180)
                )

                def _run_extract():
                    # Parse repair reads the beat off the snapshot. The payload
                    # already carries this turn's line and narration.
                    if not str(context_snapshot.get("_turn_user_input") or "").strip():
                        context_snapshot["_turn_user_input"] = str(
                            deferred_payload.get("user_input") or ""
                        )
                    if not str(context_snapshot.get("_turn_narration") or "").strip():
                        context_snapshot["_turn_narration"] = str(
                            deferred_payload.get("narration") or ""
                        )
                    if not str(context_snapshot.get("_ledger_callback") or "").strip():
                        callback = str(deferred_payload.get("ledger_callback") or "").strip()
                        if callback:
                            context_snapshot["_ledger_callback"] = callback
                    return execute_analyst_pipeline(
                        message,
                        context_snapshot,
                        _routed_ask_fn,
                        classifier_ask_fn=_classifier_ask_fn,
                        persist_changes=False,
                        intent_plan=str(deferred_payload.get("intent_plan") or ""),
                    )

                import concurrent.futures

                pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
                try:
                    fut = pool.submit(_run_extract)
                    try:
                        analyst_out = fut.result(timeout=_ANALYST_WORKER_TIMEOUT_S)
                    except concurrent.futures.TimeoutError:
                        analyst_out = {
                            "status": "error",
                            "reason": "worker_timeout",
                            "extractions": [],
                            "ese_ledger": {"applied_ops": []},
                            "vitals_applied": {},
                        }
                finally:
                    pool.shutdown(wait=False, cancel_futures=True)
                analyst_out = dict(analyst_out)
                # Deferred work is off the request path, so its spend is otherwise invisible.
                analyst_out["analyst_tokens"] = analyst_usage

                from engine.analyst.finalize import finalize_analyst_effects
                from engine.location import (
                    extractions_committed_location,
                    scene_committed_this_turn,
                )

                deferred_user = str(deferred_payload.get("user_input") or "")
                deferred_narration = str(deferred_payload.get("narration") or "")
                # Clock sync runs after live merge so chrono lands on the committed context.
                scene_tail = finalize_analyst_effects(
                    context_snapshot,
                    analyst_out,
                    user_input=deferred_user,
                    narration=deferred_narration,
                    is_combat_move=bool(deferred_payload.get("is_combat_move")),
                    diagnostics=analyst_out,
                    sync_clock=False,
                )
                # Roster merge copies snapshot scene onto live. When this draft did not
                # commit location, keep the pipeline seed (pre-turn / regen baseline), not
                # a stale label left on the worker snapshot from another draft's analyst.
                if (
                    not extractions_committed_location(analyst_out.get("extractions"))
                    and not scene_committed_this_turn(context_snapshot)
                    and not analyst_out.get("soft_travel_finalize")
                    and not analyst_out.get("scene_move")
                    and pipeline_scene
                ):
                    context_snapshot["scene"] = pipeline_scene
            deferred_scene_move = scene_tail.get("scene_move") if isinstance(scene_tail, dict) else None
            sandbox_out = None
            persist_ok = False
            latest_diag: Optional[Dict[str, Any]] = None

            # Live GAME_SESSION writes stay off the LLM path and take the mutation
            # guard so a turn that waited for idle cannot interleave the merge.
            try:
                acquire_session_mutation(
                    "deferred analyst",
                    blocking=True,
                    timeout=30.0,
                )
            except SessionBusyError:
                console_outcome = "blocked_session_mutation"
                if int(lock_retries) < _LOCK_TIMEOUT_REQUEUE_LIMIT and isinstance(analyst_out, dict):
                    requeue_after_lock_timeout = True
                    requeue_analyst_out = analyst_out
                    requeue_scene_tail = scene_tail if isinstance(scene_tail, dict) else {}
                return

            try:
                live_ctx = GAME_SESSION.get("context")
                persist_ok = False
                persisted_sid = None
                if _identity_allows_commit(live_ctx):
                    persist_ok = True
                    try:
                        ese_ledger = analyst_out.get("ese_ledger") or {}
                        persisted_sid = ensure_memory_event_id(live_ctx)
                        # Rows already on this turn are the narrator ledger, vitals and
                        # cards the request path just wrote for this same take. A
                        # regenerate purges the old take before it runs, and persisting
                        # an op that is already on file is a no-op, so nothing is
                        # cleared here.
                        persist_applied_ese_ops(
                            ese_ledger,
                            context_snapshot,
                            session_id=persisted_sid,
                            turn_number=int(turn_no),
                            push_character_vitals=True,
                        )
                    except Exception as ex:
                        persist_ok = False
                        _play_runtime.record_persist_failure("deferred_ese_persist", turn_no, ex, live_ctx)
                        if persisted_sid is not None:
                            # The failed write rolled back. Put this turn's vitals on file again.
                            try:
                                persist_applied_ese_ops(
                                    {},
                                    live_ctx,
                                    session_id=persisted_sid,
                                    turn_number=int(turn_no),
                                    push_character_vitals=True,
                                )
                            except Exception as repush_ex:
                                _play_runtime.record_persist_failure("deferred_vitals_repush", turn_no, repush_ex, live_ctx)
                    if persist_ok and not _identity_allows_commit(GAME_SESSION.get("context")):
                        persist_ok = False
                        if persisted_sid is not None:
                            try:
                                purge_session_memory_after_turn(int(persisted_sid), int(turn_no) - 1)
                            except Exception as ex:
                                _play_runtime.record_persist_failure("deferred_identity_purge", turn_no, ex, live_ctx)
                    if persist_ok and _identity_allows_commit(GAME_SESSION.get("context")):
                        live_ctx = GAME_SESSION.get("context")
                        checkpoint_ctx = live_ctx
                        try:
                            live_turn_now = int(live_ctx.get("turn_count") or 0)
                        except (TypeError, ValueError):
                            live_turn_now = 0
                        if live_turn_now > int(turn_no):
                            _apply_committed_ledger_to_live(
                                live_ctx,
                                analyst_out,
                                turn_no=int(turn_no),
                                started_scene=pipeline_scene,
                            )
                            _apply_callback_promises_to_live(live_ctx, analyst_out)
                        else:
                            if isinstance(context_snapshot.get("session_commitments"), list):
                                live_ctx["session_commitments"] = copy.deepcopy(
                                    context_snapshot.get("session_commitments")
                                )
                            _roster_merge.merge_character_roster_from_snapshot(
                                live_ctx,
                                context_snapshot,
                                turn_no=int(turn_no),
                            )
                            if (
                                pipeline_scene
                                and not _draft_committed_player_location(analyst_out, live_ctx)
                                and not (
                                    isinstance(deferred_scene_move, dict)
                                    and deferred_scene_move.get("label")
                                    and not deferred_scene_move.get("skipped")
                                )
                                and not analyst_out.get("scene_move")
                            ):
                                live_ctx["scene"] = pipeline_scene
                                context_snapshot["scene"] = pipeline_scene
                            snap_mutes = context_snapshot.get("nce_muted_entries")
                            if isinstance(snap_mutes, dict) and snap_mutes:
                                from engine.nce.session_overrides import merge_mute_maps

                                live_ctx["nce_muted_entries"] = merge_mute_maps(
                                    live_ctx.get("nce_muted_entries"), snap_mutes
                                )
                            if is_character_dm:
                                try:
                                    from engine.analyst.finalize import apply_dm_sandbox_analyst_tail

                                    sandbox_out = apply_dm_sandbox_analyst_tail(
                                        live_ctx, list(analyst_out.get("extractions") or [])
                                    )
                                except Exception as ex:
                                    sandbox_out = {"error": str(ex)}
                        try:
                            from engine.memory_store import sync_world_clock_from_chrono

                            sync_world_clock_from_chrono(live_ctx)
                        except Exception as ex:
                            analyst_out["world_clock_sync_post_analyst"] = {"error": str(ex)}

                latest_diag = {
                    "analyst_pipeline": analyst_out,
                    "vitals_applied": analyst_out.get("vitals_applied") or {},
                }
                from engine.prompt_prefix_cache import merge_analyst_cache_into_diagnostics

                merge_analyst_cache_into_diagnostics(latest_diag, analyst_out)
                if isinstance(analyst_out.get("scene_move"), dict):
                    latest_diag["scene_move"] = analyst_out["scene_move"]
                    latest_diag["explicit_location_move"] = {
                        "label": analyst_out["scene_move"].get("label"),
                        "previous": analyst_out["scene_move"].get("previous") or "",
                        "source": analyst_out["scene_move"].get("source") or "",
                    }
                elif deferred_scene_move and not deferred_scene_move.get("skipped"):
                    # Compat for older merge readers.
                    latest_diag["scene_move"] = deferred_scene_move
                    latest_diag["explicit_location_move"] = {
                        "label": deferred_scene_move.get("label"),
                        "previous": deferred_scene_move.get("previous") or "",
                        "source": deferred_scene_move.get("source") or "",
                    }
                soft_fin = scene_tail.get("soft_travel_finalize") or analyst_out.get(
                    "soft_travel_finalize"
                )
                if isinstance(soft_fin, dict) and soft_fin.get("label"):
                    latest_diag["soft_travel_finalize"] = soft_fin
                if sandbox_out is not None:
                    latest_diag["sandbox_lore"] = sandbox_out
                if persist_ok:
                    latest_diag["deferred_state_merged"] = True
                    ap = dict(latest_diag.get("analyst_pipeline") or {})
                    ap["deferred_state_merged"] = True
                    latest_diag["analyst_pipeline"] = ap
                    analyst_identity = "sandbox" if run_sandbox_only else "world"
                    from engine.pipeline import patch_turn_rail_analyst

                    patch_turn_rail_analyst(latest_diag, analyst_identity)

                console_diag = latest_diag
                console_merged = bool(persist_ok)
                from engine.analyst.pipeline import analyst_commit_failed

                console_outcome = "failed" if analyst_commit_failed(analyst_out) else "complete"

                if _identity_allows_slot_write(GAME_SESSION.get("context")):
                    live_now = GAME_SESSION.get("context")
                    slot_ctx = live_now if persist_ok and isinstance(live_now, dict) else context_snapshot
                    _store_post_analyst_draft_context(
                        turn_no=int(turn_no),
                        draft_index=launch_draft_index,
                        live_ctx=slot_ctx if isinstance(slot_ctx, dict) else context_snapshot,
                        latest_diag=latest_diag,
                    )
                    if persist_ok:
                        turn_log = GAME_SESSION.get("turn_log") or []
                        if turn_log:
                            latest = turn_log[-1]
                            if int(latest.get("turn") or 0) == int(turn_no):
                                # Overlay only. Replacing the whole dict drops
                                # turn-time keys (memory_retrieval, nce, …).
                                prior = (
                                    latest.get("diagnostics")
                                    if isinstance(latest.get("diagnostics"), dict)
                                    else {}
                                )
                                merged = dict(prior)
                                merged.update(latest_diag)
                                latest["diagnostics"] = merged
                                # Keep console / slot readers on the same merged view.
                                console_diag = merged
                                latest_diag = merged
            finally:
                release_session_mutation()

        except Exception as ex:
            _play_runtime.record_persist_failure("deferred_analyst", turn_no, ex, context_snapshot)
            console_outcome = "error"
        finally:
            try:
                if checkpoint_ctx is not None and _identity_allows_commit(checkpoint_ctx):
                    _play_runtime.write_turn_checkpoint(checkpoint_ctx)
            finally:
                if requeue_after_lock_timeout and isinstance(requeue_analyst_out, dict):
                    set_coalesced_analyst(
                        deferred_payload,
                        context_snapshot,
                        int(turn_no),
                        prepared_analyst_out=requeue_analyst_out,
                        prepared_scene_tail=requeue_scene_tail if isinstance(requeue_scene_tail, dict) else None,
                        lock_retries=int(lock_retries) + 1,
                        generation=launch_generation,
                        session_id=launch_session_id,
                    )
                _emit_deferred_console()
                # Hand a queued beat over while the gate is still closed. Opening it
                # first lets the next turn start on a story missing that beat's facts.
                pending = _next_queued()
                if pending is None:
                    mark_analyst_idle(job_id)
                    refresh_pins_frozen_on_context(GAME_SESSION.get("context"))
                    pending = _next_queued()  # queued between the two lines above
                if pending is None:
                    try:
                        from engine.memory.turn_notes import schedule_turn_notes

                        schedule_turn_notes(GAME_SESSION.get("context"))
                    except Exception:
                        pass
                try:
                    live_steer = GAME_SESSION.get("context")
                    if isinstance(live_steer, dict) and live_steer.get("style_steering_refresh_queued"):
                        from engine.style_steering import schedule_style_steering_refresh

                        schedule_style_steering_refresh(live_steer)
                except Exception:
                    pass
                if pending is not None:
                    prepared = pending.get("prepared_analyst_out")
                    tail = pending.get("prepared_scene_tail")
                    launch_deferred_analyst(
                        pending["deferred_payload"],
                        pending["context_snapshot"],
                        int(pending["turn_no"]),
                        prepared_analyst_out=prepared if isinstance(prepared, dict) else None,
                        prepared_scene_tail=tail if isinstance(tail, dict) else None,
                        lock_retries=int(pending.get("lock_retries") or 0),
                        queued_generation=pending.get("generation"),
                        holding_job=job_id,
                    )

    try:
        threading.Thread(target=_worker, daemon=True).start()
    except Exception:
        mark_analyst_idle(job_id)
        raise


def resume_pending_extract() -> bool:
    """Read the latest turn again when the story was left before the analyst finished.

    Its facts were never written: the player went Home, opened another story, or
    lost power in the seconds after the reply.
    """
    from api.play_runtime import analyst_result_pending
    from api.routers.health import require_inference_backend
    from api.state import deepcopy_context
    from engine.dm_sandbox import is_character_dm_session
    from engine.memory_store import resolve_memory_event_id
    from engine.context.roster_labels import user_character_label_for_prompt
    from engine.message_format import format_analyst_turn_message
    from engine.model_config import get_routing_config
    from engine.play_profile import defer_analyst_for_systems

    ctx = GAME_SESSION.get("context")
    turn_log = GAME_SESSION.get("turn_log") or []
    entry = turn_log[-1] if turn_log and isinstance(turn_log[-1], dict) else {}
    drafts = entry.get("drafts") if isinstance(entry.get("drafts"), list) else []
    index = int(entry.get("active_draft_index") or 0)
    draft = drafts[index] if 0 <= index < len(drafts) and isinstance(drafts[index], dict) else {}
    if not isinstance(ctx, dict) or not analyst_result_pending(draft.get("diagnostics")):
        return False
    systems = ctx.get("systems") if isinstance(ctx.get("systems"), dict) else {}
    if systems.get("memory") is False or not defer_analyst_for_systems(systems):
        return False
    pending = ctx.get("_pending_turn") if isinstance(ctx.get("_pending_turn"), dict) else {}
    user_input = str(pending.get("user_input") or entry.get("user_input") or "")
    narration = str(pending.get("narration") or entry.get("narration_text") or "").strip()
    if not narration:
        return False
    try:
        require_inference_backend()
        isolated_dm = bool(ctx.get("memory_isolated")) and is_character_dm_session(ctx)
        diagnostics = dict(draft.get("diagnostics") or {})
        payload = {
            "memory_session_id": resolve_memory_event_id(ctx),
            "run_sandbox_only": isolated_dm,
            "is_character_dm": is_character_dm_session(ctx),
            "routing_config": get_routing_config(),
            "turn": int(entry.get("turn") or 0),
            "message": format_analyst_turn_message(
                user_character_label_for_prompt(ctx),
                user_input,
                narration,
                context=ctx,
                diagnostics=diagnostics,
            ),
            "intent_plan": "",
            "user_input": user_input,
            "narration": narration,
            "active_draft_index": index,
        }
        launch_deferred_analyst(payload, deepcopy_context(ctx), int(entry.get("turn") or 0))
    except Exception as ex:
        print(f"[analyst] unfinished turn not resumed: {ex}")
        return False
    return True


_launch_deferred_analyst = launch_deferred_analyst