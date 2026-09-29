"""Short-lived provider cooldowns after rate-limit responses."""

from __future__ import annotations

import re
import time
from typing import Dict, Optional

_DEFAULT_COOLDOWN_S = 60.0
_MAX_COOLDOWN_S = 300.0
_MIN_COOLDOWN_S = 5.0

_COOLDOWN_UNTIL: Dict[str, float] = {}

_RESET_SECONDS_RE = re.compile(
    r"(?:reset(?:s)?\s+in|retry\s+after)\s+([\d.]+)\s*s",
    re.IGNORECASE,
)


_QUOTA_MARKERS = (
    "rate limit",
    "rate_limit",
    "too many requests",
    "resource_exhausted",
    "resource exhausted",
    "quota exceeded",
    "exceeded your current quota",
    "payment_required",
    "payment required",
    "insufficient_quota",
    "insufficient quota",
    "error code: 402",
)


def is_rate_limit_error(text: str) -> bool:
    low = str(text or "").strip().lower()
    if not low:
        return False
    if low.startswith("error: rate limit"):
        return True
    if low.startswith("api error:") and "rate limit" in low:
        return True
    if "[stream error:" in low:
        return any(marker in low for marker in _QUOTA_MARKERS)
    return any(marker in low for marker in _QUOTA_MARKERS)


def is_transient_capacity_error(text: str) -> bool:
    """503 / overload — skip provider briefly so fallbacks run immediately."""
    low = str(text or "").strip().lower()
    if not low:
        return False
    return any(
        marker in low
        for marker in (
            "503",
            "unavailable",
            "high demand",
            "overloaded",
            "capacity",
            "temporarily unavailable",
        )
    )


def _is_billing_lockout(error: str) -> bool:
    low = str(error or "").strip().lower()
    return any(
        marker in low
        for marker in (
            "payment_required",
            "payment required",
            "insufficient_quota",
            "insufficient quota",
            "error code: 402",
        )
    )


def cooldown_seconds_from_error(error: str) -> float:
    if _is_billing_lockout(error):
        return _MAX_COOLDOWN_S
    m = _RESET_SECONDS_RE.search(str(error or ""))
    if m:
        try:
            return min(_MAX_COOLDOWN_S, max(_MIN_COOLDOWN_S, float(m.group(1)) + 2.0))
        except ValueError:
            pass
    return _DEFAULT_COOLDOWN_S


def mark_provider_rate_limited(
    provider: str,
    error: str = "",
    *,
    cooldown_s: Optional[float] = None,
) -> float:
    """Remember that *provider* should be skipped until cooldown expires."""
    prov = str(provider or "").strip().lower()
    if not prov:
        return 0.0
    duration = float(cooldown_s if cooldown_s is not None else cooldown_seconds_from_error(error))
    duration = min(_MAX_COOLDOWN_S, max(_MIN_COOLDOWN_S, duration))
    _COOLDOWN_UNTIL[prov] = time.monotonic() + duration
    return duration


def provider_in_cooldown(provider: str) -> bool:
    prov = str(provider or "").strip().lower()
    if not prov:
        return False
    until = _COOLDOWN_UNTIL.get(prov, 0.0)
    if until <= time.monotonic():
        _COOLDOWN_UNTIL.pop(prov, None)
        return False
    return True


def cooldown_remaining_s(provider: str) -> float:
    prov = str(provider or "").strip().lower()
    until = _COOLDOWN_UNTIL.get(prov, 0.0)
    remaining = until - time.monotonic()
    if remaining <= 0:
        _COOLDOWN_UNTIL.pop(prov, None)
        return 0.0
    return remaining


def active_cooldowns() -> Dict[str, float]:
    """Provider -> seconds remaining (for diagnostics / settings UI)."""
    now = time.monotonic()
    out: Dict[str, float] = {}
    expired: list[str] = []
    for prov, until in _COOLDOWN_UNTIL.items():
        remaining = until - now
        if remaining <= 0:
            expired.append(prov)
        else:
            out[prov] = round(remaining, 1)
    for prov in expired:
        _COOLDOWN_UNTIL.pop(prov, None)
    return out


def clear_provider_cooldown(provider: str = "") -> None:
    prov = str(provider or "").strip().lower()
    if not prov:
        _COOLDOWN_UNTIL.clear()
        return
    _COOLDOWN_UNTIL.pop(prov, None)


def note_provider_failure(provider: str, error: str) -> Optional[float]:
    """Record rate-limit cooldown when applicable; returns cooldown seconds."""
    if not is_rate_limit_error(error):
        return None
    return mark_provider_rate_limited(provider, error)
