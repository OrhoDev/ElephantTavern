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
    *,
    diagnostics: Optional[dict] = None,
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

    info = commit_scene_with_side_effects(
        context,
        label,
        source=src,
        diagnostics=diagnostics,
    )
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


def ensure_scene_commit_after_analyst(
    context: Optional[dict],
    *,
    user_input: str = "",
    narration: str = "",
    extractions: Any = None,
    diagnostics: Optional[dict] = None,
    allow_travel_regex: bool = False,
) -> Optional[Dict[str, Any]]:
    """Gap-fill scene commit after analyst when ESE follow did not already move.

    Never stamps ``_explicit_location_move_turn`` alone — only real
    ``commit_scene_with_side_effects`` (via resolve apply) marks the turn.
    """
    if not isinstance(context, dict):
        return None
    if scene_committed_this_turn(context):
        out = {"skipped": True, "reason": "scene_already_committed"}
        if isinstance(diagnostics, dict):
            diagnostics["location_resolve"] = {
                "proposals": [],
                "winner": None,
                "skipped_commit": {"reason": "scene_already_committed"},
                "applied": out,
            }
        return out
    analyst_loc = player_location_label_from_extractions(
        context,
        extractions,
        committed_only=True,
    )
    resolved = resolve_turn_scene_move(
        context,
        user_input=str(user_input or ""),
        narration=str(narration or ""),
        analyst_player_label=analyst_loc,
        allow_travel_regex=allow_travel_regex,
    )
    move = apply_resolved_turn_scene_move(
        context,
        resolved,
        diagnostics=diagnostics,
    )
    if isinstance(diagnostics, dict):
        # Audit only — place receipt lives on scene_move via commit.
        diagnostics["location_resolve"] = (
            {**resolved, "applied": move} if move else resolved
        )
    return move


def close_pending_soft_travel_on_request_path(
    context: Optional[dict],
    *,
    user_input: str = "",
    narration: str = "",
    diagnostics: Optional[dict] = None,
) -> Dict[str, Any]:
    """Commit a named soft cue on the HTTP request path when narrator omitted the tag.

    Used while the analyst is deferred so HUD / cast / ``scene_move`` do not lag
    a background hop behind arrival prose. No-op when the narrator already
    committed, when no soft cue is pending, or when the live scene already
    matches the cue.
    """
    out: Dict[str, Any] = {
        "scene_move": None,
        "soft_travel_finalize": None,
        "path": "noop",
    }
    if not isinstance(context, dict):
        return out
    soft = str(context.get("_soft_travel_label") or "").strip()
    if not soft:
        return out
    if scene_committed_this_turn(context):
        return out
    if same_location_label(context.get("scene"), soft):
        return out
    return resolve_scene_after_analyst(
        context,
        user_input=str(user_input or ""),
        narration=str(narration or ""),
        extractions=[],
        diagnostics=diagnostics,
    )


