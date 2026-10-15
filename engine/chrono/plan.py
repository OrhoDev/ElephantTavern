"""Chrono advance plan resolution (band-native skips)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from engine.chrono.bands import DAY_MINUTES, clamp_minutes, lookup_chrono_band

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


def _days_until_weekday_on_calendar_day(
    target_name: str,
    *,
    start_weekday: int,
    calendar_day: int,
) -> int:
    target = _WEEKDAY_NAMES.index(str(target_name or "").strip().lower())
    current = (int(start_weekday) % 7 + max(1, int(calendar_day)) - 1) % 7
    days_ahead = (target - current) % 7
    if days_ahead == 0:
        days_ahead = 7
    return days_ahead


def resolve_analyst_time_skip_plan(
    change: Dict[str, Any],
    context: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Build a chrono plan from analyst time_skip (band + optional day_delta / weekday)."""
    if not isinstance(change, dict):
        return None
    band = lookup_chrono_band(str(change.get("band") or ""))
    if band is None:
        return None
    try:
        day_delta = max(0, int(change.get("day_delta") or 0))
    except (TypeError, ValueError):
        day_delta = 0
    weekday = str(change.get("weekday") or "").strip().lower()
    label = str(change.get("evidence") or change.get("label") or band.label).strip()
    source = str(change.get("source") or "analyst_extract")

    if weekday and weekday in _WEEKDAY_NAMES:
        return {
            "kind": "land_weekday",
            "weekday": weekday,
            "target_clock_minutes": clamp_minutes(band.anchor_minute),
            "band_id": band.id,
            "day_delta": day_delta,
            "label": label or weekday.capitalize(),
            "source": source,
        }

    return {
        "kind": "land_band",
        "band_id": band.id,
        "day_delta": day_delta,
        "label": label or band.label,
        "source": source,
    }
