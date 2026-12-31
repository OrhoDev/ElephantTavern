from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from api.state import GAME_SESSION
from engine.rule_compiler import compile_rule_in_background

router = APIRouter(tags=["rules"])

class RuleCreatePayload(BaseModel):
    scope: str
    scope_id: int
    rule_text: str

class RuleEditPayload(BaseModel):
    rule_text: str

@router.get("/rules/session-active")
def rules_session_active():
    """All active HARD RULE rows for the current live session (world + roster characters)."""
    from engine.memory_store import (
        get_active_rules,
        get_entity_id_by_name,
        get_entity_name,
        world_id_from_context,
    )

    ctx = GAME_SESSION.get("context")
    if not ctx:
        return {"world_entity_id": None, "rules": []}

    state = ctx.get("state_manager")
    wn = (getattr(state, "world_name", "") or "").strip()
    standalone = bool(ctx.get("standalone")) or wn.lower() == "standalone" or not wn
    world_id = world_id_from_context(ctx) if not standalone else wn

    world_eid = None
    merged: List[Dict[str, Any]] = []

    if not standalone:
        world_eid = get_entity_id_by_name(wn, world_id=world_id)
        if world_eid:
            for r in get_active_rules("world", world_eid):
                merged.append(
                    {
                        **r,
                        "scope_label": "world",
                        "entity_name": get_entity_name(world_eid) or wn,
                    }
                )

    for c in ctx.get("characters") or []:
        nm = c.get("name")
        if not nm:
            continue
        cid = get_entity_id_by_name(nm, world_id=world_id)
        if not cid:
            continue
        for r in get_active_rules("character", cid):
            merged.append(
                {
                    **r,
                    "scope_label": "character",
                    "entity_name": nm,
                }
            )

    return {"world_entity_id": world_eid, "rules": merged}

def _resolve_rules_scope_id(
    scope: str,
    key: str,
    *,
    studio_world_id: Optional[str] = None,
) -> Optional[int]:
    """Resolve HARD RULE scope to memory-store entity id; provision from active session when missing."""
    from engine.memory_store import create_entity, get_entity_id_by_name, world_id_from_context

    k = str(key or "").strip()
    if not k:
        return None
    ctx = GAME_SESSION.get("context") if isinstance(GAME_SESSION.get("context"), dict) else None
    try:
        world_id = world_id_from_context(ctx) if ctx else k
    except ValueError:
        world_id = k
    eid = get_entity_id_by_name(k, world_id=world_id)
    if eid is not None:
        return eid

    sc = str(scope or "").strip().lower()
    studio_wid = str(studio_world_id or "").strip()
    if studio_wid:
        if sc == "character":
            try:
                return create_entity(k, "character", is_player=False, world_id=studio_wid)
            except Exception:
                return get_entity_id_by_name(k, world_id=studio_wid)
        if sc == "world":
            try:
                return create_entity(k, "world", is_player=False, world_id=studio_wid)
            except Exception:
                return get_entity_id_by_name(k, world_id=studio_wid)

    if sc == "world" and ctx:
        state = ctx.get("state_manager")
        world_slug = str(getattr(state, "world_name", "") or "").strip().lower()
        if world_slug and k.lower() == world_slug:
            try:
                return create_entity(k, "world", is_player=False, world_id=world_slug)
            except Exception:
                return None
        return None

    if sc == "character" and ctx:
        user_token = str(ctx.get("user_character") or "").strip().lower()
        user_label = str(ctx.get("user_character_label") or "").strip()
        for c in ctx.get("characters") or []:
            if not isinstance(c, dict):
                continue
            cname = str(c.get("name") or "").strip()
            cid = str(c.get("character_id") or c.get("char_key") or "").strip().lower()
            if not cname:
                continue
            if cname.lower() != k.lower() and cid != k.lower():
                continue
            is_player = bool(
                (user_token and cid == user_token)
                or (user_label and cname.lower() == user_label.lower())
                or c.get("is_player")
            )
            try:
                return create_entity(cname, "character", is_player=is_player, world_id=world_id)
            except Exception:
                return None
    return None

