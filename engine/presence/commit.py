"""Scene commit hook: occupancy cycle after ``commit_scene_move``."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from engine.presence.occupancy import (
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


def flush_pending_named_cast_attach(
    context: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """Apply a deferred named-on-place attach after ESE cast sync finishes."""
    if not isinstance(context, dict):
        return None
    if not context.pop(_PENDING_NAMED_CAST_ON_PLACE, None):
        return None
    try:
        attached = run_named_cast_attach(context)
    except Exception:
        return None
    if attached.get("spawned") or attached.get("dropped") or attached.get("already"):
        context["_named_cast_attach"] = attached
        return attached
    return attached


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

    A narrator macro move with ``NARRATOR_TRAVEL_COMPANY`` set keeps only that
    list, including an occupancy local of the site being left, and does not
    reattach player-line names or inject a destination local the list left off.
    A narrator move that omitted ``<present>`` sets ``NARRATOR_OMITTED_PRESENT``:
    session companions travel, and a name that appeared only in the player line
    is not attached. Someone already on the roster who speaks after the place
    tag is kept. That speech does not summon a person who was off the roster,
    and an explicit ``<present>`` list ignores it. The destination local is
    not injected on that beat, and the site is not stamped seen. The next
    turn's occupancy check runs before the prompt, so ``<now>`` can list them
    before the model writes.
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
                new_label=str(context.get("scene") or "").strip(),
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
    # The paragraph is already written. Adding the workplace local now puts
    # them in the roster for a beat that did not include them, and stamping
    # the site would block the next check from introducing them first.
    if src == "narrator" and omitted_present:
        outcome = {
            "applied": False,
            "reason": "present_omitted",
            "location": str(context.get("scene") or "").strip(),
        }
    else:
        try:
            outcome = try_schedule_encounter(
                context,
                exclude_names=skip_inject,
                allow_names=allow,
            )
        except Exception as exc:
            outcome = {"applied": False, "reason": "error", "detail": str(exc)}
    out["encounter"] = outcome
    # Slash / ensure / analyst attaches roster people the player already named.
    # An explicit narrator <present> list is the company instead. Omitting the
    # tags keeps the people already walking along and does not attach a mention.
    if narrator_keep is None and not omitted_present and ese_depth > 0:
        context[_PENDING_NAMED_CAST_ON_PLACE] = True
        out["named_cast_deferred"] = True
    elif narrator_keep is None and not omitted_present:
        try:
            attached = run_named_cast_attach(context)
            if (
                attached.get("spawned")
                or attached.get("dropped")
                or attached.get("already")
            ):
                out["named_cast"] = attached
        except Exception:
            pass
    return out
