"""Provider cooldowns after rate-limit, auth, and billing responses.

Rate limits stay short. Auth and billing stick to the current key: they are
not retried every few minutes, and they clear when that key is replaced.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Dict, Optional

_DEFAULT_COOLDOWN_S = 60.0
_MAX_COOLDOWN_S = 300.0
_MIN_COOLDOWN_S = 5.0
_CAPACITY_COOLDOWN_S = 45.0
_SCHEMA_CLIENT_COOLDOWN_S = 60.0
# A rejected key or an account with no subscription does not heal on a timer.
_ACCOUNT_LOCKOUT_S = 24 * 60 * 60
_ACCOUNT_KINDS = frozenset({"auth", "billing"})
_LOCAL_PROVIDERS = frozenset({"ollama", "local_openai"})


def is_local_provider(provider: object) -> bool:
    """True for a model that runs on the player's own machine."""
    return str(provider or "").strip().lower() in _LOCAL_PROVIDERS

_COOLDOWN_UNTIL: Dict[str, float] = {}
_COOLDOWN_KIND: Dict[str, str] = {}

_RESET_SECONDS_RE = re.compile(
    r"(?:reset(?:s)?\s+in|retry\s+after)\s+([\d.]+)\s*s",
    re.IGNORECASE,
)
_TRY_AGAIN_RE = re.compile(r"try again in ([0-9hms.\s]+)", re.IGNORECASE)
_DURATION_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h)", re.IGNORECASE)
_DURATION_UNITS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
_DAILY_MARKERS = (
    "requests per day",
    "tokens per day",
    "(rpd)",
    "(tpd)",
)
_DAILY_COOLDOWN_S = 24 * 60 * 60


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
    "you need a subscription",
    "billing_no_api_budget",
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
    """Hard quota / billing failures — long skip so we do not re-hang every turn."""
    low = str(error or "").strip().lower()
    return any(
        marker in low
        for marker in (
            "payment_required",
            "payment required",
            "insufficient_quota",
            "insufficient quota",
            "error code: 402",
            "you need a subscription",
            "billing_no_api_budget",
            "exceeded your current quota",
            "quota exceeded",
            "resource_exhausted",
            "resource exhausted",
        )
    )


def is_hard_client_schema_error(text: str) -> bool:
    """Request rejected before inference — schema/regex won't heal without a deploy."""
    low = str(text or "").strip().lower()
    if not low:
        return False
    return any(
        marker in low
        for marker in (
            "invalid json schema",
            "invalid 'json_schema'",
            "invalid json_schema",
            "response_format validation",
            "pattern must be a valid regex",
            "pattern uses unsupported regex",
            "pattern_unsupported_feature",
            "invalid request: response_format",
            "penalty is not enabled",
        )
    )


def is_auth_failure(text: str) -> bool:
    low = str(text or "").strip().lower()
    if not low:
        return False
    return any(
        marker in low
        for marker in (
            "invalid_api_key",
            "incorrect api key",
            "authentication_error",
            "unauthorized",
            "invalid api key",
            "api key not valid",
            "permission_denied",
        )
    )


def _parse_retry_duration(text: str) -> Optional[float]:
    matches = _DURATION_RE.findall(str(text or ""))
    if not matches:
        return None
    return sum(float(amount) * _DURATION_UNITS[unit.lower()] for amount, unit in matches)


def _is_daily_quota(error: str) -> bool:
    low = str(error or "").strip().lower()
    return any(marker in low for marker in _DAILY_MARKERS)


def cooldown_seconds_from_error(error: str) -> float:
    if _is_billing_lockout(error):
        return _MAX_COOLDOWN_S
    text = str(error or "")
    stated = _TRY_AGAIN_RE.search(text)
    parsed = _parse_retry_duration(stated.group(1)) if stated else None
    if parsed is None:
        m = _RESET_SECONDS_RE.search(text)
        if m:
            try:
                parsed = float(m.group(1))
            except ValueError:
                parsed = None
    if parsed is not None:
        ceiling = _DAILY_COOLDOWN_S if _is_daily_quota(text) else _MAX_COOLDOWN_S
        return min(ceiling, max(_MIN_COOLDOWN_S, parsed + 2.0))
    if _is_daily_quota(text):
        return _MAX_COOLDOWN_S
    return _DEFAULT_COOLDOWN_S


def _provider_env_key(provider: str) -> str | None:
    p = str(provider or "").strip().lower()
    from engine.openai_compat_config import OPENAI_COMPAT_PROVIDERS

    spec = OPENAI_COMPAT_PROVIDERS.get(p)
    if spec is not None:
        return spec.env_key
    return {
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "groq": "GROQ_API_KEY",
        "gemini": "GEMINI_API_KEY",
    }.get(p)


def _key_fingerprint(provider: str) -> str:
    from engine.keys import get_key

    env_key = _provider_env_key(provider)
    if not env_key:
        return ""
    secret = get_key(env_key) or ""
    if not secret:
        return ""
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _lockout_path():
    from engine.paths import data_root

    return data_root() / "provider_lockouts.json"


def _read_lockouts() -> dict:
    path = _lockout_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_lockouts(data: dict) -> None:
    path = _lockout_path()
    try:
        if not data:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
        from engine.secret_files import restrict_secret_file

        restrict_secret_file(path)
    except OSError:
        return


