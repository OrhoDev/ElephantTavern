from __future__ import annotations

import asyncio
import copy
import json
import random
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from api.init_runtime import _play_world_id, sanitize_characters_for_client
from api.play_runtime import (
    _assistant_plain_from_panels,
    _autosave_game_session_turn_log,
    _clone_runtime_dict,
    _coerce_latest_runtime,
    _context_for_runtime_snapshot,
    _enrich_turn_payload,
    _persist_turn_from_data,
    _public_turn_payload,
    _sanitize_turn_log_for_persistence,
    attach_persist_failures,
    launch_deferred_analyst,
    record_persist_failure,
    abandon_pending_extract,
    analyst_result_pending,
    replace_turn_analyst_ledger,
    take_ledger,
    store_live_on_active_draft,
    store_live_on_draft_slot,
    write_mechanical_command_checkpoint,
    write_turn_checkpoint,
)
from engine.turn_drafts import (
    _active_draft_from_entry,
    _draft_payload_from_turn_data,
    _ensure_turn_entry_drafts,
    _sync_turn_entry_active_fields,
)
from api.state import (
    GAME_SESSION,
    SessionBusyError,
    acquire_session_mutation,
    analyst_pending_for_live,
    analyst_worker_busy,
    await_idle_analyst,
    bump_analyst_generation,
    copy_turn_runtime,
    current_analyst_generation,
    deepcopy_context,
    recall_completed_request,
    refresh_pins_frozen_on_context,
    release_session_mutation,
    remember_completed_request,
    set_game_session_context,
    sync_ui_prefs_into_context,
    wait_analyst_idle,
)
from engine.context import save_session
from engine.context.runtime import get_active_character
from engine.memory.session_copy import carry_session_identity
from engine.narration_panels import validate_patched_panels
from engine.pins import carry_pins
from engine.play_profile import defer_analyst_for_systems, enable_strict_analyst_runtime
from engine.session_store import replace_session_turn_index
from engine.turn_numbering import sync_turn_count_from_turn_log
from api.routers.health import require_inference_backend

router = APIRouter(tags=["play"])


def _play_defer_analyst(ctx: dict) -> bool:
    enable_strict_analyst_runtime(ctx)
    return defer_analyst_for_systems(ctx.get("systems") if isinstance(ctx, dict) else None)


def _drop_stale_place_receipt(diagnostics: Any, scene: str) -> None:
    """Drop ``scene_move`` when it no longer matches the draft's live scene."""
    if not isinstance(diagnostics, dict):
        return
    scene_key = str(scene or "").strip().lower()
    if not scene_key:
        return
    for key in ("scene_move", "explicit_location_move"):
        move = diagnostics.get(key)
        if not isinstance(move, dict):
            continue
        label = str(move.get("label") or "").strip().lower()
        if label and label != scene_key:
            diagnostics.pop(key, None)


_ANALYST_WAIT_TIMEOUT_DETAIL = (
    "Deferred analyst is still running; retry after it finishes."
)

_LOCAL_ANALYST_WAIT_DETAIL = (
    "The model on this computer is still noting what happened in the last reply. Send your line again in a minute."
)

REGEN_MUTATION_WAIT_S = 30.0
_REGEN_LOCK_TIMEOUT_DETAIL = (
    "World state is still saving for the previous draft. Try regenerate again in a moment."
)


async def _cancel_pipeline_producer(producer: asyncio.Task) -> None:
    """Client disconnect must cancel the pipeline or the session lock stays held."""
    if producer.done():
        return
    producer.cancel()
    try:
        await producer
    except asyncio.CancelledError:
        pass


async def _client_left(http: Request) -> None:
    """Returns once the browser is gone."""
    # Request.is_disconnected() never sees it behind the app's HTTP middleware.
    while (await http.receive()).get("type") != "http.disconnect":
        pass


async def _run_while_connected(pipeline: Any, http: Optional[Request]) -> Dict[str, Any]:
    """Plain JSON turn: Stop or a closed tab ends the run, as it already does for a stream."""
    if http is None:
        return await pipeline.run()

    task = asyncio.create_task(pipeline.run())
    left = asyncio.create_task(_client_left(http))
    try:
        await asyncio.wait({task, left}, return_when=asyncio.FIRST_COMPLETED)
        if left.done() and left.exception() is None:
            raise HTTPException(status_code=499, detail="The request was cancelled")
        return await task
    finally:
        left.cancel()
        await _cancel_pipeline_producer(task)


def _purge_turn_rows(ctx: Any, turn_no: int, stage: str) -> None:
    """Drop SQLite rows already written for ``turn_no`` (post-sync vitals, strict inline ESE)."""
    if not isinstance(ctx, dict) or not str(ctx.get("memory_session_id") or "").strip():
        return
    try:
        from engine.memory.replay import purge_session_memory_at_turn
        from engine.memory_store import ensure_memory_event_id

        purge_session_memory_at_turn(int(ensure_memory_event_id(ctx)), int(turn_no))
    except Exception as ex:
        record_persist_failure(stage, turn_no, ex, ctx)


def _rollback_uncommitted_turn(committed: bool, rollback_ctx: Optional[Dict[str, Any]]) -> None:
    if committed or rollback_ctx is None:
        return
    failed_ctx = GAME_SESSION.get("context")
    try:
        failed_turn = int((failed_ctx or {}).get("turn_count") or 0)
        prior_turn = int(rollback_ctx.get("turn_count") or 0)
    except (AttributeError, TypeError, ValueError):
        failed_turn = prior_turn = 0
    # Durable writes start after narration advances turn_count; ``prior_turn`` is committed.
    if failed_turn > prior_turn:
        _purge_turn_rows(rollback_ctx, failed_turn, "uncommitted_turn_purge")
    set_game_session_context(rollback_ctx)


def _draft_slots(holder: Any) -> list:
    slots = holder.get("draft_contexts") if isinstance(holder, dict) else None
    return slots if isinstance(slots, list) else []


def _keep_storylines(latest_entry: Dict[str, Any], *runtimes: Any) -> Dict[str, Any]:
    """This turn's storyline rows go with the draft that is about to be left."""
    from engine.storylines.record import keep_take, session_of

    turn_no = int(latest_entry.get("turn") or 0)
    idx = int(latest_entry.get("active_draft_index") or 0)
    kept: Dict[str, Any] = {}
    keep_take(kept, session_of(GAME_SESSION.get("context")), turn_no)
    # The same drafts are held in more than one place, and any of them may be read next.
    for holder in (*runtimes, latest_entry.get("_runtime"), GAME_SESSION.get("latest_turn_runtime")):
        slots = _draft_slots(holder)
        if 0 <= idx < len(slots) and isinstance(slots[idx], dict):
            slots[idx].update(copy.deepcopy(kept))
    return kept


def _return_storylines(live: Any, kept: Any, turn_no: int) -> None:
    """After the ledger of the draft that is showing was written back."""
    from engine.storylines.record import KEEP_KEY, return_take

    if not isinstance(live, dict):
        return
    live.pop(KEEP_KEY, None)
    try:
        return_take(live, (kept or {}).get(KEEP_KEY) if isinstance(kept, dict) else None, turn_no)
    except Exception as ex:
        record_persist_failure("storylines_restore", turn_no, ex, live)


