"""Band-native chrono commits (HUD phases) and time_pressure meter."""

from __future__ import annotations

from typing import Any, Dict, Optional

from engine.chrono_bands import (
    CHRONO_BANDS,
    DAY_MINUTES,
    advance_phase,
    band_index_for_minutes,
    clamp_minutes,
)

TIME_PRESSURE_HEURISTIC_MIN = 3
TIME_PRESSURE_MAX = 10

_WEEKDAY_NAMES = (
    "sunday",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
)

ELAPSED_VALUES = frozenset({"next_phase", "overnight", "multi_day", "same_scene"})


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


def _set_time_pressure(context: Dict[str, Any], value: int) -> int:
    ch = context.setdefault("chrono", {})
    v = max(0, min(TIME_PRESSURE_MAX, int(value)))
    ch["time_pressure"] = v
    return v


def _chrono_weekday_index(context: Optional[Dict[str, Any]]) -> int:
    ch = (context or {}).get("chrono") if isinstance(context, dict) else {}
    if not isinstance(ch, dict):
        ch = {}
    start_weekday = int(ch.get("start_weekday") or 0) % 7
    day = max(1, int(ch.get("day") or 1))
    return (start_weekday + day - 1) % 7


def _days_until_weekday(target_name: str, context: Optional[Dict[str, Any]]) -> int:
    target = _WEEKDAY_NAMES.index(str(target_name or "").strip().lower())
    current = _chrono_weekday_index(context)
    days_ahead = (target - current) % 7
    if days_ahead == 0:
        days_ahead = 7
    return days_ahead


def normalize_elapsed(
    elapsed: Optional[str],
    *,
    tier: Optional[str] = None,
) -> Optional[str]:
    raw = str(elapsed or "").strip().lower()
    if not raw:
        return None
    if raw not in ELAPSED_VALUES:
        return None
    if raw == "same_scene":
        return "same_scene"
    if raw == "multi_day" and tier != "A":
        return "overnight"
    return raw


def resolve_chrono_advance_plan(
    context: Optional[Dict[str, Any]],
    est: Optional[Dict[str, Any]],
    *,
    tier: Optional[str] = None,
    elapsed: Optional[str] = None,
    source: str = "",
) -> Optional[Dict[str, Any]]:
    """Map regex tier + analyst elapsed bucket to a band commit plan."""
    el = normalize_elapsed(elapsed, tier=tier)
    label = str((est or {}).get("label") or "").strip()

    if tier == "B":
        if el == "same_scene":
            return None
        if el == "overnight":
            return {
                "kind": "land_morning",
                "label": label or "overnight",
                "source": source,
                "tier": "B",
                "elapsed": "overnight",
            }
        if el == "multi_day" and tier == "A":
            pass
        else:
            return {
                "kind": "phase_step",
                "phases": 1,
                "label": label or "next_phase",
                "source": source,
                "tier": "B",
                "elapsed": el or "next_phase",
            }

    if not est:
        return None
    try:
        mins = int(est.get("minutes_passed") or 0)
    except (TypeError, ValueError):
        mins = 0
    if mins <= 0:
        return None

    if el == "multi_day" and tier == "A":
        day_delta = max(1, mins // DAY_MINUTES)
        return {
            "kind": "add_days",
            "day_delta": day_delta,
            "minute_delta": 0,
            "label": label or f"{day_delta} days",
            "source": source,
            "tier": tier or "A",
            "elapsed": "multi_day",
        }

    weekday = est.get("weekday")
    if weekday:
        plan: Dict[str, Any] = {
            "kind": "land_weekday",
            "weekday": str(weekday).lower(),
            "minutes_passed": mins,
            "label": label or str(weekday).capitalize(),
            "source": source,
            "tier": tier or "A",
        }
        target_clock = est.get("target_clock_minutes")
        if target_clock is not None:
            try:
                plan["target_clock_minutes"] = clamp_minutes(int(target_clock))
            except (TypeError, ValueError):
                pass
        return plan

    target_clock = est.get("target_clock_minutes")
    if target_clock is not None:
        try:
            clock_m = clamp_minutes(int(target_clock))
        except (TypeError, ValueError):
            clock_m = None
        if clock_m is not None:
            return {
                "kind": "land_clock_band",
                "target_clock_minutes": clock_m,
                "minutes_passed": mins,
                "label": label or "clock landing",
                "source": source,
                "tier": tier or "A",
            }

    if mins >= DAY_MINUTES:
        return {
            "kind": "add_days",
            "day_delta": mins // DAY_MINUTES,
            "minute_delta": mins % DAY_MINUTES,
            "label": label,
            "source": source,
            "tier": tier or "A",
        }

    return {
        "kind": "legacy_minutes",
        "minutes_passed": mins,
        "label": label,
        "source": source,
        "tier": tier or "A",
    }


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
    if isinstance(marker_existing, dict):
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
    elif kind == "land_weekday":
        wd = str(plan.get("weekday") or "").strip().lower()
        if wd in _WEEKDAY_NAMES:
            day = day + _days_until_weekday(wd, context)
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
        minutes = clamp_minutes(minutes)
    elif kind == "add_days":
        day = day + max(0, int(plan.get("day_delta") or 0))
        md = int(plan.get("minute_delta") or 0)
        if md:
            minutes = clamp_minutes(minutes + md)
            while minutes >= DAY_MINUTES:
                minutes -= DAY_MINUTES
                day += 1
        minutes = snap_to_band_anchor(minutes)
    elif kind == "legacy_minutes":
        add = max(0, int(plan.get("minutes_passed") or 0))
        minutes = clamp_minutes(minutes + add)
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

    marker = {
        "minutes_passed": diag_mins,
        "turn": int(context.get("turn_count") or 0),
        "source": src,
        "weekday": plan.get("weekday"),
        "target_clock_minutes": ch.get("minutes"),
        "label": str(plan.get("label") or ""),
        "band": band_index_for_minutes(minutes),
        "band_label": CHRONO_BANDS[band_index_for_minutes(minutes)].label,
        "plan_kind": kind,
        "elapsed": plan.get("elapsed"),
    }
    context["_explicit_time_skip_applied"] = marker
    context["_chrono_last_band_index"] = band_index_for_minutes(minutes)
    context["_chrono_last_band_turn"] = int(context.get("turn_count") or 0)

    from engine.memory_store import sync_world_clock_from_chrono

    sync_world_clock_from_chrono(context)
    return dict(marker)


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
    from engine.chrono.commit import apply_chrono_plan

    return apply_chrono_plan(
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