def _remember_account_lockout(provider: str, kind: str) -> None:
    fingerprint = _key_fingerprint(provider)
    if not fingerprint:
        return
    data = _read_lockouts()
    data[provider] = {"kind": kind, "fp": fingerprint}
    _write_lockouts(data)


def _forget_account_lockout(provider: str) -> None:
    data = _read_lockouts()
    if not provider:
        _write_lockouts({})
        return
    if provider not in data:
        return
    data.pop(provider, None)
    _write_lockouts(data)


def _account_lockout_reason(provider: str) -> Optional[str]:
    """Skip a provider whose current key already failed auth or billing."""
    prov = str(provider or "").strip().lower()
    row = _read_lockouts().get(prov)
    if not isinstance(row, dict):
        return None
    fingerprint = _key_fingerprint(prov)
    if not fingerprint or row.get("fp") != fingerprint:
        if fingerprint and row.get("fp") and row.get("fp") != fingerprint:
            _forget_account_lockout(prov)
        return None
    kind = str(row.get("kind") or "")
    if kind == "auth":
        return "invalid key"
    if kind == "billing":
        return "billing"
    return None


def mark_provider_rate_limited(
    provider: str,
    error: str = "",
    *,
    cooldown_s: Optional[float] = None,
    kind: str = "rate_limit",
) -> float:
    """Remember that *provider* should be skipped until cooldown expires."""
    prov = str(provider or "").strip().lower()
    if not prov:
        return 0.0
    kind_name = str(kind or "rate_limit")
    if cooldown_s is not None:
        duration = float(cooldown_s)
    elif kind_name in _ACCOUNT_KINDS:
        duration = _ACCOUNT_LOCKOUT_S
    else:
        duration = float(cooldown_seconds_from_error(error))
    if kind_name in _ACCOUNT_KINDS:
        duration = min(_ACCOUNT_LOCKOUT_S, max(_MIN_COOLDOWN_S, duration))
    else:
        ceiling = _DAILY_COOLDOWN_S if _is_daily_quota(error) else _MAX_COOLDOWN_S
        duration = min(ceiling, max(_MIN_COOLDOWN_S, duration))
    _COOLDOWN_UNTIL[prov] = time.monotonic() + duration
    _COOLDOWN_KIND[prov] = kind_name
    if kind_name in _ACCOUNT_KINDS:
        _remember_account_lockout(prov, kind_name)
    return duration


def _forget_cooldown(prov: str) -> None:
    _COOLDOWN_UNTIL.pop(prov, None)
    _COOLDOWN_KIND.pop(prov, None)


def provider_in_cooldown(provider: str) -> bool:
    prov = str(provider or "").strip().lower()
    if not prov:
        return False
    until = _COOLDOWN_UNTIL.get(prov, 0.0)
    if until <= time.monotonic():
        _forget_cooldown(prov)
        return False
    return True


def cooldown_remaining_s(provider: str) -> float:
    prov = str(provider or "").strip().lower()
    until = _COOLDOWN_UNTIL.get(prov, 0.0)
    remaining = until - time.monotonic()
    if remaining <= 0:
        _forget_cooldown(prov)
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
        _forget_cooldown(prov)
    return out


def clear_provider_cooldown(provider: str = "") -> None:
    prov = str(provider or "").strip().lower()
    if not prov:
        _COOLDOWN_UNTIL.clear()
        _COOLDOWN_KIND.clear()
        _forget_account_lockout("")
        return
    _COOLDOWN_UNTIL.pop(prov, None)
    _COOLDOWN_KIND.pop(prov, None)
    _forget_account_lockout(prov)


def cooldown_skip_reason(provider: str) -> Optional[str]:
    """Why a cooled-down provider is skipped. Auth is not a rate limit."""
    if provider_in_cooldown(provider):
        prov = str(provider or "").strip().lower()
        remaining = cooldown_remaining_s(provider)
        kind = _COOLDOWN_KIND.get(prov, "rate_limit")
        if kind == "auth":
            return "invalid key"
        if kind == "billing":
            return "billing"
        if kind == "capacity":
            return f"temporarily unavailable ({remaining:.0f}s)"
        return f"rate limited ({remaining:.0f}s)"
    return _account_lockout_reason(provider)


def note_provider_failure(provider: str, error: str) -> Optional[float]:
    """Record rate-limit / auth / capacity / schema cooldown when applicable."""
    if is_auth_failure(error):
        # A rejected key stays skipped until that key is replaced.
        # Check auth before rate-limit: some 401 bodies also say "quota".
        return mark_provider_rate_limited(provider, error, kind="auth")
    if is_rate_limit_error(error):
        kind = "billing" if _is_billing_lockout(error) else "rate_limit"
        return mark_provider_rate_limited(provider, error, kind=kind)
    if is_transient_capacity_error(error):
        if str(provider or "").strip().lower() in _LOCAL_PROVIDERS:
            # Nobody else shares the player's own machine. Skipping it only refuses
            # the retry after they restart the model.
            return None
        return mark_provider_rate_limited(
            provider,
            error,
            cooldown_s=_CAPACITY_COOLDOWN_S,
            kind="capacity",
        )
    if is_hard_client_schema_error(error):
        return mark_provider_rate_limited(
            provider,
            error,
            cooldown_s=_SCHEMA_CLIENT_COOLDOWN_S,
        )
    return None
