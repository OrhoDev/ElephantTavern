"""Combat/post-sync travel + occupancy cycle (single entry for tier-A moves)."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

logger = logging.getLogger("engine.presence.preflight")


def apply_tier_a_location_move(
    context: Optional[dict],
    *,
    user_input: str = "",
    run_encounter: bool = True,
    tier_a_source: str = "regex_tier_a",
    durable: bool = True,
) -> Optional[Dict[str, Any]]:
    """Cue player-line travel for SITE MOVE without committing ``scene``.

    Place authority is narrator ``<scene_update>`` (or ``/location`` / god). Occupancy
    runs after that commit via ``apply_scene_side_effects``, not here.
    ``run_encounter`` / ``durable`` are kept for call-site compatibility; they no
    longer pre-commit HUD place before narration.
    """
    del run_encounter, durable, tier_a_source
    from engine.location.travel import cue_player_site_relocation

    info = cue_player_site_relocation(context, user_input=user_input)
    if not info or not isinstance(context, dict):
        return info
    return info


def apply_explicit_move_with_occupancy(
    context: Optional[dict],
    *,
    user_input: str = "",
    narration: str = "",
    source: str = "post_sync_explicit",
) -> Optional[Dict[str, Any]]:
    """Extract travel from prose/input, commit scene, run occupancy."""
    from engine.location import apply_explicit_location_move
    from engine.presence.boundary import apply_scene_side_effects

    info = apply_explicit_location_move(
        context,
        user_input=user_input,
        narration=narration,
    )
    if not info or not isinstance(context, dict):
        return info
    fin = apply_scene_side_effects(context, source=source, move_info=info)
    out = dict(info)
    if fin is not None:
        out["finalize"] = fin
    try:
        from engine.presence.narrator_cast import attach_roster_named_in_turn

        attached = attach_roster_named_in_turn(
            context,
            str(user_input or ""),
            evidence="player_named_on_travel",
        )
        if attached.get("spawned") or attached.get("dropped") or attached.get("already"):
            out["named_cast"] = attached
    except Exception:
        pass
    return out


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
    """Drop inject locals, tier-A commit, optional encounter when scene did not move."""
    from engine.presence import drop_locals_before_site_transfer, try_schedule_encounter

    out: Dict[str, Any] = {}
    if early_drop_locals:
        try:
            departed = drop_locals_before_site_transfer(
                context, user_input=user_input, narration=narration
            )
            if departed:
                out["early_departed"] = departed
        except Exception as ex:
            out["early_departed_error"] = str(ex)

    loc_info: Optional[Dict[str, Any]] = None
    if run_tier_a:
        try:
            loc_info = apply_tier_a_location_move(
                context,
                user_input=user_input,
                tier_a_source=tier_a_source,
                durable=durable_tier_a,
            )
            if loc_info:
                out["loc_info"] = loc_info
                fin = loc_info.get("finalize") or {}
                out["finalize"] = fin
                out["encounter"] = fin.get("encounter")
        except Exception as ex:
            out["tier_a_error"] = str(ex)

    if encounter_if_no_move and not (out.get("loc_info") or {}).get("label"):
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
    diagnostics_key: Optional[str] = "explicit_location_move",
    system_location_event: bool = False,
) -> None:
    """Apply move_info (+ optional finalize) to turn diagnostics and system events."""
    from engine.presence.travel import append_occupancy_turn_events

    if not isinstance(move_info, dict):
        return
    if move_info.get("skipped") and diagnostics_key:
        tc.diagnostics[diagnostics_key] = move_info
        return
    if not move_info.get("label"):
        return
    if diagnostics_key:
        tc.diagnostics[diagnostics_key] = move_info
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
    """Merge ``run_travel_occupancy_cycle`` output onto turn context diagnostics/events."""
    from engine.presence.travel import append_occupancy_turn_events

    if not isinstance(result, dict):
        return
    early = result.get("early_departed")
    if early:
        tc.diagnostics["encounter_departed"] = early
    if result.get("early_departed_error"):
        tc.diagnostics["encounter_departed"] = {"error": result["early_departed_error"]}
    if result.get("tier_a_error"):
        tc.diagnostics["explicit_location_move"] = {"error": result["tier_a_error"]}

    loc_info = result.get("loc_info")
    if isinstance(loc_info, dict) and loc_info.get("label"):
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