def _restore_active_draft_rows(latest_entry: Dict[str, Any]) -> None:
    """Failed regenerate: rewrite the still-active draft's rows purged before the run."""
    live = GAME_SESSION.get("context")
    if not isinstance(live, dict) or not str(live.get("memory_session_id") or "").strip():
        return
    active, _ = _active_draft_from_entry(latest_entry)
    replace_turn_analyst_ledger(
        live_ctx=live,
        ese_ledger=take_ledger((active or {}).get("diagnostics")) or {},
        turn_no=int(latest_entry.get("turn") or 0),
    )
    slots, idx = _draft_slots(latest_entry.get("_runtime")), int(latest_entry.get("active_draft_index") or 0)
    _return_storylines(live, slots[idx] if 0 <= idx < len(slots) else None, int(latest_entry.get("turn") or 0))
    from engine.context.session_lifecycle import commit_episodic_for_pending_turn

    commit_episodic_for_pending_turn(live)
    _restore_take_lore(live, (active or {}).get("diagnostics"), int(latest_entry.get("turn") or 0))
    write_turn_checkpoint(live)


def _restore_take_lore(live: Dict[str, Any], diagnostics: Any, turn_no: int) -> None:
    """Character DM: the private world keeps the lore of the take that is showing."""
    from engine.dm_sandbox import drop_sandbox_lore, maybe_promote_sandbox_lore

    drop_sandbox_lore(live, from_turn=turn_no)
    pipeline = diagnostics.get("analyst_pipeline") if isinstance(diagnostics, dict) else None
    rows = pipeline.get("extractions") if isinstance(pipeline, dict) else None
    if isinstance(rows, list):
        maybe_promote_sandbox_lore(live, rows)


async def _invalidate_stale_analyst_before_turn() -> None:
    """Invalidate an in-flight deferred worker without blocking the next turn."""
    if analyst_worker_busy():
        bump_analyst_generation()


async def _acquire_session_mutation_for_regenerate() -> None:
    """Bump stale deferred work, then wait briefly for the session mutation lock."""
    await _invalidate_stale_analyst_before_turn()
    try:
        await asyncio.to_thread(
            acquire_session_mutation,
            "a regenerate",
            blocking=True,
            timeout=REGEN_MUTATION_WAIT_S,
        )
    except SessionBusyError:
        raise HTTPException(status_code=409, detail=_REGEN_LOCK_TIMEOUT_DETAIL) from None


async def _await_prior_analyst(http: Optional[Request] = None) -> None:
    """Wait for the deferred worker before taking the mutation lock.

    Waiting under the lock deadlocks the worker's short publish acquire. A timeout
    invalidates the in-flight job so it cannot merge into a turn that already
    proceeded. A model on this machine is slow, not stuck: its work is kept, and the
    player sends the line again.
    """
    from engine.local_pace import ANALYST_WAIT_S, local_model

    if not local_model("analyst"):
        if not await await_idle_analyst():
            bump_analyst_generation()
            raise HTTPException(status_code=409, detail=_ANALYST_WAIT_TIMEOUT_DETAIL)
        return
    left = asyncio.create_task(_client_left(http)) if http is not None else None
    try:
        for _second in range(int(ANALYST_WAIT_S)):
            if await await_idle_analyst(1.0):
                return
            if left is not None and left.done():
                raise HTTPException(status_code=499, detail="The request was cancelled")
    finally:
        if left is not None:
            left.cancel()
    raise HTTPException(status_code=409, detail=_LOCAL_ANALYST_WAIT_DETAIL)


def _wait_prior_analyst_sync() -> None:
    if not wait_analyst_idle():
        bump_analyst_generation()
        raise HTTPException(status_code=409, detail=_ANALYST_WAIT_TIMEOUT_DETAIL)


class TurnRequest(BaseModel):
    user_input: str = ""
    stream: bool = False
    continuation: bool = False
    request_id: str = ""


class SuggestReplyRequest(BaseModel):
    draft: str = ""
    avoid: List[str] = []

    @field_validator("avoid", mode="before")
    @classmethod
    def _coerce_avoid(cls, value):
        if value is None or value == "":
            return []
        if isinstance(value, str):
            return [value] if value.strip() else []
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        return []


class TurnRegenerateRequest(BaseModel):
    turn: Optional[int] = None
    user_input: Optional[str] = None
    # What the player wants different in the new take. Used once, never stored.
    note: Optional[str] = Field(default=None, max_length=600)
    stream: bool = False


class TurnPatchLatestRequest(BaseModel):
    user_input: Optional[str] = None
    panels: Optional[List[Dict[str, Any]]] = None
    narration_text: Optional[str] = None
    turn: Optional[int] = None


class TurnDraftSelectRequest(BaseModel):
    draft_index: int
    turn: Optional[int] = None


class CharacterPatchBody(BaseModel):
    name: str
    hp: Optional[int] = None
    max_hp: Optional[int] = None
    energy: Optional[int] = None
    max_energy: Optional[int] = None
    present: Optional[bool] = None
    stats_patch: Optional[Dict[str, int]] = None


def _snapshot_patch_character_live(ctx: dict) -> dict:
    """Copy the live character writes this handler is about to replace.

    ``save_session`` is the durable session document. The handler mutates the
    roster, the carried sheet, and the active draft in RAM before that write.
    A failed save has to put those back or the next autosave persists an edit
    the client was told did not stick.
    """
    from engine.presence.carried import CARRIED_SHEETS_KEY

    turn_log = GAME_SESSION.get("turn_log")
    latest = turn_log[-1] if isinstance(turn_log, list) and turn_log else None
    had_runtime = "latest_turn_runtime" in GAME_SESSION
    return {
        "characters": copy.deepcopy(ctx.get("characters")),
        "had_characters": "characters" in ctx,
        "carried": copy.deepcopy(ctx.get(CARRIED_SHEETS_KEY)) if CARRIED_SHEETS_KEY in ctx else None,
        "had_carried": CARRIED_SHEETS_KEY in ctx,
        "latest": copy.deepcopy(latest) if isinstance(latest, dict) else None,
        "had_runtime": had_runtime,
        "runtime": copy_turn_runtime(GAME_SESSION.get("latest_turn_runtime")) if had_runtime else None,
    }


def _restore_patch_character_live(ctx: dict, snap: dict) -> None:
    """Roll live character RAM back to the snapshot taken before this patch."""
    from engine.presence.carried import CARRIED_SHEETS_KEY

    if snap.get("had_characters"):
        ctx["characters"] = snap.get("characters")
    else:
        ctx.pop("characters", None)
    if snap.get("had_carried"):
        ctx[CARRIED_SHEETS_KEY] = snap.get("carried")
    else:
        ctx.pop(CARRIED_SHEETS_KEY, None)
    turn_log = GAME_SESSION.get("turn_log")
    latest = snap.get("latest")
    if isinstance(latest, dict) and isinstance(turn_log, list) and turn_log:
        turn_log[-1] = latest
    if snap.get("had_runtime"):
        GAME_SESSION["latest_turn_runtime"] = snap.get("runtime")
    else:
        GAME_SESSION.pop("latest_turn_runtime", None)


