"""Single writer for band-native chrono plan commits and time_pressure."""

from __future__ import annotations

from typing import Any, Dict, Optional

from engine.chrono.bands import (
    CHRONO_BANDS,
    DAY_MINUTES,
    advance_phase,
    band_index_for_minutes,
    clamp_minutes,
    lookup_chrono_band,
)
from engine.chrono.plan import (
    _WEEKDAY_NAMES,
    _days_until_weekday_on_calendar_day,
    resolve_analyst_time_skip_plan,
    resolve_chrono_advance_plan,
)

TIME_PRESSURE_HEURISTIC_MIN = 3
TIME_PRESSURE_MAX = 10


def snap_to_band_anchor(minutes: int) -> int:
    idx = band_index_for_minutes(minutes)
    return clamp_minutes(CHRONO_BANDS[idx].anchor_minute)


def get_time_pressure(context: Optional[Dict[str, Any]]) -> int:
    if not isinstance(context, dict):
        return 0
    ch = context.get("chrono") if isinstance(context.get("chrono"), dict) else {}
    try:
        return max(0, min(TIME_PRESSURE_MAX, int(ch.get("time_pressure") or 0)))
    except (TypeError, ValueError):
        return 0


# Minutes the player skipped with /pass that no reply has shown yet.
SKIPPED_KEY = "skipped_minutes"


def _set_time_pressure(context: Dict[str, Any], value: int) -> int:
    ch = context.setdefault("chrono", {})
    v = max(0, min(TIME_PRESSURE_MAX, int(value)))
    ch["time_pressure"] = v
    return v


