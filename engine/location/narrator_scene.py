"""Apply macro scene updates from narrator output (JSON field or scene_update tag)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# Set after a narrator reply. False means that reply committed no place tag,
# so the next <now> can say the place did not move. Absent on the first beat.
NARRATOR_PLACE_COMMITTED_LAST_BEAT = "_narrator_place_committed_last_beat"


def remember_narrator_place_commit(context: dict, diagnostics: Optional[dict]) -> None:
    """Record whether this narrator reply committed a place tag."""
    if not isinstance(context, dict):
        return
    info = diagnostics.get("narrator_scene_update") if isinstance(diagnostics, dict) else None
    committed = (
        isinstance(info, dict)
        and bool(str(info.get("label") or "").strip())
        and not info.get("skipped")
    )
    context[NARRATOR_PLACE_COMMITTED_LAST_BEAT] = committed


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
        # Bare "alley" is a site you can occupy. "On the way" phrases stay waypoints.
        from engine.location.tree import loose_location_key

        bare = loose_location_key(re.sub(r"(?i)^(?:the|a|an)\s+", "", str(label or "").strip()))
        if not (bare == "alley" and _is_new_site_label(label)):
            return "waypoint_or_fixture"
    if _is_interior_room(label) and not _is_new_site_label(label):
        # A kitchen or bedroom commits. A closet that is not a habitable room stays refused.
        if not _is_habitable_room(label):
            return "interior"
    if not _label_is_acceptable_destination(label, context):
        return "unacceptable_place"

    # The narrator tag is the place. Waypoints, fixtures, and unacceptable
    # labels are refused above. A habitable room does not need a player-line cue.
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
    from engine.location.travel import (
        authored_or_current_for_minor,
        commit_scene_move,
        publish_scene_move,
        reuse_generic_site,
    )
    from engine.presence.boundary import apply_scene_side_effects

    sm = context.get("state_manager")
    index = build_location_index(getattr(sm, "locations", None) or [])
    folded = authored_or_current_for_minor(new_scene, context)
    if folded:
        new_scene = folded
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
                # An earlier occupancy drop already named the locals. A later
                # cast drop must not replace that list with only the companions.
                names: list = []
                prior = diagnostics.get("encounter_departed")
                if isinstance(prior, list):
                    names.extend(
                        str(n).strip() for n in prior if str(n or "").strip()
                    )
                for group in (
                    fin.get("departed") or [],
                    fin.get("cast_left_behind") or [],
                ):
                    for n in group:
                        shown = str(n or "").strip()
                        if shown and shown not in names:
                            names.append(shown)
                if names:
                    diagnostics["encounter_departed"] = names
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
    context.pop("_soft_travel_label", None)
    context.pop("_exterior_leave_cued", None)
    context.pop("_narrator_site_move_cued", None)
    canonical = str(info.get("label") or target).strip()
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

    stashed = False
    omitted = False
    if isinstance(context, dict) and label and names:
        from engine.presence.commit import NARRATOR_TRAVEL_COMPANY

        # An explicit <present> list is the only company for this move.
        context[NARRATOR_TRAVEL_COMPANY] = list(names)
        stashed = True
    elif isinstance(context, dict) and label:
        from engine.presence.commit import NARRATOR_OMITTED_PRESENT

        # No tags: the people already with the player stay. That is not a split.
        context[NARRATOR_OMITTED_PRESENT] = True
        from engine.narration_panels.tagged_prose import (
            roster_speakers_after_scene_update,
        )
        from engine.presence.commit import NARRATOR_SPEECH_KEEPS

        speakers = roster_speakers_after_scene_update(
            raw_response, context.get("characters") or []
        )
        if speakers:
            context[NARRATOR_SPEECH_KEEPS] = speakers
        omitted = True
    try:
        return _resolve_and_apply_narrator_scene(
            context,
            label=label,
            names=names,
            narration_document=narration_document,
            raw_response=raw_response,
            turn_events=turn_events,
            diagnostics=diagnostics,
        )
    finally:
        if isinstance(context, dict) and (stashed or omitted):
            from engine.presence.commit import (
                NARRATOR_OMITTED_PRESENT,
                NARRATOR_SPEECH_KEEPS,
                NARRATOR_TRAVEL_COMPANY,
            )

            context.pop(NARRATOR_TRAVEL_COMPANY, None)
            context.pop(NARRATOR_OMITTED_PRESENT, None)
            context.pop(NARRATOR_SPEECH_KEEPS, None)
        remember_narrator_place_commit(context, diagnostics)


def _resolve_and_apply_narrator_scene(
    context: dict,
    *,
    label: str,
    names: List[str],
    narration_document: Optional[dict] = None,
    raw_response: str = "",
    turn_events: Optional[List[Dict[str, Any]]] = None,
    diagnostics: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    del narration_document, raw_response
    scene_out = None
    if label:
        scene_out = apply_narrator_scene_update(
            context,
            label=label,
            turn_events=turn_events,
            diagnostics=diagnostics,
        )

    place_ok = not (isinstance(scene_out, dict) and scene_out.get("skipped"))
    # No <present> tags: the company already with the player stays, including
    # on a real site change. Tags while the place stays are who remains. Tags
    # on a real move are who came, and anyone left off that list stays behind.
    place_committed = False
    if (
        isinstance(scene_out, dict)
        and not scene_out.get("skipped")
        and bool(scene_out.get("label"))
    ):
        prev = str(scene_out.get("previous") or "").strip()
        new = str(scene_out.get("label") or "").strip()
        place_committed = bool(new) and (
            not prev or prev.lower() != new.lower()
        )
    cast_out: Dict[str, Any] = {
        "spawned": [],
        "dropped": [],
        "already": [],
        "left": [],
    }
    if isinstance(context, dict) and place_ok and names:
        from engine.presence.narrator_cast import (
            apply_narrator_present,
            apply_narrator_remain,
        )

        if place_committed:
            cast_out = apply_narrator_present(
                context, names, departed_site=prev
            )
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