@router.post("/context/patch_character")
def patch_character_state(body: CharacterPatchBody):
    """
    God-mode: mutate authoritative character stats or scene roster.
    Single-player session only (GAME_SESSION). Does not wait on the deferred analyst.
    """
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")

    try:
        acquire_session_mutation("character patch")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex))
    try:
        ctx = GAME_SESSION["context"]
        sm = ctx.get("state_manager")
        if sm is None:
            raise HTTPException(status_code=400, detail="Invalid session context")

        key = (body.name or "").strip()
        if not key:
            raise HTTPException(status_code=400, detail="Character name required")

        live_before = _snapshot_patch_character_live(ctx)
        # Present-sheet vitals are mirrored into attribute rows. Hold that
        # write until the session document commits so a failed save cannot
        # leave SQLite ahead of the sheet the client was told did not change.
        vitals_target = None

        if body.present is False:
            from engine.presence import remove_entity_from_active_scene

            remove_entity_from_active_scene(key, ctx)
        elif body.present is True:
            if not any(c.get("name", "").lower() == key.lower() for c in ctx["characters"]):
                from engine.presence import add_entity_to_active_scene

                add_entity_to_active_scene(key, ctx, raise_dead=True)
        else:
            target = get_active_character(ctx, key)
            updates = {}
            if body.hp is not None:
                updates["hp"] = int(body.hp)
            if body.max_hp is not None:
                updates["max_hp"] = int(body.max_hp)
            if body.energy is not None:
                updates["energy"] = int(body.energy)
            if body.max_energy is not None:
                updates["max_energy"] = int(body.max_energy)
            if body.stats_patch:
                for raw_k, raw_v in body.stats_patch.items():
                    stat_key = str(raw_k).strip()
                    if not stat_key:
                        continue
                    try:
                        updates[stat_key] = int(raw_v)
                    except (TypeError, ValueError):
                        continue
            if not target:
                from engine.presence.carried import overwrite_absent_stats

                if not overwrite_absent_stats(ctx, key, updates):
                    raise HTTPException(status_code=404, detail=f"Character not in scene: {key}")
            else:
                st = target.setdefault("state", {})
                stats = st.setdefault("stats", {})
                stats.update(updates)
                from engine.combat_state import sync_incapacitation_from_hp
                from engine.presence.carried import note_present_sheet
                from engine.resource_bars import bars_from_context, refresh_resource_captions

                sync_incapacitation_from_hp(target)
                refresh_resource_captions(target, bars_from_context(ctx))
                note_present_sheet(ctx, target)
                vitals_target = target

        try:
            store_live_on_active_draft(ctx, autosave=False)
        except Exception as ex:
            print(f"[API] patch_character draft write-back warning: {ex}")

        try:
            sid = save_session(
                ctx,
                session_id=GAME_SESSION.get("session_id"),
                label=GAME_SESSION.get("session_label"),
                turn_log=_sanitize_turn_log_for_persistence(GAME_SESSION.get("turn_log", [])),
            )
            if not GAME_SESSION.get("session_id"):
                GAME_SESSION["session_id"] = sid
        except Exception as ex:
            print(f"[API] patch_character save failed: {ex}")
            try:
                _restore_patch_character_live(ctx, live_before)
            except Exception as restore_ex:
                print(f"[API] patch_character rollback failed: {restore_ex}")
            raise HTTPException(
                status_code=500,
                detail=f"Could not save character changes: {ex}",
            ) from ex

        if vitals_target is not None:
            try:
                from engine.memory_store import push_state_to_db, world_id_from_context

                push_state_to_db(
                    vitals_target,
                    session_id=ctx.get("memory_session_id"),
                    turn_number=ctx.get("turn_count"),
                    world_id=world_id_from_context(ctx),
                )
            except Exception as ex:
                print(f"[API] patch_character push_state_to_db: {ex}")
                try:
                    _restore_patch_character_live(ctx, live_before)
                    save_session(
                        ctx,
                        session_id=GAME_SESSION.get("session_id"),
                        label=GAME_SESSION.get("session_label"),
                        turn_log=_sanitize_turn_log_for_persistence(
                            GAME_SESSION.get("turn_log", [])
                        ),
                    )
                except Exception as restore_ex:
                    print(f"[API] patch_character vitals rollback failed: {restore_ex}")
                raise HTTPException(
                    status_code=500,
                    detail=f"Could not save character changes: {ex}",
                ) from ex

        write_mechanical_command_checkpoint(ctx)
        bump_analyst_generation()
        abandon_pending_extract()

        return {
            "status": "patched",
            "characters": sanitize_characters_for_client(
                ctx.get("characters") or [],
                _play_world_id(ctx),
                user_character=str(ctx.get("user_character") or ""),
                persona_id=str(ctx.get("persona_id") or ""),
                memory_isolated=bool(ctx.get("memory_isolated")),
                play_context=ctx,
            ),
            "world_state": ctx.get("world_state") or "",
        }
    finally:
        release_session_mutation()


class AskNarratorRequest(BaseModel):
    question: str = Field(min_length=1, max_length=600)
    earlier: List[Dict[str, str]] = Field(default_factory=list, max_length=6)


@router.post("/turn/ask")
def ask_the_narrator(req: AskNarratorRequest):
    """A question about the story, outside the story. Writes nothing and passes no turn."""
    from api.routers.catalog import get_world_lore
    from engine.ask_narrator import AskError, ask_narrator, build_prompt

    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Ask something first.")
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    try:
        acquire_session_mutation("a question to the narrator")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex))
    try:
        ctx = GAME_SESSION.get("context") or {}
        world = str(ctx.get("world_name") or "").strip()
        pages = get_world_lore(world).get("entries") or [] if world else []
        prompt = build_prompt(ctx, question, pages=pages, earlier=req.earlier)
    finally:
        release_session_mutation()
    try:
        return {"answer": ask_narrator(prompt)}
    except AskError as ex:
        raise HTTPException(status_code=502, detail=str(ex))


@router.post("/turn/suggest")
async def suggest_player_reply(req: SuggestReplyRequest):
    """Fill the composer with a proposed player line. Does not apply a turn."""
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")

    from engine.player_suggest import (
        SuggestReplyError,
        generate_suggested_reply,
        opening_from_turn_log,
        snapshot_suggest_context,
    )

    try:
        acquire_session_mutation("a reply suggestion")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex))
    try:
        snapshot = snapshot_suggest_context(GAME_SESSION.get("context") or {})
        snapshot["opening"] = opening_from_turn_log(GAME_SESSION.get("turn_log"))
    finally:
        release_session_mutation()

    try:
        suggestion = await generate_suggested_reply(snapshot, req.draft, avoid=req.avoid)
    except SuggestReplyError as ex:
        raise HTTPException(status_code=ex.status_code, detail=str(ex))
    return {"status": "ok", "suggestion": suggestion}


class StoryChoicesRequest(BaseModel):
    reroll: bool = False


def _story_choices_enabled(ctx: Any) -> bool:
    systems = ctx.get("systems") if isinstance(ctx, dict) else None
    return bool(isinstance(systems, dict) and systems.get("story_choices"))


