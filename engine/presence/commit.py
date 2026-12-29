"""Scene commit hook: occupancy cycle after ``commit_scene_move``."""

from __future__ import annotations

import copy
import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

from engine.presence.config import encounters_enabled
from engine.presence.occupancy import (
    _LAST_SEEN_KEY,
    _SITE_LOCAL_INJECT_KEYS,
    _narrator_company_keys,
    drop_old_site_occupants,
    sync_cast_on_player_site_change,
    try_schedule_encounter,
)

# Set while an analyst ESE batch owns cast sync; flushed after that sync so a
# just-attached named roster person is not treated as a left-behind spawn.
_PENDING_NAMED_CAST_ON_PLACE = "_pending_named_cast_on_place"

# Set by resolve_and_apply_narrator_scene for the duration of one scene_update.
# A list is the only travel company for that narrator move. Absent means the
# session-companion rule. Omitted <present> sets the flag below instead of an
# empty list, so the party is not read as "the player went alone."
NARRATOR_TRAVEL_COMPANY = "_narrator_travel_company"
NARRATOR_OMITTED_PRESENT = "_narrator_omitted_present"
# Roster names who spoke after <scene_update> when <present> was omitted.
# Extra keeps only. They do not replace the walking party, and an explicit
# <present> list ignores them.
NARRATOR_SPEECH_KEEPS = "_narrator_speech_keeps"


def run_named_cast_attach(
    context: Dict[str, Any],
    *,
    evidence: str = "player_named_on_place",
) -> Dict[str, Any]:
    """Spawn roster people the player already named on this place-entry beat."""
    from engine.presence.narrator_cast import attach_roster_named_in_turn

    user_line = str(
        context.get("_turn_user_input") or context.get("user_input") or ""
    )
    return attach_roster_named_in_turn(
        context,
        user_line,
        evidence=evidence,
    )


_CAST_ATTACH_KEYS = (
    "characters",
    "_turn_allowed_spawns",
    "_turn_witnesses",
    "carried_sheets",
)


def _cast_attach_snapshot(context: Dict[str, Any]) -> Dict[str, Tuple[bool, Any]]:
    snap: Dict[str, Tuple[bool, Any]] = {}
    for key in _CAST_ATTACH_KEYS:
        if key in context:
            snap[key] = (True, copy.deepcopy(context.get(key)))
        else:
            snap[key] = (False, None)
    return snap


def _restore_cast_attach_snapshot(
    context: Dict[str, Any],
    snap: Dict[str, Tuple[bool, Any]],
) -> None:
    for key, (present, value) in snap.items():
        if present:
            context[key] = value
        else:
            context.pop(key, None)


def _run_named_cast_attach(context: Dict[str, Any]) -> Dict[str, Any]:
    """Attach named cast. On failure the roster is the one from before the call."""
    snap = _cast_attach_snapshot(context)
    try:
        return run_named_cast_attach(context)
    except Exception:
        _restore_cast_attach_snapshot(context, snap)
        logger.exception("named cast attach failed; roster restored")
        raise


