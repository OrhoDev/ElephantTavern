"""Occupancy cycle before narration. Scene commit stays with the narrator tag."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

logger = logging.getLogger("engine.presence.preflight")


def run_travel_occupancy_cycle(
    context: Dict[str, Any],
    *,
    user_input: str = "",
    narration: str = "",
    early_drop_locals: bool = False,
    run_tier_a: bool = True,
    encounter_if_no_move: bool = False,
    tier_a_source: str = "regex_tier_a",
    durable_tier_a: bool = True,
) -> Dict[str, Any]:
    """Optionally schedule an encounter. A player line does not cue a site.

    ``tier_a_source``, ``durable_tier_a``, ``early_drop_locals``, and
    ``run_tier_a`` are accepted so existing call sites keep working. They do
    not commit ``scene`` and they do not drop the cast. Narrator
    ``<scene_update>`` does.
    """
    del tier_a_source, durable_tier_a, early_drop_locals, run_tier_a, user_input, narration
    from engine.presence import try_schedule_encounter

    out: Dict[str, Any] = {}

    if encounter_if_no_move:
        try:
            outcome = try_schedule_encounter(context)
            out["encounter"] = outcome
            out["encounter_only_finalize"] = outcome
        except Exception as exc:
            logger.warning("[encounter] occupancy check failed: %s", exc)
            out["encounter_error"] = str(exc)

    return out


def apply_location_move_to_turn(
    tc: Any,
    move_info: Dict[str, Any],
    *,
    diagnostics_key: Optional[str] = "scene_move",
    system_location_event: bool = False,
) -> None:
    """Attach occupancy side-effects from a committed move; publish place receipt.

    Cue-only dicts (``cued`` / ``commit: false``) are ignored for place receipts.
    Prefer ``attach_scene_move_diagnostics`` when the move already went through
    ``commit_scene_move``.
    """
    from engine.location.travel import attach_scene_move_diagnostics, publish_scene_move
    from engine.presence.travel import append_occupancy_turn_events

    if not isinstance(move_info, dict):
        return
    if move_info.get("skipped"):
        return
    if move_info.get("cued") or move_info.get("commit") is False:
        # Private pre-narration cue — never a player-facing place receipt.
        return
    if not move_info.get("label"):
        return
    ctx = getattr(tc, "context", None)
    if isinstance(ctx, dict) and ctx.get("_scene_move"):
        attach_scene_move_diagnostics(ctx, tc.diagnostics)
    else:
        publish_scene_move(ctx if isinstance(ctx, dict) else None, move_info, diagnostics=tc.diagnostics)
        if diagnostics_key and diagnostics_key != "scene_move":
            # Legacy callers asking for an old key get the same committed payload.
            tc.diagnostics[diagnostics_key] = dict(tc.diagnostics.get("scene_move") or move_info)
    if system_location_event:
        tc.turn_events.append(
            {"type": "system", "text": f"Location: {move_info.get('label')}"}
        )
    fin = move_info.get("finalize")
    if isinstance(fin, dict):
        departed = fin.get("departed") or []
        if departed:
            tc.diagnostics["encounter_departed"] = list(departed)
        enc = fin.get("encounter")
        if isinstance(enc, dict):
            tc.diagnostics["encounter"] = enc or tc.diagnostics.get("encounter")
        append_occupancy_turn_events(tc.turn_events, fin)


def apply_travel_result_to_turn(
    tc: Any,
    result: Dict[str, Any],
    *,
    system_location_event: bool = True,
) -> None:
    """Merge ``run_travel_occupancy_cycle`` output onto turn context diagnostics/events.

    Tier-A cues do not publish place receipts. Only committed moves (or encounter
    side effects) land on diagnostics.
    """
    from engine.presence.travel import append_occupancy_turn_events

    if not isinstance(result, dict):
        return
    early = result.get("early_departed")
    if early:
        tc.diagnostics["encounter_departed"] = early
    if result.get("early_departed_error"):
        tc.diagnostics["encounter_departed"] = {"error": result["early_departed_error"]}
    if result.get("tier_a_error"):
        tc.diagnostics["travel_error"] = {"error": result["tier_a_error"]}

    loc_info = result.get("loc_info")
    if isinstance(loc_info, dict) and loc_info.get("label"):
        # Cue-only loc_info is ignored inside apply_location_move_to_turn.
        apply_location_move_to_turn(
            tc,
            loc_info,
            system_location_event=system_location_event,
        )
    elif result.get("encounter"):
        tc.diagnostics["encounter"] = result["encounter"]

    if result.get("encounter") and not tc.diagnostics.get("encounter"):
        tc.diagnostics["encounter"] = result["encounter"]
    enc_only = result.get("encounter_only_finalize")
    if enc_only and not (loc_info or {}).get("label"):
        append_occupancy_turn_events(tc.turn_events, enc_only)
