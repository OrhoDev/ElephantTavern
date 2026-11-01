"""Apply macro scene updates from narrator output (JSON field or scene_update tag)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

_SCENE_TAG_RE = re.compile(
    r"<\s*scene_update\b[^>]*>(.*?)</\s*scene_update\s*>",
    re.DOTALL | re.IGNORECASE,
)


def scene_label_from_narration_document(doc: Optional[dict]) -> str:
    if not isinstance(doc, dict):
        return ""
    raw = doc.get("scene_update")
    if raw is None:
        raw = doc.get("scene")
    label = str(raw or "").strip()
    if label.lower() == "none":
        return ""
    return label


def scene_label_from_raw_response(raw: str) -> str:
    m = _SCENE_TAG_RE.search(str(raw or ""))
    if not m:
        return ""
    label = m.group(1).strip()
    if label.lower() == "none":
        return ""
    return label


def _player_line_established_place(context: dict, label: str) -> bool:
    """True when this turn's player line, not the reply, names the destination."""
    from engine.location.travel import same_location_label, turn_establishes_place

    user = str((context or {}).get("_turn_user_input") or "")
    established = turn_establishes_place(user, context)
    return bool(established and same_location_label(established, label))


def apply_narrator_scene_update(
    context: dict,
    *,
    label: str,
    turn_events: Optional[List[Dict[str, Any]]] = None,
    diagnostics: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    from engine.session_locks import is_location_locked

    if not isinstance(context, dict):
        return None
    if is_location_locked(context):
        info = {"skipped": True, "reason": "location_locked", "source": "narrator"}
        if isinstance(diagnostics, dict):
            diagnostics["narrator_scene_update"] = info
        return info
    new_scene = str(label or "").strip()
    if not new_scene:
        return None
    if not _player_line_established_place(context, new_scene):
        info = {
            "skipped": True,
            "reason": "player_did_not_travel",
            "label": new_scene,
            "source": "narrator",
        }
        if isinstance(diagnostics, dict):
            diagnostics["narrator_scene_update"] = info
        return info

    from engine.dm_sandbox import is_character_dm_session

    if is_character_dm_session(context):
        try:
            from engine.dm_sandbox import maybe_mint_sandbox_location

            maybe_mint_sandbox_location(context, new_scene)
        except Exception:
            pass

    from engine.location import build_location_index, resolve_location_node
    from engine.location.travel import commit_scene_move
    from engine.presence.boundary import apply_scene_side_effects

    sm = context.get("state_manager")
    index = build_location_index(getattr(sm, "locations", None) or [])
    target = new_scene
    if index:
        node = resolve_location_node(new_scene, index)
        if not node:
            info = {
                "skipped": True,
                "reason": "unknown_location",
                "label": new_scene,
                "source": "narrator",
            }
            if isinstance(diagnostics, dict):
                diagnostics["narrator_scene_update"] = info
            return info
        target = str(node.get("name") or node.get("id") or new_scene).strip()

    info = commit_scene_move(context, target)
    if not info:
        if str(context.get("scene") or "").strip().lower() == target.lower():
            if turn_events is not None:
                turn_events.append({"type": "system", "text": f"SCENE SHIFT: {target}"})
        return None
    apply_scene_side_effects(context, source="narrator_scene_update", move_info=info)
    canonical = str(info.get("label") or target).strip()
    if turn_events is not None:
        turn_events.append({"type": "system", "text": f"SCENE SHIFT: {canonical}"})
    out = {"source": "narrator", "label": canonical, **info}
    if isinstance(diagnostics, dict):
        diagnostics["narrator_scene_update"] = out
    return out


def resolve_and_apply_narrator_scene(
    context: dict,
    *,
    narration_document: Optional[dict] = None,
    raw_response: str = "",
    turn_events: Optional[List[Dict[str, Any]]] = None,
    diagnostics: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    label = scene_label_from_narration_document(narration_document)
    if not label:
        label = scene_label_from_raw_response(raw_response)
    if not label:
        return None
    return apply_narrator_scene_update(
        context,
        label=label,
        turn_events=turn_events,
        diagnostics=diagnostics,
    )