@router.get("/rules/lookup")
def rules_lookup(
    scope: str,
    slug: Optional[str] = None,
    name: Optional[str] = None,
    world_id: Optional[str] = None,
):
    """Resolve catalog slug / character display name → SQLite entities.id for HARD RULE scopes."""
    s = str(scope or "").strip().lower()
    studio_wid = str(world_id or "").strip() or None
    if s == "world":
        key = (slug or "").strip()
        if not key:
            return JSONResponse({"error": "slug required"}, status_code=400)
        eid = _resolve_rules_scope_id("world", key, studio_world_id=studio_wid or key)
        return {"scope": "world", "scope_id": eid}

    if s == "character":
        key = (name or slug or "").strip()
        if not key:
            return JSONResponse({"error": "name or slug required"}, status_code=400)
        eid = _resolve_rules_scope_id("character", key, studio_world_id=studio_wid)
        return {"scope": "character", "scope_id": eid}

    return JSONResponse({"error": "scope must be 'world' or 'character'"}, status_code=400)

@router.get("/rules/{scope}/{scope_id}")
def get_rules_route(scope: str, scope_id: int):
    from engine.memory_store import get_active_rules

    sc = scope.strip().lower()
    if sc not in ("world", "character"):
        raise HTTPException(status_code=400, detail="invalid scope")
    return {"rules": get_active_rules(sc, scope_id)}

@router.post("/rules")
def create_rule_route(payload: RuleCreatePayload):
    from engine.memory_store import add_rule

    scope = str(payload.scope or "").strip().lower()
    if scope not in ("world", "character"):
        return JSONResponse({"error": "scope must be 'world' or 'character'"}, status_code=400)
    sid = payload.scope_id
    if sid is None or not isinstance(sid, int):
        return JSONResponse({"error": "scope_id must be an integer"}, status_code=400)
    txt = str(payload.rule_text or "").strip()
    if not txt:
        return JSONResponse({"error": "rule_text cannot be empty"}, status_code=400)
    if len(txt) > 300:
        return JSONResponse({"error": "rule_text must be under 300 characters"}, status_code=400)

    rid = add_rule(scope, sid, txt)
    # Compiled off the request path: until it lands the relevance gate treats the rule as
    # always-relevant, so enforcement is never weaker than before compilation.
    compile_rule_in_background(rid, txt)
    return {"id": rid, "status": "created"}

@router.put("/rules/{rule_id}")
def edit_rule_route(rule_id: int, payload: RuleEditPayload):
    from engine.memory_store import update_rule

    txt = str(payload.rule_text or "").strip()
    if not txt:
        return JSONResponse({"error": "rule_text cannot be empty"}, status_code=400)
    if len(txt) > 300:
        return JSONResponse({"error": "rule_text must be under 300 characters"}, status_code=400)
    update_rule(rule_id, txt)
    compile_rule_in_background(rule_id, txt)
    return {"status": "updated"}

@router.delete("/rules/{rule_id}")
def remove_rule_route(rule_id: int):
    from engine.memory_store import delete_rule

    delete_rule(rule_id)
    return {"status": "deleted"}

class AnalystRevertBody(BaseModel):
    """Revert a single Analyst-committed state change."""
    entity_name: str = ""
    attribute: Optional[str] = None
    predicate: Optional[str] = None
    object_name: Optional[str] = None
    extract_type: Optional[str] = None
    secret_id: Optional[str] = None
    stop_id: Optional[str] = None

def _refuse_while_recording() -> None:
    """The analyst finishes on its own copy of the scene and would undo this click."""
    from api.state import analyst_worker_busy

    if analyst_worker_busy():
        raise HTTPException(
            status_code=409, detail="The last reply is still being recorded. Try again in a moment."
        )


def _keep_hand_edit(ctx: Dict[str, Any], what: str) -> None:
    """Put a Memory panel change on the current take and on disk."""
    from api.play_runtime import (
        _sanitize_turn_log_for_persistence,
        store_live_on_active_draft,
        write_mechanical_command_checkpoint,
    )
    from engine.context import save_session

    try:
        store_live_on_active_draft(ctx)
        sid = save_session(
            ctx,
            session_id=GAME_SESSION.get("session_id"),
            label=GAME_SESSION.get("session_label"),
            turn_log=_sanitize_turn_log_for_persistence(GAME_SESSION.get("turn_log", [])),
        )
        if sid and not GAME_SESSION.get("session_id"):
            GAME_SESSION["session_id"] = sid
        write_mechanical_command_checkpoint(ctx)
    except Exception as ex:
        print(f"[API] {what} save warning: {ex}")


