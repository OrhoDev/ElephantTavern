"""Scene commit hook: occupancy cycle after ``commit_scene_move``."""

from __future__ import annotations

from typing import Any, Dict

from engine.presence.occupancy import (
    _SITE_LOCAL_INJECT_KEYS,
    drop_old_site_occupants,
    sync_cast_on_player_site_change,
    try_schedule_encounter,
)


def after_scene_commit(
    context: Dict[str, Any],
    *,
    previous: str,
    source: str,
) -> Dict[str, Any]:
    """Drop inject locals at the old site, then run occupancy inject at the new site.

    Cast sync waits until the analyst ESE batch finishes so co-travel
    ``location.current`` ops in the same turn can keep companions.
    """
    out: Dict[str, Any] = {"source": str(source or "").strip() or "unknown"}
    prev = str(previous or "").strip()
    if prev:
        departed = drop_old_site_occupants(context, prev)
        if departed:
            out["departed"] = departed
        if int(context.get("_ese_apply_depth") or 0) <= 0:
            left = sync_cast_on_player_site_change(
                context,
                previous=prev,
                new_label=str(context.get("scene") or "").strip(),
                applied_ops=None,
                user_input=str(context.get("_turn_user_input") or ""),
            )
            if left:
                out["cast_left_behind"] = left
    context[_SITE_LOCAL_INJECT_KEYS] = []
    try:
        outcome = try_schedule_encounter(context)
    except Exception as exc:
        outcome = {"applied": False, "reason": "error", "detail": str(exc)}
    out["encounter"] = outcome
    # Any place commit (narrator / slash / ensure / travel) attaches roster
    # people the player already named — same contract as narrator scene_update.
    try:
        from engine.presence.narrator_cast import attach_roster_named_in_turn

        user_line = str(
            context.get("_turn_user_input") or context.get("user_input") or ""
        )
        attached = attach_roster_named_in_turn(
            context,
            user_line,
            evidence="player_named_on_place",
        )
        if attached.get("spawned") or attached.get("dropped") or attached.get("already"):
            out["named_cast"] = attached
    except Exception:
        pass
    return out
