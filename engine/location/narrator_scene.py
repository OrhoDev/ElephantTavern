"""Apply macro scene updates from narrator output (JSON field or scene_update tag)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

_SCENE_TAG_RE = re.compile(
    r"<\s*scene_update\b[^>]*>(.*?)</\s*scene_update\s*>",
    re.DOTALL | re.IGNORECASE,
)
_PRESENT_TAG_RE = re.compile(
    r"<\s*present\b[^>]*>(.*?)</\s*present\s*>",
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
    text = str(raw or "")
    m = _SCENE_TAG_RE.search(text)
    if m:
        label = " ".join(m.group(1).split())
        if label.lower() == "none":
            return ""
        return label
    # Structured JSON fallback when a stub/model returns a document blob.
    stripped = text.strip()
    if stripped.startswith("{") and "scene_update" in stripped:
        try:
            import json

            doc = json.loads(stripped)
        except Exception:
            return ""
        return scene_label_from_narration_document(doc if isinstance(doc, dict) else None)
    return ""


def present_names_from_narration_document(doc: Optional[dict]) -> List[str]:
    if not isinstance(doc, dict):
        return []
    raw = doc.get("present")
    parts: List[str] = []
    if isinstance(raw, str):
        parts = [piece.strip() for piece in raw.split(",")]
    elif isinstance(raw, list):
        parts = [str(piece or "").strip() for piece in raw]
    return [name for name in parts if name and name.lower() != "none"]


def present_names_from_raw_response(raw: str) -> List[str]:
    names: List[str] = []
    for match in _PRESENT_TAG_RE.finditer(str(raw or "")):
        name = " ".join(match.group(1).split())
        if name and name.lower() != "none":
            names.append(name)
    return names


def _refuse_narrator_place(label: str, context: dict) -> str:
    """Empty when the label may commit. Otherwise a skip reason."""
    from engine.location.session import (
        _is_habitable_room,
        _is_interior_room,
        _is_new_site_label,
        _is_transit_landmark,
        _label_is_acceptable_destination,
        location_is_fixture_or_threshold,
    )

    if location_is_fixture_or_threshold(label) or _is_transit_landmark(label):
        return "waypoint_or_fixture"
    if _is_interior_room(label) and not _is_new_site_label(label):
        # Habitable rooms follow a player cue (kitchen/bedroom HUD); fixtures stay refused.
        cued = (
            context.get("_narrator_site_move_cued") is True
            or bool(str(context.get("_pending_site_cue") or "").strip())
            or bool(str(context.get("_soft_travel_label") or "").strip())
        )
        if not (_is_habitable_room(label) and cued):
            return "interior"
    if not _label_is_acceptable_destination(label, context):
        return "unacceptable_place"

    # Narrator may infer a macro move from the beat and emit <scene_update>.
    # Travel extract / SITE MOVE cues are a last-defense prompt hammer, not a
    # commit gate. Still refuse waypoints, fixtures, and unacceptable labels
    # above. Habitable interiors stay cue-gated (see earlier).
    return ""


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

    refused = _refuse_narrator_place(new_scene, context)
    if refused:
        info = {
            "skipped": True,
            "reason": refused,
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
    from engine.location.travel import commit_scene_move, publish_scene_move, reuse_generic_site
    from engine.presence.boundary import apply_scene_side_effects

    sm = context.get("state_manager")
    index = build_location_index(getattr(sm, "locations", None) or [])
    reused = reuse_generic_site(new_scene, context)
    target = reused or new_scene
    if index and not reused:
        node = resolve_location_node(new_scene, index)
        if node:
            target = str(node.get("name") or node.get("id") or new_scene).strip()

    info = commit_scene_move(
        context,
        target,
        source="narrator",
        diagnostics=diagnostics,
    )
    if not info:
        current = str(context.get("scene") or "").strip()
        if current and current.lower() == str(target).strip().lower():
            info = {"label": current, "previous": current, "reused": bool(reused)}
        else:
            info = {
                "skipped": True,
                "reason": "unacceptable_place",
                "label": new_scene,
                "source": "narrator",
            }
            if isinstance(diagnostics, dict):
                # Skip is audit-only; place receipt is scene_move only.
                diagnostics["narrator_scene_update"] = {
                    "skipped": True,
                    "reason": info["reason"],
                    "label": new_scene,
                    "source": "narrator",
                }
            return info
    else:
        fin = apply_scene_side_effects(
            context, source="narrator", move_info=info
        )
        if isinstance(fin, dict):
            info = dict(info)
            info["finalize"] = fin
            if isinstance(diagnostics, dict):
                departed = fin.get("departed") or fin.get("cast_left_behind") or []
                if departed:
                    diagnostics["encounter_departed"] = list(departed)
                enc = fin.get("encounter")
                if isinstance(enc, dict):
                    diagnostics["encounter"] = enc
            if turn_events is not None:
                try:
                    from engine.presence.travel import append_occupancy_turn_events

                    append_occupancy_turn_events(turn_events, fin)
                except Exception:
                    pass
    context.pop("_pending_site_cue", None)
    context.pop("_vague_site_move_cued", None)
    # Soft label may finalize player stamp post-analyst; keep if it matches commit.
    soft = str(context.get("_soft_travel_label") or "").strip()
    canonical = str(info.get("label") or target).strip()
    if soft and soft.lower() != canonical.lower():
        context["_soft_travel_label"] = canonical
    if turn_events is not None and str(info.get("previous") or "") != canonical:
        turn_events.append({"type": "system", "text": f"SCENE SHIFT: {canonical}"})
    out = {"source": "narrator", "label": canonical, **info}
    if reused:
        out["reused"] = True
        out["proposed"] = new_scene
    if isinstance(diagnostics, dict):
        if not out.get("skipped"):
            # Re-publish so finalize / reused land on the single place receipt.
            publish_scene_move(context, out, diagnostics=diagnostics)
            diagnostics["narrator_scene_update"] = {
                "label": canonical,
                "source": "narrator",
            }
        else:
            diagnostics["narrator_scene_update"] = {
                "skipped": True,
                "reason": str(out.get("reason") or ""),
                "label": new_scene,
                "source": "narrator",
            }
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
    names = present_names_from_narration_document(narration_document)
    if not names:
        names = present_names_from_raw_response(raw_response)

    scene_out = None
    if label:
        scene_out = apply_narrator_scene_update(
            context,
            label=label,
            turn_events=turn_events,
            diagnostics=diagnostics,
        )

    place_ok = not (isinstance(scene_out, dict) and scene_out.get("skipped"))
    # Same-site <scene_update> reaffirm is not a place move. Remain (exclusive
    # stay set) applies only on party split; a plain reaffirm must not wipe
    # companions the narrator omitted from <present>.
    place_committed = False
    same_site_reaffirm = False
    if (
        isinstance(scene_out, dict)
        and not scene_out.get("skipped")
        and bool(scene_out.get("label"))
    ):
        prev = str(scene_out.get("previous") or "").strip()
        new = str(scene_out.get("label") or "").strip()
        if new and prev and prev.lower() == new.lower():
            same_site_reaffirm = True
        place_committed = bool(new) and (
            not prev or prev.lower() != new.lower()
        )
    cast_out: Dict[str, Any] = {
        "spawned": [],
        "dropped": [],
        "already": [],
        "left": [],
    }
    if isinstance(context, dict) and place_ok:
        from engine.presence.narrator_cast import (
            apply_narrator_present,
            apply_narrator_remain,
            party_split_signaled,
            remain_names_from_player_split,
            roster_names_marked_leaving,
            roster_names_mentioned_in_text,
        )
        from engine.presence.roster import resolve_world_entity_key

        user_line = str(
            context.get("_turn_user_input") or context.get("user_input") or ""
        )
        split_remain = None
        if place_committed:
            for named in roster_names_mentioned_in_text(context, user_line):
                if named not in names:
                    names.append(named)
        else:
            # Player leave language wins over a narrator remain list that
            # still includes the leaver (common same-site reaffirm miss).
            if party_split_signaled(user_line):
                leavers = roster_names_marked_leaving(context, user_line)
                if leavers:
                    leave_keys = {
                        (resolve_world_entity_key(n, context) or n).lower()
                        for n in leavers
                    }
                    names = [
                        n
                        for n in names
                        if (resolve_world_entity_key(n, context) or n).lower()
                        not in leave_keys
                    ]
                    if not names:
                        split_remain = remain_names_from_player_split(
                            context, user_line
                        )
                        if split_remain is not None:
                            names = list(split_remain)
            if not names:
                # Narrator forgot remain tags: still honor explicit leave language.
                split_remain = remain_names_from_player_split(context, user_line)
                if split_remain is not None:
                    names = list(split_remain)
        apply_cast = bool(names) or (not place_committed and split_remain is not None)
        if apply_cast:
            # Place commit: additive join. Party split / inferred leave: remain.
            # Same-site reaffirm without split: additive (omit ≠ despawn).
            use_remain = not place_committed and (
                party_split_signaled(user_line)
                or split_remain is not None
                or not same_site_reaffirm
            )
            if place_committed or not use_remain:
                cast_out = apply_narrator_present(context, names)
            else:
                cast_out = apply_narrator_remain(context, names)
            if isinstance(diagnostics, dict):
                diagnostics["narrator_present"] = cast_out
            if turn_events is not None:
                for spawned in cast_out.get("spawned") or []:
                    turn_events.append({"type": "system", "text": f"Present: {spawned}."})
                for left in cast_out.get("left") or []:
                    turn_events.append({"type": "system", "text": f"Left: {left}."})
    elif names and isinstance(diagnostics, dict):
        diagnostics["narrator_present"] = {
            "spawned": [],
            "dropped": [{"name": name, "flag": "place_refused"} for name in names],
            "already": [],
            "left": [],
        }

    if scene_out is None and not names:
        return None
    return {"scene": scene_out, "present": cast_out}