@router.post("/turn/choices")
async def story_choices(req: StoryChoicesRequest):
    """Propose player lines after a narration. Does not run a turn or write the ledger."""
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")

    from engine.player_suggest import (
        SuggestReplyError,
        generate_story_choices,
        opening_from_turn_log,
        snapshot_suggest_context,
    )

    try:
        acquire_session_mutation("story choices")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex))
    try:
        ctx = GAME_SESSION.get("context") or {}
        if not _story_choices_enabled(ctx):
            return {"status": "ok", "choices": []}
        turn_log = GAME_SESSION.get("turn_log") or []
        if not turn_log or not isinstance(turn_log[-1], dict):
            return {"status": "ok", "choices": []}
        latest = turn_log[-1]
        diagnostics = latest.get("diagnostics") if isinstance(latest.get("diagnostics"), dict) else {}
        if diagnostics.get("command_mode"):
            return {"status": "ok", "choices": []}
        avoid = list(latest.get("story_choices") or []) if req.reroll else []
        snapshot = snapshot_suggest_context(ctx)
        snapshot["opening"] = opening_from_turn_log(turn_log)
        turn_no = latest.get("turn")
    finally:
        release_session_mutation()

    try:
        choices = await generate_story_choices(snapshot, avoid=avoid)
    except SuggestReplyError as ex:
        raise HTTPException(status_code=ex.status_code, detail=str(ex))

    try:
        acquire_session_mutation("story choices")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex))
    try:
        turn_log = GAME_SESSION.get("turn_log") or []
        if not turn_log or not isinstance(turn_log[-1], dict):
            return {"status": "ok", "choices": []}
        latest = turn_log[-1]
        if latest.get("turn") != turn_no:
            return {"status": "ok", "choices": []}
        previous_choices = latest.get("story_choices")
        had_choices = "story_choices" in latest
        latest["story_choices"] = choices
        sid = _autosave_game_session_turn_log()
        if not sid:
            if had_choices:
                latest["story_choices"] = previous_choices
            else:
                latest.pop("story_choices", None)
            raise HTTPException(status_code=500, detail="Could not save suggested lines")
        return {
            "status": "ok",
            "choices": choices,
            "turn": latest.get("turn"),
            "session_id": sid,
        }
    finally:
        release_session_mutation()


@router.post("/turn")
async def play_turn(req: TurnRequest, http: Request = None):
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    ui = str(req.user_input or "").strip()
    if req.continuation or not ui.startswith("/"):
        require_inference_backend()

    cached = recall_completed_request(req.request_id)
    if cached is not None:
        if req.stream:
            return StreamingResponse(
                _replay_completed_turn(cached), media_type="application/x-ndjson"
            )
        return cached

    # The kept reply's extract must commit or be discarded before this line writes.
    # Streaming of the new reply still starts only after that, inside the pipeline.
    await _await_prior_analyst(http)

    try:
        acquire_session_mutation("a turn")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex))
    release_here = True
    try:
        response = await _play_turn_locked(req, http)
        if req.stream:
            # The response generator has not run yet; it owns the guard from here and
            # releases it once the turn is persisted.
            release_here = False
        return response
    finally:
        if release_here:
            release_session_mutation()


async def _replay_completed_turn(payload: Dict[str, Any]):
    yield json.dumps({"type": "sync_complete", **payload}, ensure_ascii=False) + "\n"


async def _play_turn_locked(req: TurnRequest, http: Optional[Request] = None):
    if GAME_SESSION.get("studio_dirty"):
        try:
            from engine.studio.world_authoring import reload_game_session_state_from_disk

            reload_game_session_state_from_disk(GAME_SESSION)
        except Exception as ex:
            print(f"[studio] reload after disk edit failed: {ex}")

    sync_ui_prefs_into_context()
    from engine.context.runtime import commit_pending_turn_to_history
    from engine.continuation import (
        begin_continuation_turn,
        capture_pending_narration,
    )

    ctx = GAME_SESSION["context"]
    refresh_pins_frozen_on_context(ctx)
    continuation = bool(req.continuation)
    anchor_narration = capture_pending_narration(ctx) if continuation else ""
    if continuation and not anchor_narration:
        raise HTTPException(status_code=400, detail="No narration to continue from")

    commit_pending_turn_to_history(ctx)
    pre_turn_context = _context_for_runtime_snapshot(ctx)
    rollback_ctx = deepcopy_context(ctx)

    if continuation:
        user_input = begin_continuation_turn(ctx, anchor_narration)
    else:
        user_input = str(req.user_input or "").strip()
        if not user_input:
            raise HTTPException(status_code=400, detail="user_input required")

    from engine.pipeline import TurnPipeline

    if not req.stream:
        pipeline = TurnPipeline(user_input, ctx, defer_analyst=_play_defer_analyst(ctx))
        try:
            turn_data = await _run_while_connected(pipeline, http)
        except (asyncio.CancelledError, HTTPException):
            _rollback_uncommitted_turn(False, rollback_ctx)
            raise
        payload = _persist_turn_from_data(
            user_input,
            turn_data,
            pre_turn_context,
            continuation=continuation,
            continuation_anchor=anchor_narration if continuation else "",
        )
        if "error" in payload:
            _rollback_uncommitted_turn(False, rollback_ctx)
        else:
            remember_completed_request(req.request_id, payload)
        return payload

    queue: asyncio.Queue = asyncio.Queue()
    pipeline = TurnPipeline(
        user_input,
        ctx,
        stream_events=queue,
        defer_analyst=_play_defer_analyst(ctx),
    )

    async def _run_pipeline():
        try:
            result = await pipeline.run()
        except asyncio.CancelledError:
            raise
        except Exception as ex:
            result = {
                "error": f"Pipeline error: {type(ex).__name__}",
                "diagnostics": {"error_type": type(ex).__name__},
            }
        await queue.put({"type": "_pipeline_done", "result": result})

    producer = asyncio.create_task(_run_pipeline())

    async def _event_stream():
        committed = False
        try:
            while True:
                item = await queue.get()
                if item.get("type") == "_pipeline_done":
                    payload = _persist_turn_from_data(
                        user_input,
                        item.get("result") or {},
                        pre_turn_context,
                        continuation=continuation,
                        continuation_anchor=anchor_narration if continuation else "",
                    )
                    if "error" in payload:
                        yield json.dumps({"type": "error", **payload}, ensure_ascii=False) + "\n"
                    else:
                        committed = True
                        remember_completed_request(req.request_id, payload)
                        yield json.dumps({"type": "sync_complete", **payload}, ensure_ascii=False) + "\n"
                    break
                yield json.dumps(item, ensure_ascii=False) + "\n"
        finally:
            await _cancel_pipeline_producer(producer)
            _rollback_uncommitted_turn(committed, rollback_ctx)
            release_session_mutation()

    return StreamingResponse(_event_stream(), media_type="application/x-ndjson")


@router.post("/turn/regenerate")
async def regenerate_turn(req: TurnRegenerateRequest, http: Request = None):
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    require_inference_backend()
    await _acquire_session_mutation_for_regenerate()
    release_here = True
    try:
        response = await _regenerate_turn_locked(req, http)
        if req.stream:
            # Stream generator owns the guard until the draft is persisted.
            release_here = False
        return response
    finally:
        if release_here:
            release_session_mutation()


