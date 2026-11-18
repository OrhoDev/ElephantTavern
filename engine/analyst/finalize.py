"""Shared post-analyst simulation effects for sync and deferred paths."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def apply_dm_sandbox_analyst_tail(
    context: Dict[str, Any],
    extractions: Optional[List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """Promote sandbox lore and mint locations from scene / location.current."""
    from engine.dm_sandbox import maybe_mint_sandbox_location, maybe_promote_sandbox_lore

    rows = list(extractions or [])
    out = maybe_promote_sandbox_lore(context, rows)
    scene_label = str(context.get("scene") or "").strip()
    if scene_label:
        maybe_mint_sandbox_location(context, scene_label)
    for ext in rows:
        if not isinstance(ext, dict) or not ext.get("committed"):
            continue
        if str(ext.get("attribute") or "") == "location.current":
            maybe_mint_sandbox_location(context, str(ext.get("new_value") or ""))
    return out if isinstance(out, dict) else {"promoted": 0}


def finalize_analyst_effects(
    context: Dict[str, Any],
    analyst_out: Dict[str, Any],
    *,
    user_input: str = "",
    narration: str = "",
    is_combat_move: bool = False,
    diagnostics: Optional[Dict[str, Any]] = None,
    sync_clock: bool = True,
) -> Dict[str, Any]:
    """Vitals merge, combat sync, scene resolve, optional world-clock sync.

    Mutates ``context``, ``analyst_out``, and ``diagnostics`` (defaults to
    ``analyst_out``). Roster merge and GAME_SESSION identity stay with callers.
    """
    from engine.analyst.pipeline import analyst_commit_failed
    from engine.location import resolve_scene_after_analyst
    from engine.pipeline.dpr import sync_combat_active_after_analyst

    diag = diagnostics if isinstance(diagnostics, dict) else analyst_out
    if not isinstance(analyst_out, dict):
        analyst_out = {}

    vitals_map: Dict[str, set] = {}
    for ent, kinds in (context.get("_turn_vitals_committed") or {}).items():
        vitals_map[str(ent).strip().lower()] = set(kinds)
    for ent, kinds in (analyst_out.get("vitals_applied") or {}).items():
        vitals_map.setdefault(str(ent).strip().lower(), set()).update(kinds)
    vitals_applied = {k: sorted(v) for k, v in vitals_map.items()}
    analyst_out["vitals_applied"] = vitals_applied
    diag["vitals_applied"] = vitals_applied

    committed = [e for e in (analyst_out.get("extractions") or []) if isinstance(e, dict) and e.get("committed")]
    sync_combat_active_after_analyst(
        context,
        committed,
        user_input=str(user_input or ""),
        narration=str(narration or ""),
        is_combat_move=bool(is_combat_move),
    )

    scene_tail = resolve_scene_after_analyst(
        context,
        user_input=str(user_input or ""),
        narration=str(narration or ""),
        extractions=analyst_out.get("extractions"),
        diagnostics=diag,
        analyst_failed=analyst_commit_failed(analyst_out),
    )
    if not isinstance(scene_tail, dict):
        scene_tail = {"scene_move": None, "soft_travel_finalize": None}

    if sync_clock:
        try:
            from engine.memory_store import sync_world_clock_from_chrono

            sync_world_clock_from_chrono(context)
        except Exception as ex:
            diag["world_clock_sync_post_analyst"] = {"error": str(ex)}

    return {
        "scene_move": scene_tail.get("scene_move"),
        "soft_travel_finalize": scene_tail.get("soft_travel_finalize") or diag.get("soft_travel_finalize"),
        "vitals_applied": vitals_applied,
        "path": scene_tail.get("path"),
    }
