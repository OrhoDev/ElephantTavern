"""Ordered side effects after validated scene commits (travel / analyst location)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from engine.presence.commit import after_scene_commit


def apply_scene_side_effects(
    context: Dict[str, Any],
    *,
    source: str,
    move_info: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Run occupancy drop/inject after a successful ``commit_scene_move``.

    Contract:
    - ``move_info`` is the dict returned by ``commit_scene_move`` (``label``, ``previous``).
    - Callers must not invoke ``after_scene_commit`` separately for the same move.
    - Sets ``context['_scene_commit_source']`` to ``source`` before occupancy runs.
    - Returns the finalize dict from ``after_scene_commit``, or ``None`` when ``move_info`` is falsy.
    """
    if not move_info or not isinstance(context, dict):
        return None
    src = str(source or "").strip() or "unknown"
    context["_scene_commit_source"] = src
    return after_scene_commit(
        context,
        previous=str(move_info.get("previous") or ""),
        source=src,
    )


def apply_player_location_follow(
    context: Dict[str, Any],
    entity_name: Any,
    new_location: str,
) -> Optional[Dict[str, Any]]:
    """When the session player moves (analyst ``location.current``), drag ``scene``.

    Only the player drags the scene: an NPC walking out must not relocate it.
    Scene commit stamps the session player's ``location.current`` only.
    Other cast members who were already traveling with the player stay.
    A missing location row is not a departure. Occupancy locals and people
    added at the site being left stay behind unless this batch commits their
    destination ``location.current`` or ``spawn_entity``, or the player input
    brings them. Someone the extract places elsewhere, or the line names as
    left behind, leaves the cast wing with a durable off-scene location.
    """
    name = str(entity_name or "").strip()
    if not name:
        return None
    from engine.context import get_active_character
    from engine.context.runtime import is_session_player
    from engine.location import commit_scene_move, same_location_label

    char = get_active_character(context, name)
    if not char or not is_session_player(char, context):
        return None
    if same_location_label(context.get("scene"), new_location):
        return None
    from engine.location.travel import publish_scene_move

    info = commit_scene_move(context, new_location, source="analyst")
    if not info:
        return None
    if int(context.get("_ese_apply_depth") or 0) > 0:
        context["_player_site_travel_batch"] = {
            "previous": str(info.get("previous") or ""),
            "new": str(info.get("label") or new_location or "").strip(),
        }
    fin = apply_scene_side_effects(context, source="analyst", move_info=info)
    out = dict(info)
    if fin is not None:
        out["finalize"] = fin
    # Keep context receipt current even when caller has no diagnostics.
    publish_scene_move(context, out)
    return fin


def commit_scene_with_side_effects(
    context: Dict[str, Any],
    label: str,
    *,
    source: str,
    diagnostics: Optional[dict] = None,
) -> Optional[Dict[str, Any]]:
    """``commit_scene_move`` plus occupancy finalize; returns move_info with ``finalize``."""
    from engine.location import commit_scene_move
    from engine.location.travel import publish_scene_move

    info = commit_scene_move(
        context,
        label,
        source=source,
        diagnostics=diagnostics,
    )
    if not info or not isinstance(context, dict):
        return info
    fin = apply_scene_side_effects(context, source=source, move_info=info)
    out = dict(info)
    if fin is not None:
        out["finalize"] = fin
        publish_scene_move(context, out, diagnostics=diagnostics)
    return out