def resolve_scene_after_analyst(
    context: Optional[dict],
    *,
    user_input: str = "",
    narration: str = "",
    extractions: Any = None,
    diagnostics: Optional[dict] = None,
    analyst_failed: bool = False,
    allow_travel_regex: bool = False,
) -> Dict[str, Any]:
    """Single post-analyst scene/travel tail for sync and deferred workers.

    Decision tree (identical for both call sites):

    1. Committed ``location.current`` extraction → drop soft label, ensure scene.
    2. Otherwise try ``finalize_soft_travel_as_durable`` (pending soft HUD travel).
    3. If soft finalize did nothing and the scene is still uncommitted → ensure scene.

    ``analyst_failed`` is retained for callers/diagnostics; soft-then-ensure is the
    same whether the analyst errored or merely omitted a location extract.
    """
    del analyst_failed  # same soft-then-ensure path either way; kept for API clarity
    from engine.location.travel import (
        attach_scene_move_diagnostics,
        extractions_committed_location,
        finalize_soft_travel_as_durable,
    )

    out: Dict[str, Any] = {
        "scene_move": None,
        "soft_travel_finalize": None,
        "path": "noop",
    }
    if not isinstance(context, dict):
        return out
    diag = diagnostics if isinstance(diagnostics, dict) else None

    def _ensure() -> Optional[Dict[str, Any]]:
        move = ensure_scene_commit_after_analyst(
            context,
            user_input=str(user_input or ""),
            narration=str(narration or ""),
            extractions=extractions,
            diagnostics=diag,
            allow_travel_regex=allow_travel_regex,
        )
        # ESE follow may have committed without diagnostics; mirror receipt.
        attach_scene_move_diagnostics(context, diag)
        return move

    if extractions_committed_location(extractions):
        # ESE may already have followed; if not, resolve+apply — never stamp-only.
        context.pop("_soft_travel_label", None)
        move = _ensure()
        out["scene_move"] = move
        out["path"] = "committed_location"
        return out

    soft_fin = finalize_soft_travel_as_durable(context, diagnostics=diag)
    if soft_fin:
        soft_meta = {
            "label": soft_fin.get("label"),
            "source": "soft_travel_finalize",
            "stamp_only": True,
        }
        if diag is not None:
            diag["soft_travel_finalize"] = soft_meta
        out["soft_travel_finalize"] = soft_meta
        out["path"] = "soft_travel_finalize"
        return out

    # Narrator omitted <scene_update> for a named soft cue: commit + occupancy
    # so authored locals (and player-named cast) still arrive this beat.
    soft = str(context.get("_soft_travel_label") or "").strip()
    if (
        soft
        and not scene_committed_this_turn(context)
        and not same_location_label(context.get("scene"), soft)
    ):
        from engine.presence.boundary import commit_scene_with_side_effects

        move = commit_scene_with_side_effects(
            context,
            soft,
            source="soft_travel_commit",
            diagnostics=diag,
        )
        if move and not move.get("skipped"):
            context.pop("_soft_travel_label", None)
            context.pop("_pending_site_cue", None)
            out["scene_move"] = move
            out["path"] = "soft_travel_commit"
            return out

    if not scene_committed_this_turn(context):
        move = _ensure()
        out["scene_move"] = move
        out["path"] = "ensure_scene"
    return out


def sync_turn_scene_from_resolve(
    tc: Any,
    *,
    analyst_player_label: str = "",
    include_safety_net: bool = False,
    allow_travel_regex: bool = False,
    system_location_event: bool = True,
) -> Optional[Dict[str, Any]]:
    """Test/tooling wrapper around ``ensure_scene_commit_after_analyst``.

    ``include_safety_net`` is ignored (safety net is retired).
    """
    del include_safety_net
    ctx = getattr(tc, "context", None)
    if not isinstance(ctx, dict):
        return None
    user_input = str(getattr(tc, "user_input", "") or "")
    narration = str(getattr(tc, "final_output", "") or getattr(tc, "narration", "") or "")
    diag = getattr(tc, "diagnostics", None)
    if not isinstance(diag, dict):
        diag = {}
        try:
            tc.diagnostics = diag
        except Exception:
            pass

    extractions = None
    if analyst_player_label:
        # Reconstruct a minimal committed extraction so ensure_scene can resolve.
        extractions = [
            {
                "type": "attribute",
                "attribute": "location.current",
                "new_value": analyst_player_label,
                "committed": True,
                "entity": str(
                    (ctx.get("user_character") or ctx.get("persona_id") or "")
                ).strip()
                or "player",
            }
        ]
    move = ensure_scene_commit_after_analyst(
        ctx,
        user_input=user_input,
        narration=narration,
        extractions=extractions,
        diagnostics=diag,
        allow_travel_regex=allow_travel_regex,
    )
    if move and not move.get("skipped") and system_location_event:
        from engine.presence.preflight import apply_location_move_to_turn

        apply_location_move_to_turn(
            tc,
            move,
            system_location_event=True,
        )
    return move