@router.post("/memory/analyst/revert")
def analyst_revert(body: AnalystRevertBody):
    """God-mode: undo a single Analyst-committed attribute, relation, or secret."""
    from api.state import SessionBusyError, acquire_session_mutation, release_session_mutation
    from engine.memory_store import (
        get_active_attributes,
        get_entity_id_by_name,
        delete_attribute,
        delete_relation,
        world_id_from_context,
        ensure_memory_event_id,
    )

    ctx = GAME_SESSION.get("context") if isinstance(GAME_SESSION.get("context"), dict) else None
    if not ctx:
        raise HTTPException(status_code=400, detail="No live session")

    try:
        acquire_session_mutation("analyst revert")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex)) from ex
    reverted = False
    try:
        _refuse_while_recording()
        kind = str(body.extract_type or "").strip().lower()
        if kind in ("secret_discover", "secret") or body.secret_id:
            from engine.secrets import revoke_discovery

            sid = str(body.secret_id or body.attribute or "").strip()
            if not sid:
                raise HTTPException(status_code=400, detail="secret_id required")
            ok = reverted = revoke_discovery(ctx, sid, body.entity_name or "")
            return {"status": "reverted" if ok else "not_found", "type": "secret"}

        if kind == "itinerary" or (body.stop_id and kind in ("", "itinerary")):
            from engine.session_itinerary import clear_session_itinerary

            if body.stop_id:
                # Revert a stop add by clearing that stop: rebuild without it
                rows = [r for r in (ctx.get("session_itinerary") or []) if isinstance(r, dict)
                        and str(r.get("id") or "") != str(body.stop_id)]
                ctx["session_itinerary"] = rows
                reverted = True
                return {"status": "reverted", "type": "itinerary"}
            clear_session_itinerary(ctx)
            reverted = True
            return {"status": "reverted", "type": "itinerary"}

        world_id = world_id_from_context(ctx)
        session_event_id = ensure_memory_event_id(ctx)
        if not body.entity_name:
            raise HTTPException(status_code=400, detail="entity_name required")
        subject_id = get_entity_id_by_name(body.entity_name, world_id=world_id)
        if not subject_id:
            raise HTTPException(status_code=404, detail=f"Entity not found: {body.entity_name!r}")

        if body.attribute:
            reverted = delete_attribute(
                subject_id,
                body.attribute,
                session_id=session_event_id,
                world_id=world_id,
                restore_previous=True,
            )
            before = get_active_attributes(subject_id, session_event_id).get(body.attribute)
            # Best-effort live rollback for common analyst keys.
            try:
                from engine.god_mode import apply_god_ops

                attr = str(body.attribute or "")
                if attr.lower().startswith("inventory."):
                    apply_god_ops(ctx, [{
                        "op": "attribute",
                        "entity": body.entity_name,
                        "key": attr,
                        "value": 0 if before in (None, "") else before,
                    }])
                elif attr.lower().startswith("technique.") and attr.lower().endswith(".unlock"):
                    apply_god_ops(ctx, [{
                        "op": "attribute",
                        "entity": body.entity_name,
                        "key": attr,
                        "value": False,
                    }])
                elif attr.lower() in ("status.condition", "status.conditions"):
                    apply_god_ops(ctx, [{
                        "op": "attribute",
                        "entity": body.entity_name,
                        "key": attr,
                        "value": "clear",
                    }])
            except Exception:
                pass
            return {"status": "reverted" if reverted else "not_found", "type": "attribute"}

        if body.predicate and body.object_name:
            object_id = get_entity_id_by_name(body.object_name, world_id=world_id)
            if not object_id:
                raise HTTPException(status_code=404, detail=f"Object entity not found: {body.object_name!r}")
            reverted = delete_relation(
                subject_id,
                body.predicate,
                object_id,
                session_id=session_event_id,
                world_id=world_id,
            )
            try:
                from engine.god_mode import apply_god_ops

                apply_god_ops(ctx, [{
                    "op": "relation_clear",
                    "subject": body.entity_name,
                    "object": body.object_name,
                    "predicate": body.predicate,
                }])
            except Exception:
                pass
            return {"status": "reverted" if reverted else "not_found", "type": "relation"}

        raise HTTPException(status_code=400, detail="Provide attribute, predicate+object_name, secret_id, or itinerary")
    finally:
        if reverted:
            _keep_hand_edit(ctx, "analyst revert")
        release_session_mutation()