def _prepare_regenerate(req: TurnRegenerateRequest):
    """Validate + seed a regenerate run. Returns (user_input, base_ctx, sampling, runtime, latest_entry, regen_attempt)."""
    turn_log = GAME_SESSION.get("turn_log") or []
    if not turn_log:
        raise HTTPException(status_code=400, detail="No turn to regenerate")
    latest_entry = turn_log[-1]
    runtime = _coerce_latest_runtime(latest_entry)
    latest_turn_no = int(latest_entry.get("turn") or 0)
    if req.turn is not None and int(req.turn) != latest_turn_no:
        raise HTTPException(status_code=400, detail="Only the latest turn can be regenerated")
    if not isinstance(latest_entry.get("drafts"), list):
        raise HTTPException(status_code=400, detail="Latest turn is not regeneratable")
    if not isinstance(runtime, dict) or int(runtime.get("turn") or -1) != latest_turn_no:
        raise HTTPException(status_code=400, detail="Draft runtime context unavailable; send a new turn first")
    seed_context = runtime.get("pre_context")
    if not isinstance(seed_context, dict):
        raise HTTPException(status_code=400, detail="Seed context unavailable for regeneration")

    sync_ui_prefs_into_context()
    base_ctx = deepcopy_context(seed_context)
    # Customization is session-scoped: do not resurrect stale Look prefs from pre_context.
    from api.routers.session_prefs import overlay_session_scoped_prefs

    live_for_prefs = GAME_SESSION.get("context")
    if isinstance(live_for_prefs, dict):
        overlay_session_scoped_prefs(live_for_prefs, base_ctx)
        carry_pins(live_for_prefs, base_ctx, last_turn=latest_turn_no, other_take=True)
        carry_session_identity(live_for_prefs, base_ctx)
    ui_inference = GAME_SESSION.get("inference")
    if isinstance(ui_inference, dict):
        merged_inf = dict(base_ctx.get("inference") or {})
        merged_inf.update(ui_inference)
        base_ctx["inference"] = merged_inf
    if "groq_api_key_override" in GAME_SESSION:
        base_ctx["groq_api_key_override"] = GAME_SESSION.get("groq_api_key_override")

    is_continuation = bool(latest_entry.get("continuation"))
    if req.user_input is not None:
        if is_continuation:
            raise HTTPException(
                status_code=400,
                detail="Continuation turns cannot be edited; regenerate to retry the scene advance",
            )
        user_input = str(req.user_input).strip()
        if not user_input:
            raise HTTPException(status_code=400, detail="Edited user message cannot be empty")
        # Stored by _finalize_regenerate: a failed run must leave the old line in place.
    else:
        user_input = str(runtime.get("user_input") or latest_entry.get("user_input") or "").strip()

    if is_continuation:
        from engine.continuation import (
            CONTINUATION_SENTINEL,
            begin_continuation_turn,
            last_narration_from_history,
        )

        anchor = str(latest_entry.get("continuation_anchor") or "").strip()
        if not anchor:
            anchor = last_narration_from_history((seed_context or {}).get("history") or [])
        if not anchor:
            raise HTTPException(
                status_code=400,
                detail="No narration to continue from for regeneration",
            )
        user_input = begin_continuation_turn(base_ctx, anchor)
        runtime["user_input"] = CONTINUATION_SENTINEL
    elif not user_input:
        raise HTTPException(status_code=400, detail="Latest turn has no user input to regenerate")

    inf = dict(base_ctx.get("inference") or {})

    def _f(key, default):
        v = inf.get(key)
        try:
            return float(v) if v is not None else default
        except (TypeError, ValueError):
            return default

    base_nar = _f("narration_temperature", 0.75)
    base_dec = _f("decision_temperature", 0.15)
    base_fail = _f("failure_temperature", 0.25)
    base_top_p = inf.get("top_p")
    try:
        top_p_f = float(base_top_p) if base_top_p is not None else None
    except (TypeError, ValueError):
        top_p_f = None

    regen_base_seed = random.randint(1, 2_147_483_647)
    regen_attempt = int(runtime.get("regen_attempt") or 0) + 1
    runtime["regen_attempt"] = regen_attempt
    # The first three Regenerate clicks share the narrator instruction.
    # They run a little warmer, on a new seed, so the wording can change and the
    # result can stay. The fourth click is the first different beat.
    # REGEN_BEAT_EXPERIMENT = False keeps this random bump and no beat line.
    from engine.narration_pacing import clamp_regen_narration_temperature
    from engine.narration_panels.regen_variety import apply_regen_draw, experiment_enabled

    if experiment_enabled(base_ctx):
        _draw = apply_regen_draw(
            base_ctx,
            base_temperature=base_nar,
            base_seed=regen_base_seed,
            regen_index=regen_attempt,
        )
        regen_seed = int(_draw["seed"])
        nar_temp = float(_draw["temperature"])
    else:
        regen_seed = regen_base_seed
        nar_temp = clamp_regen_narration_temperature(base_nar + random.uniform(0.1, 0.4))
        base_ctx.pop("_regen_index", None)
    dec_temp = min(0.55, max(0.22, base_dec + random.uniform(0.04, 0.12)))
    fail_temp = min(0.85, max(0.35, base_fail + random.uniform(0.05, 0.14)))
    if top_p_f is not None:
        top_p_adj = min(0.99, max(0.82, top_p_f + random.uniform(0.02, 0.08)))
    else:
        top_p_adj = random.uniform(0.9, 0.98)

    base_ctx.pop("_regen_avoid_drafts", None)

    inf_out = base_ctx.setdefault("inference", {})
    inf_out["seed"] = regen_seed
    inf_out["narration_temperature"] = nar_temp
    inf_out["decision_temperature"] = dec_temp
    inf_out["failure_temperature"] = fail_temp
    inf_out["top_p"] = top_p_adj
    base_ctx["_regen_nonce"] = f"{regen_seed}-{regen_attempt}"
    # Occupancy rolls key off this so each regenerate take re-rolls barge-ins.
    try:
        existing_drafts = latest_entry.get("drafts")
        next_draft_idx = len(existing_drafts) if isinstance(existing_drafts, list) else 0
    except Exception:
        next_draft_idx = 0
    base_ctx["_encounter_draft_index"] = max(0, int(next_draft_idx))
    base_ctx["active_draft_index"] = base_ctx["_encounter_draft_index"]
    base_ctx.pop("_analyst_last_turn", None)
    base_ctx.pop("_social_stage", None)
    # Taken a turn earlier. Restoring it would drop a promise made last turn.
    base_ctx.pop("_social_commitments_snapshot", None)
    base_ctx.pop("_social_take_raw", None)
    base_ctx["_analyst_regen"] = True
    from engine.skill_rolls import keep_roll

    keep_roll(latest_entry, base_ctx)
    note = str(req.note or "").strip()
    if note:
        # The note says what to change, so the automatic new beat stays out of it.
        base_ctx.pop("_regen_index", None)
        base_ctx["_redo"] = {"note": note, "replaces": str(latest_entry.get("narration_text") or "")}

    sampling = {
        "regenerate": True,
        "replay_turn_no": latest_turn_no,
        "seed": regen_seed,
        "regen_attempt": regen_attempt,
        "narration_temperature": nar_temp,
        "decision_temperature": dec_temp,
        "failure_temperature": fail_temp,
        "top_p": top_p_adj,
        # These only change the draw when the provider actually sends them.
        "frequency_penalty": random.uniform(0.35, 0.8),
        "presence_penalty": random.uniform(0.45, 1.0),
        "top_k": random.randint(40, 80),
        "reasoning_effort": "low",
    }
    return user_input, base_ctx, sampling, runtime, latest_entry, regen_attempt


def _reindex_turns(sid: str, turn_log: list) -> None:
    """Search and the timeline follow the take on screen. The take is already saved."""
    try:
        replace_session_turn_index(sid, turn_log)
    except Exception as ex:
        record_persist_failure("turn_index", int(turn_log[-1].get("turn") or 0), ex)


