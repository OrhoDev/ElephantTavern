"""Scene commit hook: occupancy cycle after ``commit_scene_move``."""

from __future__ import annotations

from typing import Any, Dict

from engine.presence.occupancy import (
    _SITE_LOCAL_INJECT_KEYS,
    drop_old_site_occupants,
    try_schedule_encounter,
)


def after_scene_commit(
    context: Dict[str, Any],
    *,
    previous: str,
    source: str,
) -> Dict[str, Any]:
    """Drop inject locals at the old site, then run occupancy inject at the new site."""
    out: Dict[str, Any] = {"source": str(source or "").strip() or "unknown"}
    prev = str(previous or "").strip()
    if prev:
        departed = drop_old_site_occupants(context, prev)
        if departed:
            out["departed"] = departed
    context[_SITE_LOCAL_INJECT_KEYS] = []
    try:
        outcome = try_schedule_encounter(context)
    except Exception as exc:
        outcome = {"applied": False, "reason": "error", "detail": str(exc)}
    out["encounter"] = outcome
    return out