class NoteFixBody(BaseModel):
    text: str = ""


class SceneForgetBody(BaseModel):
    forgotten: bool = True


def _memory_owner() -> tuple[Dict[str, Any], int]:
    from engine.memory_store import resolve_memory_event_id

    ctx = GAME_SESSION.get("context") if isinstance(GAME_SESSION.get("context"), dict) else None
    sid = resolve_memory_event_id(ctx) if ctx else None
    if not sid:
        raise HTTPException(status_code=400, detail="No live session")
    return ctx, int(sid)


@router.get("/memory/remembered")
def remembered(notes: str = "", scenes: str = ""):
    """How the memories behind one reply stand now: what they say, and which are forgotten."""
    from engine.memory.note_fixes import memory_state

    _ctx, sid = _memory_owner()
    ids = [[int(v) for v in raw.split(",") if v.strip().isdigit()] for raw in (notes, scenes)]
    return memory_state(sid, *ids)


def _fix_memory(what: str, change) -> Dict[str, Any]:
    from api.state import SessionBusyError, acquire_session_mutation, release_session_mutation

    ctx, sid = _memory_owner()
    try:
        acquire_session_mutation(what)
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex)) from ex
    try:
        if not change(ctx, sid):
            raise HTTPException(status_code=404, detail="That memory is not in this chat any more.")
        return {"status": "saved"}
    finally:
        release_session_mutation()


@router.put("/memory/notes/{note_id}")
def fix_memory_note(note_id: int, body: NoteFixBody):
    """Reword one remembered fact. Empty text forgets it."""
    from engine.memory.note_fixes import fix_note

    return _fix_memory(
        "memory fix",
        lambda ctx, sid: fix_note(sid, note_id, body.text, getattr(ctx.get("state_manager"), "config", None)),
    )


@router.put("/memory/scenes/{event_id}")
def forget_memory_scene(event_id: int, body: SceneForgetBody):
    """Stop bringing one old scene back, or allow it again."""
    from engine.memory.note_fixes import forget_scene

    return _fix_memory("memory fix", lambda _ctx, sid: forget_scene(sid, event_id, body.forgotten))


@router.get("/session/people")
def story_people():
    """People the story made up, with or without a character card made here."""
    from engine.dm_sandbox import is_character_dm_session
    from engine.story_people import list_people

    ctx, _sid = _memory_owner()
    return {"people": [] if is_character_dm_session(ctx) else list_people(ctx)}


def _change_story_person(change) -> Dict[str, Any]:
    from api.state import SessionBusyError, acquire_session_mutation, release_session_mutation

    ctx, _sid = _memory_owner()
    try:
        acquire_session_mutation("story person")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex)) from ex
    try:
        return change(ctx)
    except LookupError as ex:
        raise HTTPException(status_code=404, detail="That person is not in this chat any more.") from ex
    except ValueError as ex:
        raise HTTPException(status_code=502, detail=str(ex)) from ex
    finally:
        release_session_mutation()


@router.post("/session/people/{card_id}/keep")
def keep_story_person(card_id: int):
    """Write a full character card for this person. They can then join this chat's scenes."""
    from engine.story_people import keep_person

    return _change_story_person(lambda ctx: {"status": "kept", **keep_person(ctx, card_id)})


@router.post("/session/people/{card_id}/dismiss")
def dismiss_story_person(card_id: int):
    """This is not a person."""
    from engine.story_people import dismiss_person

    return _change_story_person(lambda ctx: dismiss_person(ctx, card_id) or {"status": "saved"})


class StorylineChangeBody(BaseModel):
    what: str
    words: str = ""


