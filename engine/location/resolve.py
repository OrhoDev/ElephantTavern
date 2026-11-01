"""Single turn-level scene move resolution (narrator, analyst, closed-form travel)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from engine.location.travel import (
    player_location_extract_is_actionable,
    same_location_label,
    should_skip_location_transfer,
    turn_establishes_place,
)


def scene_committed_this_turn(context: Optional[dict]) -> bool:
    """True when ``commit_scene_move`` already ran for this story beat."""
    if not isinstance(context, dict):
        return False
    try:
        move_turn = int(context.get("_explicit_location_move_turn"))
        turn_no = int(context.get("turn_count") or 0)
    except (TypeError, ValueError):
        return False
    if move_turn == turn_no:
        return True
    # Narrator scene_update may commit before turn_count advances on the same beat.
    if move_turn == turn_no - 1 and move_turn >= 0:
        return True
    return False


def _canonical_narrator_label(label: str, context: dict) -> str:
    new_scene = str(label or "").strip()
    if not new_scene or new_scene.lower() == "none":
        return ""
    from engine.location import build_location_index, resolve_location_node

    sm = context.get("state_manager")
    index = build_location_index(getattr(sm, "locations", None) or [])
    if index:
        node = resolve_location_node(new_scene, index)
        if not node:
            return ""
        return str(node.get("name") or node.get("id") or new_scene).strip()
    return new_scene


def _propose_player_travel(
    context: dict,
    *,
    user_input: str,
    narration: str,
) -> Optional[Dict[str, Any]]:
    from engine.session_locks import is_location_locked

    if is_location_locked(context):
        return None
    label = turn_establishes_place(str(user_input or ""), context)
    if not label:
        return None
    return {"label": label, "source": "player_travel"}


def _propose_narrator_scene(
    context: dict,
    narrator_label: str,
    *,
    user_input: str = "",
) -> Optional[Dict[str, Any]]:
    from engine.session_locks import is_location_locked

    if is_location_locked(context):
        return None
    target = _canonical_narrator_label(narrator_label, context)
    if not target or should_skip_location_transfer(target, context):
        return None
    user = str(user_input or context.get("_turn_user_input") or "")
    established = turn_establishes_place(user, context)
    if not established or not same_location_label(established, target):
        return None
    return {"label": target, "source": "narrator_scene_update"}


def _propose_analyst_player_location(
    context: dict,
    *,
    analyst_player_label: str,
    turn_text: str,
) -> Optional[Dict[str, Any]]:
    from engine.session_locks import is_location_locked

    if is_location_locked(context):
        return None
    label = str(analyst_player_label or "").strip()
    if not label:
        return None
    if not player_location_extract_is_actionable(context, label, turn_text):
        return None
    return {"label": label, "source": "analyst_location"}


def resolve_turn_scene_move(
    context: Optional[dict],
    *,
    user_input: str = "",
    narration: str = "",
    narrator_label: str = "",
    analyst_player_label: str = "",
    include_safety_net: bool = False,
    allow_travel_regex: bool = False,
) -> Dict[str, Any]:
    """Collect ordered proposals and pick one winner (no commit).

    Player-line travel regex is a closed-form fallback after an analyst error
    or a stage that never ran. Narrator ``scene_update`` and analyst
    ``location.current`` stay ahead of it. Outdoor prose is not a location.
    """
    del include_safety_net, narration
    out: Dict[str, Any] = {"proposals": [], "winner": None, "skipped_commit": None}
    if not isinstance(context, dict):
        return out
    if scene_committed_this_turn(context):
        out["skipped_commit"] = {"reason": "scene_already_committed"}
        return out

    builders = [
        lambda: _propose_narrator_scene(
            context, narrator_label, user_input=str(user_input or "")
        ),
        lambda: _propose_analyst_player_location(
            context,
            analyst_player_label=analyst_player_label,
            turn_text=str(user_input or ""),
        ),
    ]
    if allow_travel_regex:
        builders.append(
            lambda: _propose_player_travel(
                context, user_input=user_input, narration=""
            )
        )

    proposals: List[Dict[str, Any]] = []
    winner: Optional[Dict[str, Any]] = None
    for build in builders:
        prop = build()
        if not prop:
            continue
        proposals.append(dict(prop))
        if winner is None:
            winner = prop
    out["proposals"] = proposals
    out["winner"] = winner
    return out


def apply_resolved_turn_scene_move(
    context: Optional[dict],
    resolved: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Commit the resolve winner once and run occupancy side effects."""
    if not isinstance(context, dict):
        return None
    if scene_committed_this_turn(context):
        return {"skipped": True, "reason": "scene_already_committed"}
    winner = (resolved or {}).get("winner") if isinstance(resolved, dict) else None
    if not isinstance(winner, dict):
        return None
    label = str(winner.get("label") or "").strip()
    if not label:
        return None
    src = str(winner.get("source") or "location_resolve").strip() or "location_resolve"
    from engine.presence.boundary import commit_scene_with_side_effects

    info = commit_scene_with_side_effects(context, label, source=src)
    if not info:
        return None
    return {**info, "source": src, "previous": info.get("previous"), "label": info.get("label") or label}