def flush_pending_named_cast_attach(
    context: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """Apply a deferred named-on-place attach after ESE cast sync finishes."""
    if not isinstance(context, dict):
        return None
    if not context.get(_PENDING_NAMED_CAST_ON_PLACE):
        return None
    attached = _run_named_cast_attach(context)
    context.pop(_PENDING_NAMED_CAST_ON_PLACE, None)
    if attached.get("spawned") or attached.get("dropped") or attached.get("already"):
        context["_named_cast_attach"] = attached
        return attached
    return attached


def _clear_stamp_after_commit_departure(
    context: Dict[str, Any],
    previous: str,
    new_label: str,
) -> None:
    """Drop the last-seen stamp when this commit already departed that site.

    Used when a same-site omitted-``<present>`` path, or a company path that
    did not apply an arrival, still cleared old locals. Leaving
    ``_encounter_last_location`` on the site just left makes the next
    occupancy pass depart the same transition again. A same-site room move
    keeps the stamp. A site change that has not dropped yet is untouched.
    """
    prev = str(previous or "").strip()
    current = str(new_label or "").strip()
    if not prev or not current or not encounters_enabled(context):
        return
    from engine.location import location_index_from_context, same_site

    if same_site(prev, current, location_index_from_context(context)):
        return
    context.pop(_LAST_SEEN_KEY, None)


def after_scene_commit(
    context: Dict[str, Any],
    *,
    previous: str,
    source: str,
) -> Dict[str, Any]:
    """Drop inject locals at the old site, then run occupancy inject at the new site.

    Cast sync waits until the analyst ESE batch finishes so co-travel
    ``location.current`` ops in the same turn can keep companions.

    Named roster attach must run **after** that cast sync. During an ESE batch
    (``_ese_apply_depth > 0``) sync is deferred, so named attach is deferred
    too — otherwise a just-spawned destination arrival is dropped as a
    left-behind ``spawn`` from the old site.

    A narrator macro move with ``NARRATOR_TRAVEL_COMPANY`` set keeps that
    list as who traveled, and a companion it leaves off stays behind,
    unless they speak after the place tag. An occupancy or spawn local of the
    site being left is taken off it unless the player brought them on this
    line or on an earlier beat that did not change the site. The commit does
    not reattach player-line names as travelers.
    A narrator move that omitted ``<present>`` sets ``NARRATOR_OMITTED_PRESENT``:
    session companions travel, and a name that appeared only in the player line
    is not attached. Someone already on the roster who speaks after the place
    tag is kept, except an occupancy or spawn local of the site being left
    unless the player brought them on this line or that held bring. That speech does not summon a person
    who was off the roster.

    On a **macro** site change, destination occupants are injected on this
    same commit so the live cast matches the place. ``<present>`` is who
    traveled with the player, not a lock on who may already work there.
    An interior / same-site room move with no ``<present>`` still skips
    inject (``present_omitted``) and keeps the encounter stamp. Combat
    still blocks arrivals.
    """
    out: Dict[str, Any] = {"source": str(source or "").strip() or "unknown"}
    prev = str(previous or "").strip()
    ese_depth = int(context.get("_ese_apply_depth") or 0)
    src = str(source or "").strip()
    narrator_keep = None
    omitted_present = bool(context.get(NARRATOR_OMITTED_PRESENT))
    if src == "narrator" and NARRATOR_TRAVEL_COMPANY in context:
        raw_keep = context.get(NARRATOR_TRAVEL_COMPANY)
        narrator_keep = list(raw_keep) if isinstance(raw_keep, list) else []
    allow = None
    if narrator_keep is not None:
        allow = _narrator_company_keys(context, narrator_keep)
    speech_keeps: List[str] = []
    if omitted_present and narrator_keep is None:
        raw_speech = context.get(NARRATOR_SPEECH_KEEPS)
        if isinstance(raw_speech, list):
            speech_keeps = [str(n).strip() for n in raw_speech if str(n).strip()]
    new_label = str(context.get("scene") or "").strip()
    from engine.location import location_index_from_context, same_site

    index = location_index_from_context(context)
    macro_move = bool(
        prev
        and new_label
        and not same_site(prev, new_label, index)
    )
    if macro_move:
        from engine.presence.carried import forget_sent_away

        forget_sent_away(context)
    if prev:
        departed = drop_old_site_occupants(
            context,
            prev,
            user_input=str(context.get("_turn_user_input") or ""),
            keep_names=allow,
            extra_keep=_narrator_company_keys(context, speech_keeps) if speech_keeps else None,
        )
        if departed:
            out["departed"] = departed
        if ese_depth <= 0:
            left = sync_cast_on_player_site_change(
                context,
                previous=prev,
                new_label=new_label,
                applied_ops=None,
                user_input=str(context.get("_turn_user_input") or ""),
                narrator_keep=narrator_keep,
                extra_keep=speech_keeps or None,
            )
            if left:
                out["cast_left_behind"] = left
    context[_SITE_LOCAL_INJECT_KEYS] = []
    skip_inject = {
        str(n or "").strip().lower()
        for n in (out.get("departed") or []) + (out.get("cast_left_behind") or [])
        if str(n or "").strip()
    }
    # Same-site omitted <present> keeps the stamp and waits. A macro move
    # injects workplace locals this turn. An explicit company list only
    # decides who traveled — never pass it as allow_names (that would filter
    # destination locals out of the arrival pool).
    hold_omitted_same_site = (
        src == "narrator"
        and omitted_present
        and narrator_keep is None
        and not macro_move
    )
    if hold_omitted_same_site:
        outcome = {
            "applied": False,
            "reason": "present_omitted",
            "location": new_label,
        }
        if prev:
            _clear_stamp_after_commit_departure(context, prev, new_label)
    else:
        try:
            outcome = try_schedule_encounter(
                context,
                exclude_names=skip_inject,
                allow_names=None,
            )
        except Exception as exc:
            outcome = {"applied": False, "reason": "error", "detail": str(exc)}
        # Narrator company move: if inject did not apply (combat, empty pool,
        # stamp already gone), still clear the departed-site stamp so the next
        # peaceful check can run.
        if (
            src == "narrator"
            and narrator_keep is not None
            and prev
            and not (isinstance(outcome, dict) and outcome.get("applied"))
        ):
            _clear_stamp_after_commit_departure(context, prev, new_label)
    out["encounter"] = outcome
    # Slash / ensure / analyst attaches roster people the player already named.
    # An explicit narrator <present> list is the company instead. Omitting the
    # tags keeps the people already walking along and does not attach a mention.
    if narrator_keep is None and not omitted_present and ese_depth > 0:
        context[_PENDING_NAMED_CAST_ON_PLACE] = True
        out["named_cast_deferred"] = True
    elif narrator_keep is None and not omitted_present:
        attached = _run_named_cast_attach(context)
        if (
            attached.get("spawned")
            or attached.get("dropped")
            or attached.get("already")
        ):
            out["named_cast"] = attached
    if prev and new_label and macro_move:
        from engine.presence.occupancy import clear_pending_brought

        clear_pending_brought(context)
    return out
