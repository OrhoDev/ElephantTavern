"""ESE submodule."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

from engine.analyst.op_dispatch import OpRegistry
from engine.ese.apply_handlers import ApplyCtx, register_apply_handlers
from engine.ese.combat import _derive_combat_active
from engine.ese.work import _ese_work_context, _publish_ese_work

APPLY_REGISTRY: OpRegistry = OpRegistry(name="apply")
register_apply_handlers(APPLY_REGISTRY)


def _finalize_player_site_cast(
    context: Dict[str, Any],
    applied_ops: List[Dict[str, Any]],
) -> List[str]:
    """Keep traveling companions after the analyst batch.

    A missing location row does not drop someone who was already with the player.
    Named-on-place attach is deferred until after this sync so destination
    arrivals are not wiped as left-behind spawns from the old site.
    """
    if int(context.get("_ese_apply_depth") or 0) != 1:
        return []
    batch = context.pop("_player_site_travel_batch", None)
    left: List[str] = []
    if isinstance(batch, dict):
        from engine.presence.occupancy import sync_cast_on_player_site_change

        left = sync_cast_on_player_site_change(
            context,
            previous=str(batch.get("previous") or ""),
            new_label=str(batch.get("new") or context.get("scene") or ""),
            applied_ops=applied_ops,
            user_input=str(context.get("_turn_user_input") or ""),
        )
    from engine.presence.commit import flush_pending_named_cast_attach

    attached = flush_pending_named_cast_attach(context)
    if isinstance(attached, dict) and (
        attached.get("spawned") or attached.get("already")
    ):
        # Surface on the ESE ledger so turn diagnostics can mirror narrator path.
        context.setdefault("_scene_commit_named_cast", attached)
    return left


def _release_ese_apply_depth(context: Dict[str, Any], base_depth: int) -> None:
    context["_ese_apply_depth"] = base_depth
    if base_depth <= 0:
        context.pop("_ese_apply_depth", None)
        context.pop("_player_site_travel_batch", None)


def apply_ese_ops(
    changes: List[Dict[str, Any]],
    context: Dict[str, Any],
    turn_events: Optional[List[Dict[str, Any]]] = None,
    *,
    session_id: Optional[int] = None,
    turn_number: Optional[int] = None,
    persist_changes: bool = True,
    char_entities: Optional[Dict[int, str]] = None,
    turn_witnesses: Optional[List[str]] = None,
    social_mode: bool = False,
    replay_mode: bool = False,
) -> Dict[str, Any]:
    """
    Apply validated analyst extractions to RAM, then persist in one SQLite transaction.

    When ``persist_changes`` and ``session_id`` are set, RAM apply runs on a copy.
    ``persist_applied_ese_ops`` is the only SQLite writer. Live context is published
    only after that transaction commits.
    """
    live_context = context
    use_copy = bool(persist_changes and session_id)
    if use_copy:
        context = _ese_work_context(live_context)
    base_depth = int(context.get("_ese_apply_depth") or 0)
    context["_ese_apply_depth"] = base_depth + 1
    try:
        return _apply_ese_ops_unlocked(
            changes,
            context,
            turn_events,
            session_id=session_id,
            turn_number=turn_number,
            persist_changes=persist_changes,
            char_entities=char_entities,
            turn_witnesses=turn_witnesses,
            social_mode=social_mode,
            replay_mode=replay_mode,
            live_context=live_context,
            use_copy=use_copy,
        )
    finally:
        _release_ese_apply_depth(context, base_depth)


def _apply_ese_ops_unlocked(
    changes: List[Dict[str, Any]],
    context: Dict[str, Any],
    turn_events: Optional[List[Dict[str, Any]]] = None,
    *,
    session_id: Optional[int] = None,
    turn_number: Optional[int] = None,
    persist_changes: bool = True,
    char_entities: Optional[Dict[int, str]] = None,
    turn_witnesses: Optional[List[str]] = None,
    social_mode: bool = False,
    replay_mode: bool = False,
    live_context: Optional[Dict[str, Any]] = None,
    use_copy: bool = False,
) -> Dict[str, Any]:
    if live_context is None:
        live_context = context

    turn_no = int(turn_number or context.get("turn_count") or 0)
    attr_batch: List[Dict[str, Any]] = []
    rel_batch: List[Dict[str, Any]] = []
    applied_ops: List[Dict[str, Any]] = []
    vitals_applied: Dict[str, Set[str]] = {}

    if turn_witnesses is not None:
        context["_turn_witnesses"] = list(turn_witnesses)

    for change in changes:
        if not change.get("committed"):
            continue
        op_type = str(change.get("type") or "").strip()
        handler = APPLY_REGISTRY.get(op_type)
        if handler is None:
            continue
        handler(
            ApplyCtx(
                change=change,
                context=context,
                turn_events=turn_events,
                session_id=session_id,
                turn_no=turn_no,
                attr_batch=attr_batch,
                rel_batch=rel_batch,
                applied_ops=applied_ops,
                vitals_applied=vitals_applied,
                replay=replay_mode,
            )
        )

    combat_write = _derive_combat_active(applied_ops, context, social_mode=social_mode)
    if combat_write is not None:
        context["combat_active"] = bool(combat_write)

    ese_out = {
        "applied_ops": applied_ops,
        "vitals_applied": {k: sorted(v) for k, v in vitals_applied.items()},
        "attribute_count": len(attr_batch),
        "relation_count": len(rel_batch),
    }
    left = _finalize_player_site_cast(context, applied_ops)
    if left:
        ese_out["cast_left_behind"] = left
    named = context.pop("_scene_commit_named_cast", None)
    if isinstance(named, dict):
        ese_out["named_cast"] = named

    if use_copy and (applied_ops or combat_write is not None):
        import engine.ese_apply as ese

        ese.persist_applied_ese_ops(
            ese_out,
            context,
            session_id=session_id,
            turn_number=turn_no,
            replay_mode=replay_mode,
            push_character_vitals=True,
        )
        _publish_ese_work(live_context, context)
    return ese_out