def _finalize_regenerate(
    turn_data, *, base_ctx, runtime, latest_entry, regen_attempt, edited_input=None
):
    """Commit a regenerate draft + launch deferred analyst. Returns public payload."""
    if "error" in turn_data:
        raise HTTPException(status_code=500, detail=turn_data["error"])

    if edited_input is not None:
        latest_entry["user_input"] = edited_input
        runtime["user_input"] = edited_input

    deferred_payload = None
    diagnostics = turn_data.get("diagnostics")
    if isinstance(diagnostics, dict):
        deferred_payload = copy.deepcopy(diagnostics.pop("_deferred_analyst_payload", None))

    turn_log = GAME_SESSION.get("turn_log") or []
    new_draft = _draft_payload_from_turn_data(turn_data)
    # This take starts from pre_context; keep whatever scene the pipeline left on
    # base_ctx (including narrator sublocation commits). Do not wipe back to the
    # seed — that desynced the HUD from diagnostics.scene_move ("Now at …").
    scene_now = str(base_ctx.get("scene") or turn_data.get("scene") or "").strip()
    if scene_now:
        new_draft["scene"] = scene_now
    _drop_stale_place_receipt(new_draft.get("diagnostics"), scene_now)
    latest_entry.setdefault("drafts", []).append(new_draft)
    latest_entry["active_draft_index"] = len(latest_entry["drafts"]) - 1
    latest_entry["timestamp"] = datetime.now().isoformat()
    latest_entry["story_choices"] = []
    _sync_turn_entry_active_fields(latest_entry)
    turn_log[-1] = latest_entry
    GAME_SESSION["turn_log"] = turn_log

    draft_contexts = runtime.setdefault("draft_contexts", [])
    draft_contexts.append(_context_for_runtime_snapshot(base_ctx))
    runtime["degraded"] = False
    runtime["regen_attempt"] = regen_attempt
    latest_entry["_runtime"] = _clone_runtime_dict(runtime)
    GAME_SESSION["latest_turn_runtime"] = runtime
    gen = bump_analyst_generation()
    set_game_session_context(deepcopy_context(draft_contexts[latest_entry["active_draft_index"]]))
    live = GAME_SESSION.get("context")
    if isinstance(live, dict):
        live["_analyst_generation"] = gen
        live["_regen_nonce"] = str(base_ctx.get("_regen_nonce") or "")
        sync_turn_count_from_turn_log(live, turn_log)

    sid = _autosave_game_session_turn_log()
    # Same gate as a normal turn. A failed first save must not block a regenerate
    # that did save, and a failed regenerate save must not let the analyst write.
    latest_entry["durable_save"] = bool(sid)
    if sid:
        _reindex_turns(sid, turn_log)
    # Same enrich as persist_turn_from_data: sanitize roster (vitals/portraits) from the
    # new draft's live context so the HUD can apply sync HP/energy before deferred analyst.
    payload = _enrich_turn_payload(_public_turn_payload(latest_entry), sid)
    turn_no = int(latest_entry.get("turn") or 0)
    if deferred_payload:
        try:
            deferred_payload["active_draft_index"] = int(latest_entry.get("active_draft_index") or 0)
        except (TypeError, ValueError):
            deferred_payload["active_draft_index"] = 0
        launch_deferred_analyst(
            deferred_payload=deferred_payload,
            context_snapshot=deepcopy_context(GAME_SESSION["context"]),
            turn_no=turn_no,
        )
    else:
        write_turn_checkpoint(GAME_SESSION["context"])
    return attach_persist_failures(payload, turn_no)


async def _regenerate_turn_locked(req: TurnRegenerateRequest, http: Optional[Request] = None):
    user_input, base_ctx, sampling, runtime, latest_entry, regen_attempt = _prepare_regenerate(req)
    edited_input = user_input if req.user_input is not None else None
    # The rerun must neither retrieve nor replay the discarded take's rows for this turn.
    _keep_storylines(latest_entry, runtime)
    _purge_turn_rows(
        GAME_SESSION.get("context"), int(latest_entry.get("turn") or 0), "regenerate_purge"
    )
    from engine.dm_sandbox import drop_sandbox_lore

    drop_sandbox_lore(GAME_SESSION.get("context"), from_turn=int(latest_entry.get("turn") or 0))

    from engine.pipeline import TurnPipeline

    if not req.stream:
        pipeline = TurnPipeline(
            user_input,
            base_ctx,
            sampling=sampling,
            defer_analyst=_play_defer_analyst(base_ctx),
        )
        committed = False
        try:
            turn_data = await _run_while_connected(pipeline, http)
            payload = _finalize_regenerate(
                turn_data,
                base_ctx=base_ctx,
                runtime=runtime,
                latest_entry=latest_entry,
                regen_attempt=regen_attempt,
                edited_input=edited_input,
            )
            committed = True
            return payload
        finally:
            if not committed:
                _restore_active_draft_rows(latest_entry)

    queue: asyncio.Queue = asyncio.Queue()
    pipeline = TurnPipeline(
        user_input,
        base_ctx,
        sampling=sampling,
        stream_events=queue,
        defer_analyst=_play_defer_analyst(base_ctx),
    )

    async def _run_pipeline():
        try:
            result = await pipeline.run()
        except asyncio.CancelledError:
            raise
        except Exception as ex:
            result = {
                "error": f"Pipeline error: {type(ex).__name__}",
                "diagnostics": {"error_type": type(ex).__name__},
            }
        await queue.put({"type": "_pipeline_done", "result": result})

    producer = asyncio.create_task(_run_pipeline())

    async def _event_stream():
        committed = False
        try:
            while True:
                item = await queue.get()
                if item.get("type") == "_pipeline_done":
                    try:
                        payload = _finalize_regenerate(
                            item.get("result") or {},
                            base_ctx=base_ctx,
                            runtime=runtime,
                            latest_entry=latest_entry,
                            regen_attempt=regen_attempt,
                            edited_input=edited_input,
                        )
                        committed = True
                        yield json.dumps({"type": "sync_complete", **payload}, ensure_ascii=False) + "\n"
                    except HTTPException as ex:
                        detail = ex.detail if isinstance(ex.detail, str) else "Regenerate failed"
                        yield json.dumps({"type": "error", "error": detail}, ensure_ascii=False) + "\n"
                    break
                yield json.dumps(item, ensure_ascii=False) + "\n"
        finally:
            await _cancel_pipeline_producer(producer)
            try:
                if not committed:
                    _restore_active_draft_rows(latest_entry)
            finally:
                release_session_mutation()

    return StreamingResponse(_event_stream(), media_type="application/x-ndjson")


@router.get("/turn/latest")
def get_latest_turn() -> Dict[str, Any]:
    """Public snapshot of the latest turn log row (all draft slots, active fields synced)."""
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    turn_log = GAME_SESSION.get("turn_log") or []
    if not turn_log:
        raise HTTPException(status_code=400, detail="No turns yet")
    latest_entry = turn_log[-1]
    sid = GAME_SESSION.get("session_id")
    payload = _enrich_turn_payload(_public_turn_payload(latest_entry), sid)
    payload["pending_analyst"] = analyst_pending_for_live()
    return payload


@router.post("/turn/patch_latest")
def patch_latest_turn(body: TurnPatchLatestRequest):
    """Edit a stored turn.

    Rewrites ``turn_log``, ``context['history']`` and ``latest_turn_runtime`` — the same
    live state a turn or regenerate is writing — so it takes the single-session guard like
    every other mutation. Without it, an edit landing mid-turn could interleave with the
    pipeline's own history append and lose one of the two writes. Does not wait on the
    deferred analyst: this is a stored-text rewrite.
    """
    try:
        acquire_session_mutation("a turn edit")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex)) from ex
    try:
        return _patch_latest_turn_locked(body)
    finally:
        release_session_mutation()


