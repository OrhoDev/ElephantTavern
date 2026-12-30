"""Apply macro scene updates from narrator output (JSON field or scene_update tag)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# Set after a narrator reply. False means that reply committed no place tag,
# so the next <now> can say the place did not move. Absent on the first beat.
NARRATOR_PLACE_COMMITTED_LAST_BEAT = "_narrator_place_committed_last_beat"


def remember_narrator_place_commit(context: dict, diagnostics: Optional[dict]) -> None:
    """Record whether this narrator reply moved the place.

    A tag that only repeats the place already open is not a move. The next
    ``<now>`` can then say the previous beat did not move the place.
    """
    if not isinstance(context, dict):
        return
    info = diagnostics.get("narrator_scene_update") if isinstance(diagnostics, dict) else None
    label = ""
    previous = ""
    skipped = False
    if isinstance(info, dict):
        label = str(info.get("label") or "").strip()
        previous = str(info.get("previous") or "").strip()
        skipped = bool(info.get("skipped"))
    committed = bool(label) and not skipped
    if committed and previous:
        from engine.location import location_index_from_context, same_site

        if same_site(previous, label, location_index_from_context(context)):
            committed = False
    context[NARRATOR_PLACE_COMMITTED_LAST_BEAT] = committed


# A bare </> is the same close the speech tags use. The label cannot cross
# another tag, so a later speech close is not this tag's end.
_SCENE_TAG_RE = re.compile(
    r"<\s*scene_update\b[^>]*>([^<]*?)(?:</\s*scene_update\s*>|&?</\s*>)",
    re.DOTALL | re.IGNORECASE,
)
_PRESENT_TAG_RE = re.compile(
    r"<\s*present\b[^>]*>([^<]*?)(?:</\s*present\s*>|&?</\s*>)",
    re.DOTALL | re.IGNORECASE,
)
_UNCLOSED_SCENE_LINE_RE = re.compile(
    r"<\s*scene_update\b[^>]*>\s*([^<]{1,80})\s*$",
    re.IGNORECASE,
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
    # The contract puts the place tag on the first line. An unclosed tag there
    # is still that place. A sentence with a period is prose, not a label.
    first = text.lstrip().splitlines()[0] if text.strip() else ""
    open_line = _UNCLOSED_SCENE_LINE_RE.match(first)
    if open_line:
        label = " ".join(open_line.group(1).split())
        if label and label.lower() != "none" and "." not in label:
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


_PLACEHOLDER_PRESENT_NAMES = frozenset({
    "roster name",
    "exact roster name",
    "exact site name",
})


def _usable_present_name(name: str) -> bool:
    text = " ".join(str(name or "").split())
    if not text or text.lower() == "none":
        return False
    return text.lower() not in _PLACEHOLDER_PRESENT_NAMES


def present_names_from_narration_document(doc: Optional[dict]) -> List[str]:
    if not isinstance(doc, dict):
        return []
    raw = doc.get("present")
    parts: List[str] = []
    if isinstance(raw, str):
        parts = [piece.strip() for piece in raw.split(",")]
    elif isinstance(raw, list):
        parts = [str(piece or "").strip() for piece in raw]
    return [name for name in parts if _usable_present_name(name)]


def present_names_from_raw_response(raw: str) -> List[str]:
    names: List[str] = []
    for match in _PRESENT_TAG_RE.finditer(str(raw or "")):
        name = " ".join(match.group(1).split())
        if _usable_present_name(name):
            names.append(name)
    return names


def _companions_heard_after_the_move(context: Dict[str, Any], raw: str) -> List[str]:
    from engine.narration_panels.tagged_prose import roster_speakers_after_scene_update
    from engine.presence.occupancy import _left_behind_names, without_unasked_departed_locals

    speakers = roster_speakers_after_scene_update(raw, context.get("characters") or [])
    left = _left_behind_names(str(context.get("_turn_user_input") or ""), context)
    return [
        name for name in without_unasked_departed_locals(context, speakers) if name.lower() not in left
    ]


def narrator_says_nobody_came(doc: Optional[dict], raw: str) -> bool:
    """``<present>none</present>`` with no names. Leaving the tag out says nothing."""
    listed = doc.get("present") if isinstance(doc, dict) else None
    parts = listed.split(",") if isinstance(listed, str) else list(listed or [])
    parts += _PRESENT_TAG_RE.findall(str(raw or ""))
    said = {" ".join(str(part or "").split()).lower() for part in parts} - {""}
    return said == {"none"}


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

    from engine.dm_sandbox import is_character_dm_session

    if is_character_dm_session(context):
        # Talk may stay, nest a room, or move to a place already on the sandbox
        # catalog. Narrator tags cannot mint a new site — that is slash /location.
        from engine.location.session import _is_habitable_room, _is_interior_room
        from engine.location.tree import (
            location_index_from_context,
            loose_location_key,
            resolve_location_node,
            same_site,
        )

        current = str(context.get("scene") or "").strip()
        index = location_index_from_context(context)
        if current and (
            loose_location_key(label) == loose_location_key(current)
            or same_site(current, label, index)
        ):
            return ""
        if index and resolve_location_node(label, index):
            return ""
        if _is_interior_room(label) and _is_habitable_room(label):
            return ""
        return "character_dm_uncatalogued"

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
                "previous": str(out.get("previous") or "").strip(),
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


def _remember_bring_when_the_site_stayed(context: dict, scene_before: str) -> None:
    """A bring on a beat that did not change site waits for the next place tag."""
    if not isinstance(context, dict):
        return
    scene_now = str(context.get("scene") or "").strip()
    opened = str(scene_before or "").strip()
    if opened and scene_now:
        from engine.location import location_index_from_context, same_site

        if not same_site(opened, scene_now, location_index_from_context(context)):
            return
    from engine.presence.occupancy import remember_pending_brought

    remember_pending_brought(context)


def _label_leaves_the_open_site(context: dict, label: str) -> bool:
    """True when the place tag names a different site than the one in <now>."""
    if not isinstance(context, dict):
        return False
    current = str(context.get("scene") or "").strip()
    proposed = str(label or "").strip()
    if not current or not proposed:
        return False
    from engine.location import location_index_from_context, same_site

    return not same_site(
        proposed, current, location_index_from_context(context)
    )


def resolve_and_apply_narrator_scene(
    context: dict,
    *,
    narration_document: Optional[dict] = None,
    raw_response: str = "",
    turn_events: Optional[List[Dict[str, Any]]] = None,
    diagnostics: Optional[Dict[str, Any]] = None,
    spoke: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Apply where the reply takes place and who is in it. ``spoke`` are the people it gives lines to."""
    scene_before = ""
    if isinstance(context, dict):
        scene_before = str(context.get("scene") or "").strip()
    # The place tag that survives into the beat is the proposal. A later tag
    # for a different site, and everything after it, is not.
    from engine.narration_panels.tagged_prose import drop_later_conflicting_scene_tag

    raw_response, later_scene = drop_later_conflicting_scene_tag(
        str(raw_response or ""),
        context=context if isinstance(context, dict) else None,
    )
    if later_scene and isinstance(diagnostics, dict):
        diagnostics.setdefault("later_scene_tag_dropped", list(later_scene))
    label = scene_label_from_narration_document(narration_document)
    if not label:
        label = scene_label_from_raw_response(raw_response)
    names = present_names_from_narration_document(narration_document)
    if not names:
        names = present_names_from_raw_response(raw_response)

    stashed = False
    omitted = False
    alone = False
    moving = _label_leaves_the_open_site(context, label)
    if moving and names and isinstance(context, dict):
        from engine.presence.occupancy import without_unasked_departed_locals

        # A local of the place being left stays off the list unless the player
        # brought them, including a bring held from a beat that did not move.
        # Copying <now> into <present> does not bring them. The held bring does
        # not add a name the list left off.
        kept = without_unasked_departed_locals(context, names, going_to=label)
        if isinstance(diagnostics, dict) and kept != names:
            diagnostics["present_unasked_locals"] = [
                name for name in names if name not in kept
            ]
        # The list is final: a companion it leaves off stays behind. One without
        # anybody who can travel says nothing, like leaving the tags out.
        from engine.presence.roster import resolve_world_entity_key

        names = kept if any(resolve_world_entity_key(name, context) for name in kept) else []
    elif moving:
        alone = narrator_says_nobody_came(narration_document, raw_response)
    if moving and (names or alone) and isinstance(context, dict):
        # Someone who speaks once the player is there came along, listed or not.
        heard = _companions_heard_after_the_move(context, raw_response)
        names = names + [name for name in heard if name not in names]
    if isinstance(context, dict) and label and (names or alone):
        from engine.presence.commit import NARRATOR_TRAVEL_COMPANY

        # An explicit <present> list. Empty when the player went alone.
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
        if moving and speakers:
            from engine.presence.occupancy import without_unasked_departed_locals

            listed = list(speakers)
            speakers = without_unasked_departed_locals(context, speakers)
            if isinstance(diagnostics, dict) and speakers != listed:
                diagnostics["present_unasked_locals"] = [
                    name for name in listed if name not in speakers
                ]
        if speakers:
            context[NARRATOR_SPEECH_KEEPS] = speakers
        omitted = True
    try:
        out = _resolve_and_apply_narrator_scene(
            context,
            label=label,
            names=names,
            narration_document=narration_document,
            raw_response=raw_response,
            turn_events=turn_events,
            diagnostics=diagnostics,
        )
        if isinstance(context, dict) and spoke:
            _bring_in_who_speaks(context, spoke, turn_events, diagnostics)
        return out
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
        _remember_bring_when_the_site_stayed(context, scene_before)


def _bring_in_who_speaks(
    context: dict,
    spoke: List[str],
    turn_events: Optional[List[Dict[str, Any]]],
    diagnostics: Optional[Dict[str, Any]],
) -> None:
    """Somebody the narrator was told may be met here, and who now talks, is here."""
    from engine.presence import may_be_met_here
    from engine.presence.narrator_cast import apply_narrator_present

    talking = {str(name).strip().lower() for name in spoke}
    names = [name for _key, name in may_be_met_here(context) if name.lower() in talking]
    if not names:
        return
    joined = apply_narrator_present(context, names, evidence="narrator_speaker")["spawned"]
    if isinstance(diagnostics, dict):
        diagnostics["narrator_speakers_joined"] = joined
    if turn_events is not None:
        turn_events.extend({"type": "system", "text": f"Present: {name}."} for name in joined)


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