def commit_chrono_advance(
    context: Dict[str, Any],
    plan: Dict[str, Any],
    *,
    source: str = "python_heuristic",
    diagnostic_minutes: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Apply a band plan to live chrono and mirror SQLite world_clock."""
    if not isinstance(context, dict) or not isinstance(plan, dict):
        return None
    from engine.session_locks import is_time_locked

    src = str(source or plan.get("source") or "python_heuristic")
    if is_time_locked(context) and src != "slash_pass":
        return None

    marker_existing = context.get("_explicit_time_skip_applied")
    # One skip per turn is a rule for reading the story. /pass is the player's own.
    if isinstance(marker_existing, dict) and src != "slash_pass":
        try:
            if int(marker_existing.get("turn") or -1) == int(context.get("turn_count") or 0):
                return None
        except (TypeError, ValueError):
            pass

    ch = context.setdefault("chrono", {})
    day = max(1, int(ch.get("day") or 1))
    minutes = clamp_minutes(int(ch.get("minutes") or 0))
    kind = str(plan.get("kind") or "")

    morning = next(b for b in CHRONO_BANDS if b.id == "morning")

    if kind == "phase_step":
        phases = max(1, int(plan.get("phases") or 1))
        for _ in range(phases):
            day, minutes = advance_phase(day, minutes)
    elif kind == "land_morning":
        day = day + 1
        minutes = clamp_minutes(morning.anchor_minute)
    elif kind == "land_band":
        band = lookup_chrono_band(str(plan.get("band_id") or ""))
        if band is None:
            return None
        day_delta = max(0, int(plan.get("day_delta") or 0))
        day = day + day_delta
        anchor = clamp_minutes(band.anchor_minute)
        if day_delta == 0 and anchor <= minutes:
            if band_index_for_minutes(minutes) == band_index_for_minutes(anchor):
                anchor = minutes  # it already is that part of the day
            else:
                day += 1
        minutes = anchor
    elif kind == "land_weekday":
        day += max(0, int(plan.get("day_delta") or 0))
        wd = str(plan.get("weekday") or "").strip().lower()
        if wd in _WEEKDAY_NAMES:
            ch_wd = context.get("chrono") if isinstance(context.get("chrono"), dict) else {}
            start_wd = int(ch_wd.get("start_weekday") or 0) % 7
            day = day + _days_until_weekday_on_calendar_day(
                wd, start_weekday=start_wd, calendar_day=day
            )
        clock_target = plan.get("target_clock_minutes")
        if clock_target is not None:
            try:
                minutes = clamp_minutes(int(clock_target))
            except (TypeError, ValueError):
                minutes = clamp_minutes(morning.anchor_minute)
        else:
            minutes = clamp_minutes(morning.anchor_minute)
    elif kind == "land_clock_band":
        add = max(0, int(plan.get("minutes_passed") or 0))
        minutes = minutes + add
        while minutes >= DAY_MINUTES:
            minutes -= DAY_MINUTES
            day += 1
        clock_target = plan.get("target_clock_minutes")
        if clock_target is not None:
            try:
                minutes = clamp_minutes(int(clock_target))
            except (TypeError, ValueError):
                minutes = clamp_minutes(minutes)
        else:
            minutes = clamp_minutes(minutes)
    elif kind == "exact_minutes":
        days, minutes = divmod(minutes + max(0, int(plan.get("minutes_passed") or 0)), DAY_MINUTES)
        day += days
    elif kind == "add_days":
        day = day + max(0, int(plan.get("day_delta") or 0))
        md = int(plan.get("minute_delta") or 0)
        if md:
            minutes += md
            while minutes >= DAY_MINUTES:
                minutes -= DAY_MINUTES
                day += 1
        minutes = snap_to_band_anchor(minutes)
    elif kind == "legacy_minutes":
        add = max(0, int(plan.get("minutes_passed") or 0))
        minutes += add
        while minutes >= DAY_MINUTES:
            minutes -= DAY_MINUTES
            day += 1
        minutes = snap_to_band_anchor(minutes)
    else:
        return None

    ch["day"] = day
    ch["minutes"] = minutes
    _set_time_pressure(context, 0)

    try:
        diag_mins = int(diagnostic_minutes if diagnostic_minutes is not None else plan.get("minutes_passed") or 0)
    except (TypeError, ValueError):
        diag_mins = 0

    if src == "slash_pass" and diag_mins > 0:
        ch[SKIPPED_KEY] = int(ch.get(SKIPPED_KEY) or 0) + diag_mins

    band_idx = band_index_for_minutes(minutes)
    marker = {
        "minutes_passed": diag_mins,
        "turn": int(context.get("turn_count") or 0),
        "source": src,
        "weekday": plan.get("weekday"),
        "target_clock_minutes": ch.get("minutes"),
        "label": str(plan.get("label") or ""),
        "band": band_idx,
        "band_id": plan.get("band_id") or CHRONO_BANDS[band_idx].id,
        "band_label": CHRONO_BANDS[band_idx].label,
        "day_delta": plan.get("day_delta"),
        "plan_kind": kind,
        "elapsed": plan.get("elapsed"),
    }
    context["_explicit_time_skip_applied"] = marker
    context["_chrono_last_band_index"] = band_index_for_minutes(minutes)
    context["_chrono_last_band_turn"] = int(context.get("turn_count") or 0)

    from engine.memory_store import sync_world_clock_from_chrono

    sync_world_clock_from_chrono(context)
    return dict(marker)


def commit_time_skip_from_analyst(
    context: Dict[str, Any],
    change: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """Commit analyst time_skip from band + day_delta (+ optional weekday)."""
    if not isinstance(context, dict) or not isinstance(change, dict):
        return None
    plan = resolve_analyst_time_skip_plan(change, context)
    if not plan:
        return None
    source = str(change.get("source") or plan.get("source") or "analyst_extract")
    return commit_chrono_advance(context, plan, source=source, diagnostic_minutes=0)


def commit_time_skip_via_plan(
    context: Dict[str, Any],
    est: Optional[Dict[str, Any]],
    *,
    tier: Optional[str] = None,
    elapsed: Optional[str] = None,
    source: str = "python_heuristic",
) -> Optional[Dict[str, Any]]:
    """Build band plan from estimate + tier/elapsed and commit."""
    if not isinstance(context, dict):
        return None
    try:
        diag_mins = int((est or {}).get("minutes_passed") or 0)
    except (TypeError, ValueError):
        diag_mins = 0
    plan = resolve_chrono_advance_plan(
        context,
        est,
        tier=tier,
        elapsed=elapsed,
        source=source,
    )
    if not plan:
        return None
    return commit_chrono_advance(
        context,
        plan,
        source=source,
        diagnostic_minutes=diag_mins,
    )


def apply_time_pressure_deltas(
    context: Optional[Dict[str, Any]],
    *,
    tier_b_match: bool = False,
    analyst_ran: bool = False,
    analyst_declined_skip: bool = False,
    committed: bool = False,
    same_band_streak: bool = False,
) -> Dict[str, Any]:
    """Update chrono.time_pressure after skip resolution (integers only)."""
    if not isinstance(context, dict):
        return {"before": 0, "after": 0, "delta": 0}
    before = get_time_pressure(context)
    if committed:
        after = _set_time_pressure(context, 0)
        return {"before": before, "after": after, "delta": -before, "reason": "committed_reset"}

    delta = 0
    reasons: list[str] = []
    if tier_b_match:
        delta += 2
        reasons.append("tier_b_match")
    if analyst_ran and analyst_declined_skip and tier_b_match:
        delta += 1
        reasons.append("analyst_declined")
    if same_band_streak:
        delta += 1
        reasons.append("same_band_streak")
    after = _set_time_pressure(context, before + delta)
    return {
        "before": before,
        "after": after,
        "delta": after - before,
        "reason": "+".join(reasons) if reasons else "none",
    }


def same_band_banter_streak(context: Optional[Dict[str, Any]]) -> bool:
    """True when still in the same band as the prior completed turn."""
    if not isinstance(context, dict):
        return False
    ch = context.get("chrono") if isinstance(context.get("chrono"), dict) else {}
    try:
        minutes = int(ch.get("minutes") or 0)
        turn = int(context.get("turn_count") or 0)
    except (TypeError, ValueError):
        return False
    idx = band_index_for_minutes(minutes)
    prev_idx = context.get("_chrono_last_band_index")
    prev_turn = context.get("_chrono_last_band_turn")
    try:
        if prev_idx is None or prev_turn is None:
            context["_chrono_last_band_index"] = idx
            context["_chrono_last_band_turn"] = turn
            return False
        if int(prev_turn) == turn:
            return False
        if int(prev_idx) == idx and int(prev_turn) == turn - 1:
            return True
    except (TypeError, ValueError):
        pass
    context["_chrono_last_band_index"] = idx
    context["_chrono_last_band_turn"] = turn
    return False