@router.get("/session/storylines")
def session_storylines():
    """What is building up in this chat. Quiet ones come without a title."""
    from engine.storylines.telling import list_for_player

    ctx, _sid = _memory_owner()
    return list_for_player(ctx)


@router.post("/session/storylines")
def change_storyline(body: StorylineChangeBody):
    """The same as ``/storyline <what> <words>``."""
    from api.state import SessionBusyError, acquire_session_mutation, release_session_mutation
    from engine.storylines.commands import change

    ctx, _sid = _memory_owner()
    try:
        acquire_session_mutation("storyline")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex)) from ex
    try:
        return {"said": change(ctx, body.what, body.words)}
    except (LookupError, ValueError) as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    finally:
        release_session_mutation()


class ReplyCheckBody(BaseModel):
    turn: int


@router.post("/memory/check")
def check_reply_against_memory(body: ReplyCheckBody):
    """Is this right? Name the remembered facts one reply contradicts. Writes nothing."""
    from engine.context.roster_labels import user_character_label_for_prompt
    from engine.memory.check_reply import check_reply
    from engine.memory.replay import episodic_retrieval_scope

    ctx, sid = _memory_owner()
    try:
        result = check_reply(
            sid,
            body.turn,
            player=str(user_character_label_for_prompt(ctx) or "").strip(),
            config=getattr(ctx.get("state_manager"), "config", None),
            session_scope=episodic_retrieval_scope(str(ctx.get("memory_session_id") or ""), ctx) or None,
        )
    except LookupError as ex:
        raise HTTPException(status_code=404, detail="That reply has not been recorded yet, or is gone.") from ex
    if result is None:
        raise HTTPException(status_code=502, detail="The model gave no usable answer, so this reply was not checked. Try again.")
    return result


class ArchiveItemBody(BaseModel):
    source_session_id: int
    source_turn: int
    ordinal: int


def _archive_context() -> Dict[str, Any]:
    ctx = GAME_SESSION.get("context") if isinstance(GAME_SESSION.get("context"), dict) else None
    if not ctx:
        raise HTTPException(status_code=400, detail="No live session")
    return ctx


@router.get("/memory/analyst/archive")
def analyst_archive_list():
    """Pending cap-overflow proposals visible on this playthrough."""
    from engine.memory.archive import archive_segments_for_context, list_archive

    ctx = _archive_context()
    segments, viewer = archive_segments_for_context(ctx)
    if viewer <= 0:
        return {"items": []}
    return {"items": list_archive(segments, decided_on_session=viewer, pending_only=True)}


@router.post("/memory/analyst/archive/keep")
def analyst_archive_keep(body: ArchiveItemBody):
    """Apply one archived proposal through the ledger. A second keep is a no-op."""
    from api.state import SessionBusyError, acquire_session_mutation, release_session_mutation
    from engine.memory.archive import keep_archive_item

    ctx = _archive_context()
    try:
        acquire_session_mutation("archive keep")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex))
    try:
        _refuse_while_recording()
        result = keep_archive_item(
            ctx,
            source_session_id=body.source_session_id,
            source_turn=body.source_turn,
            ordinal=body.ordinal,
        )
        if result.get("status") == "error":
            raise HTTPException(status_code=400, detail=str(result.get("flag") or "not_applied"))
        if result.get("status") == "kept" and not result.get("already"):
            _keep_hand_edit(ctx, "archive keep")
        return result
    finally:
        release_session_mutation()


@router.post("/memory/analyst/archive/dismiss")
def analyst_archive_dismiss(body: ArchiveItemBody):
    """Hide one archived proposal. Does not change the ledger."""
    from api.state import SessionBusyError, acquire_session_mutation, release_session_mutation
    from engine.memory.archive import dismiss_archive_item

    ctx = _archive_context()
    try:
        acquire_session_mutation("archive dismiss")
    except SessionBusyError as ex:
        raise HTTPException(status_code=409, detail=str(ex))
    try:
        result = dismiss_archive_item(
            ctx,
            source_session_id=body.source_session_id,
            source_turn=body.source_turn,
            ordinal=body.ordinal,
        )
        if result.get("status") == "error":
            raise HTTPException(status_code=400, detail=str(result.get("flag") or "not_dismissed"))
        return result
    finally:
        release_session_mutation()