def player_location_label_from_extractions(
    context: dict,
    extractions: Any,
    *,
    committed_only: bool = True,
) -> str:
    """Session player ``location.current`` value from analyst rows."""
    from engine.context import get_active_character
    from engine.context.runtime import is_session_player

    if not isinstance(extractions, list):
        return ""
    for ext in extractions:
        if not isinstance(ext, dict):
            continue
        if committed_only and not ext.get("committed"):
            continue
        if str(ext.get("type") or "").strip().lower() != "attribute":
            continue
        if str(ext.get("attribute") or "").strip() != "location.current":
            continue
        entity_name = str(ext.get("entity") or "").strip()
        if not entity_name:
            continue
        char = get_active_character(context, entity_name)
        if not char or not is_session_player(char, context):
            continue
        return str(ext.get("new_value") or "").strip()
    return ""


def sync_turn_scene_from_resolve(
    tc: Any,
    *,
    analyst_player_label: str = "",
    include_safety_net: bool = False,
    allow_travel_regex: bool = False,
    system_location_event: bool = True,
) -> Optional[Dict[str, Any]]:
    """Resolve + apply on a turn controller; writes ``location_resolve`` diagnostics."""
    ctx = getattr(tc, "context", None)
    if not isinstance(ctx, dict):
        return None
    user_input = str(getattr(tc, "user_input", "") or "")
    narration = str(getattr(tc, "final_output", "") or getattr(tc, "narration", "") or "")
    diag = getattr(tc, "diagnostics", None)
    if not isinstance(diag, dict):
        diag = {}

    narrator_label = ""
    doc = getattr(tc, "narration_document", None)
    if isinstance(doc, dict):
        from engine.location.narrator_scene import scene_label_from_narration_document

        narrator_label = scene_label_from_narration_document(doc)
    if not narrator_label:
        from engine.location.narrator_scene import scene_label_from_raw_response

        narrator_label = scene_label_from_raw_response(
            str(diag.get("raw_response") or "")
        )

    resolved = resolve_turn_scene_move(
        ctx,
        user_input=user_input,
        narration=narration,
        narrator_label=narrator_label,
        analyst_player_label=analyst_player_label,
        include_safety_net=include_safety_net,
        allow_travel_regex=allow_travel_regex,
    )
    diag["location_resolve"] = resolved
    move = apply_resolved_turn_scene_move(ctx, resolved)
    if not move or move.get("skipped"):
        if move and isinstance(diag, dict):
            diag.setdefault("location_resolve", resolved)["applied"] = move
        return move
    from engine.presence.preflight import apply_location_move_to_turn

    apply_location_move_to_turn(
        tc,
        move,
        diagnostics_key="explicit_location_move",
        system_location_event=system_location_event,
    )
    if isinstance(diag, dict):
        diag["location_resolve"] = {**resolved, "applied": move}
    src = str(move.get("source") or "")
    if src == "safety_net":
        diag["narrator_scene_sync"] = move
    return move
