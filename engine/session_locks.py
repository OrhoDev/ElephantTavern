"""Session pins that block automatic time and location writers (not slash/Look/God)."""

from __future__ import annotations

from typing import Any, Dict, Optional


def _session_prefs(context: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(context, dict):
        return {}
    sp = context.get("session_prefs")
    return sp if isinstance(sp, dict) else {}


def is_time_locked(context: Optional[Dict[str, Any]]) -> bool:
    return bool(_session_prefs(context).get("lock_time"))


def is_location_locked(context: Optional[Dict[str, Any]]) -> bool:
    return bool(_session_prefs(context).get("lock_location"))


def pins_frozen(context: Optional[Dict[str, Any]]) -> bool:
    """True while turn or deferred analyst work should block pin toggles."""
    if not isinstance(context, dict):
        return False
    return bool(context.get("_pins_frozen"))


def sync_pins_frozen_flag(
    context: Optional[Dict[str, Any]],
    *,
    analyst_pending: bool,
    session_busy: bool,
) -> None:
    if not isinstance(context, dict):
        return
    context["_pins_frozen"] = bool(analyst_pending or session_busy)


def set_time_locked(context: Dict[str, Any], locked: bool) -> None:
    sp = context.setdefault("session_prefs", {})
    if not isinstance(sp, dict):
        sp = {}
        context["session_prefs"] = sp
    sp["lock_time"] = bool(locked)


def set_location_locked(context: Dict[str, Any], locked: bool) -> None:
    sp = context.setdefault("session_prefs", {})
    if not isinstance(sp, dict):
        sp = {}
        context["session_prefs"] = sp
    sp["lock_location"] = bool(locked)