def _patch_latest_turn_locked(body: TurnPatchLatestRequest):
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    if body.user_input is None and body.panels is None and body.narration_text is None:
        raise HTTPException(status_code=400, detail="Provide user_input, narration_text, and/or panels")
    turn_log = GAME_SESSION.get("turn_log") or []
    if not turn_log:
        raise HTTPException(status_code=400, detail="No turn to patch")

    target_entry: Optional[Dict[str, Any]] = None
    target_idx = -1
    if body.turn is not None:
        want = int(body.turn)
        for i, entry in enumerate(turn_log):
            if int(entry.get("turn") or 0) == want:
                target_entry = entry
                target_idx = i
                break
        if target_entry is None:
            raise HTTPException(status_code=404, detail=f"Turn {want} not found")
    else:
        target_entry = turn_log[-1]
        target_idx = len(turn_log) - 1

    if bool((target_entry.get("diagnostics") or {}).get("command_mode")):
        raise HTTPException(status_code=400, detail="Cannot patch command-mode turns")

    _ensure_turn_entry_drafts(target_entry)
    if not isinstance(target_entry.get("drafts"), list) or not target_entry.get("drafts"):
        raise HTTPException(status_code=400, detail="Turn has no editable draft")

    active_draft, _ = _active_draft_from_entry(target_entry)
    if not isinstance(active_draft, dict):
        raise HTTPException(status_code=400, detail="Active draft missing")

    prior_entry = copy.deepcopy(target_entry)
    prior_runtime = copy_turn_runtime(GAME_SESSION.get("latest_turn_runtime"))
    ctx_for_edit = GAME_SESSION.get("context")
    prior_history = (
        list(ctx_for_edit.get("history"))
        if isinstance(ctx_for_edit, dict) and isinstance(ctx_for_edit.get("history"), list)
        else None
    )

    if body.panels is not None:
        if not isinstance(body.panels, list) or len(body.panels) == 0:
            raise HTTPException(status_code=400, detail="panels must be a non-empty list")
        roster = []
        ctx = GAME_SESSION.get("context")
        if isinstance(ctx, dict) and isinstance(ctx.get("characters"), list):
            roster = ctx.get("characters") or []
        validated, err = validate_patched_panels(body.panels, active_roster=roster)
        if err or validated is None:
            raise HTTPException(status_code=400, detail=err or "invalid panels")
        body.panels = validated

    if body.user_input is not None:
        target_entry["user_input"] = str(body.user_input).strip()

    if body.narration_text is not None:
        blob = str(body.narration_text).strip()
        active_draft["narration_text"] = blob
        active_draft["panels"] = []

    if body.panels is not None:
        blob = _assistant_plain_from_panels(body.panels)
        active_draft["panels"] = copy.deepcopy(body.panels)
        active_draft["narration_text"] = blob or str(active_draft.get("narration_text") or "")

    _sync_turn_entry_active_fields(target_entry)

    is_bootstrap = bool(target_entry.get("bootstrap"))
    is_latest = target_idx == len(turn_log) - 1
    if is_latest and not is_bootstrap:
        runtime = _coerce_latest_runtime(target_entry)
        if isinstance(runtime, dict):
            if body.user_input is not None:
                runtime["user_input"] = str(body.user_input).strip()
            target_entry["_runtime"] = _clone_runtime_dict(runtime)
            GAME_SESSION["latest_turn_runtime"] = runtime

    turn_log[target_idx] = target_entry
    GAME_SESSION["turn_log"] = turn_log

    sid = _autosave_game_session_turn_log()
    if not sid:
        turn_log[target_idx] = prior_entry
        GAME_SESSION["turn_log"] = turn_log
        if isinstance(ctx_for_edit, dict) and prior_history is not None:
            ctx_for_edit["history"] = prior_history
        if prior_runtime is None:
            GAME_SESSION.pop("latest_turn_runtime", None)
        else:
            GAME_SESSION["latest_turn_runtime"] = prior_runtime
        raise HTTPException(status_code=500, detail="Could not save that edit")
    if isinstance(ctx_for_edit, dict) and not is_bootstrap:
        _remember_text_edit(ctx_for_edit, target_entry, prior_entry, body)
        sid = _autosave_game_session_turn_log() or sid
        replace_session_turn_index(sid, GAME_SESSION["turn_log"])
        if is_latest:
            write_mechanical_command_checkpoint(ctx_for_edit)
    if is_latest:
        # Edited prose of the turn the worker may still be extracting. Discard that extract
        # only after the edit is on disk. A failed save leaves the previous text and worker.
        bump_analyst_generation()

    payload = _public_turn_payload(target_entry)
    if sid:
        payload["session_id"] = sid
    return payload


def _entry_plain_text(entry: Dict[str, Any]) -> str:
    return _assistant_plain_from_panels(entry.get("panels") or []) or str(
        entry.get("narration_text") or ""
    ).strip()


def _remember_text_edit(ctx: Dict[str, Any], entry: Dict[str, Any], prior: Dict[str, Any], body: Any) -> None:
    """The narrator must read the edited turn, not the one the player replaced."""
    from engine.context.session_lifecycle import edit_remembered_turn

    turn_no = int(entry.get("turn") or 0)
    text_changed = body.narration_text is not None or body.panels is not None
    narration = _entry_plain_text(entry) if text_changed or body.user_input is not None else None
    edit = {
        "old_narration": _entry_plain_text(prior),
        "narration": narration if text_changed else None,
        "user_input": entry.get("user_input") if body.user_input is not None else None,
        "old_user_input": prior.get("user_input"),
        "turn_log": GAME_SESSION.get("turn_log"),
    }
    try:
        edit_remembered_turn(ctx, turn_no, **edit)
        # Rewinding or flipping back to this turn restores its snapshot.
        runtime = entry.get("_runtime") if isinstance(entry.get("_runtime"), dict) else {}
        drafts = runtime.get("draft_contexts") if isinstance(runtime.get("draft_contexts"), list) else []
        idx = int(entry.get("active_draft_index") or 0)
        held = ctx.get("_pending_turn")
        if 0 <= idx < len(drafts) and isinstance(drafts[idx], dict):
            snap = drafts[idx].get("_pending_turn")
            if isinstance(held, dict) and int(held.get("turn_number") or 0) == turn_no:
                drafts[idx]["_pending_turn"] = copy.deepcopy(held)
                GAME_SESSION["latest_turn_runtime"] = None
                _coerce_latest_runtime(entry)
            elif isinstance(snap, dict):
                for key in ("narration", "user_input"):
                    if edit[key] is not None and not (key == "user_input" and entry.get("continuation")):
                        snap[key] = edit[key]
    except Exception as ex:
        record_persist_failure("text_edit_memory", turn_no, ex, ctx)


@router.post("/turn/draft/select")
def select_turn_draft(req: TurnDraftSelectRequest):
    """Load a stored draft slot. Never waits on or launches an analyst LLM."""
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    try:
        acquire_session_mutation("draft select", blocking=True, timeout=REGEN_MUTATION_WAIT_S)
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex)) from ex
    try:
        return _select_turn_draft_locked(req)
    finally:
        release_session_mutation()


def _inflight_analyst_draft_index(entry: Dict[str, Any], drafts: list) -> Optional[int]:
    """Draft index of a busy worker that can still pass the same-turn identity check.

    ``analyst_pending_for_live`` is true only when the worker's generation matches
    and its launch draft is the active one. A generation mismatch means the job
    can no longer commit, so this returns None instead of bumping again.
    """
    if not analyst_worker_busy() or not isinstance(entry, dict):
        return None
    saved = entry.get("active_draft_index")
    try:
        for i in range(len(drafts)):
            entry["active_draft_index"] = i
            if analyst_pending_for_live():
                return i
        return None
    finally:
        entry["active_draft_index"] = saved


def _draft_restore_ledger(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Ledger the outgoing take had published, so a failed select can put it back."""
    drafts = entry.get("drafts") if isinstance(entry.get("drafts"), list) else []
    try:
        idx = int(entry.get("active_draft_index") or 0)
    except (TypeError, ValueError):
        idx = 0
    draft = drafts[idx] if 0 <= idx < len(drafts) and isinstance(drafts[idx], dict) else {}
    return take_ledger(draft.get("diagnostics")) or {}


def _select_turn_draft_locked(req: TurnDraftSelectRequest):
    turn_log = GAME_SESSION.get("turn_log") or []
    if not turn_log:
        raise HTTPException(status_code=400, detail="No turn to select")
    latest_entry = turn_log[-1]
    latest_turn_no = int(latest_entry.get("turn") or 0)
    if req.turn is not None and int(req.turn) != latest_turn_no:
        raise HTTPException(status_code=400, detail="Only the latest turn can change active draft")
    drafts = latest_entry.get("drafts")
    if not isinstance(drafts, list) or not drafts:
        raise HTTPException(status_code=400, detail="Latest turn has no drafts")
    idx = int(req.draft_index)
    if idx < 0 or idx >= len(drafts):
        raise HTTPException(status_code=400, detail="Invalid draft index")

    runtime = _coerce_latest_runtime(latest_entry)
    if not isinstance(runtime, dict):
        raise HTTPException(status_code=400, detail="Draft runtime context unavailable")
    draft_contexts = runtime.get("draft_contexts")
    if not isinstance(draft_contexts, list) or idx >= len(draft_contexts):
        raise HTTPException(status_code=400, detail="Draft runtime context unavailable")

    # Flush Unlock/God/live sim edits onto the outgoing take before installing another.
    outgoing_idx = int(latest_entry.get("active_draft_index") or 0)
    prefs_source = GAME_SESSION.get("context")
    if isinstance(prefs_source, dict):
        store_live_on_draft_slot(prefs_source, draft_index=outgoing_idx, autosave=False)
        runtime = latest_entry.get("_runtime") if isinstance(latest_entry.get("_runtime"), dict) else runtime
        draft_contexts = runtime.get("draft_contexts") if isinstance(runtime, dict) else draft_contexts
        if not isinstance(draft_contexts, list) or idx >= len(draft_contexts):
            raise HTTPException(status_code=400, detail="Draft runtime context unavailable")

    outgoing_storylines = _keep_storylines(latest_entry, runtime)
    prior_entry = copy.deepcopy(latest_entry)
    prior_ctx = deepcopy_context(prefs_source) if isinstance(prefs_source, dict) else None
    did_replace = False

    latest_entry["active_draft_index"] = idx
    latest_entry["story_choices"] = []
    _sync_turn_entry_active_fields(latest_entry)
    turn_log[-1] = latest_entry
    GAME_SESSION["turn_log"] = turn_log
    latest_entry["_runtime"] = _clone_runtime_dict(runtime)
    gen = current_analyst_generation()
    # Keep Look / pacing / style prefs on the save, not on whichever draft take is active.
    from api.routers.session_prefs import overlay_session_scoped_prefs

    set_game_session_context(deepcopy_context(draft_contexts[idx]))
    live = GAME_SESSION.get("context")
    if isinstance(live, dict):
        if isinstance(prefs_source, dict):
            overlay_session_scoped_prefs(prefs_source, live)
            carry_pins(prefs_source, live, last_turn=latest_turn_no, other_take=True)
            carry_session_identity(prefs_source, live)
        live["_analyst_generation"] = gen

    active_draft = drafts[idx] if isinstance(drafts[idx], dict) else {}
    draft_diag = dict(active_draft.get("diagnostics") or {})
    ap = draft_diag.get("analyst_pipeline") if isinstance(draft_diag.get("analyst_pipeline"), dict) else {}
    pending = analyst_result_pending(draft_diag)
    ese_ledger = ap.get("ese_ledger") if isinstance(ap.get("ese_ledger"), dict) else None
    # Empty replace purges this turn's rows. Do that only after an in-flight
    # extract can no longer commit them onto the draft just selected.
    skip_ledger_replace = False
    installing_empty = pending or not isinstance(ese_ledger, dict)
    inflight_idx = (
        _inflight_analyst_draft_index(latest_entry, drafts)
        if isinstance(live, dict) and installing_empty
        else None
    )
    if inflight_idx is not None and inflight_idx == idx:
        # This take's worker still owns the commit. A bump would make its
        # identity check fail, and an empty purge would delete its rows.
        skip_ledger_replace = True
    elif inflight_idx is not None and isinstance(live, dict):
        # Another take can still commit. Invalidate it before the empty purge
        # so the same-turn generation check rejects a live commit here.
        gen = bump_analyst_generation()
        live["_analyst_generation"] = gen
    if isinstance(live, dict) and not skip_ledger_replace:
        replace_turn_analyst_ledger(
            live_ctx=live,
            ese_ledger=take_ledger(draft_diag) or {},
            turn_no=latest_turn_no,
        )
        _restore_take_lore(live, draft_diag, latest_turn_no)
        did_replace = True
    _return_storylines(live, draft_contexts[idx], latest_turn_no)
    if isinstance(live, dict):
        try:
            client_chars = sanitize_characters_for_client(
                live.get("characters") or [],
                _play_world_id(live),
                user_character=str(live.get("user_character") or ""),
                persona_id=str(live.get("persona_id") or ""),
                memory_isolated=bool(live.get("memory_isolated")),
                play_context=live,
            )
            if isinstance(drafts[idx], dict):
                drafts[idx]["characters"] = client_chars
            _sync_turn_entry_active_fields(latest_entry)
        except Exception as ex:
            print(f"[draft/select] character sanitize: {ex}")

    sid = _autosave_game_session_turn_log()
    if not sid:
        if did_replace and isinstance(prior_ctx, dict):
            replace_turn_analyst_ledger(
                live_ctx=prior_ctx,
                ese_ledger=_draft_restore_ledger(prior_entry),
                turn_no=latest_turn_no,
            )
        _return_storylines(prior_ctx, outgoing_storylines, latest_turn_no)
        turn_log[-1] = prior_entry
        GAME_SESSION["turn_log"] = turn_log
        if isinstance(prior_ctx, dict):
            prior_ctx["_analyst_generation"] = current_analyst_generation()
            set_game_session_context(prior_ctx)
        raise HTTPException(status_code=500, detail="Could not save the selected draft")
    _reindex_turns(sid, turn_log)
    write_mechanical_command_checkpoint(GAME_SESSION.get("context") or {})
    payload = _enrich_turn_payload(_public_turn_payload(latest_entry), sid)
    payload["pending_analyst"] = analyst_pending_for_live()
    return payload


@router.get("/agendas")
def get_session_agendas():
    """Fetch all active NPC goals from the deterministic state layer."""
    if "context" not in GAME_SESSION:
        return {"agendas": []}
    
    sid = GAME_SESSION.get("session_id")
    if not sid:
        # Fallback to the memory session id if session hasn't been saved yet
        sid = GAME_SESSION["context"].get("memory_session_id")
        
    if not sid:
        return {"agendas": []}
        
    try:
        from engine.agenda_manager import get_active_agendas
        from engine.memory_store import world_id_from_context

        ctx = GAME_SESSION.get("context") or {}
        try:
            world_id = world_id_from_context(ctx)
        except ValueError:
            world_id = None
        return {
            "agendas": get_active_agendas(
                str(sid), world_id=world_id, context=ctx, include_done=True
            )
        }
    except Exception as e:
        print(f"[API] Error fetching agendas: {e}")
        return {"agendas": [], "error": str(e)}


