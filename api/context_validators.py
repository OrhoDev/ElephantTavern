"""Shared context checks for API / play runtime."""

from __future__ import annotations

from typing import Any, Dict


def context_has_valid_state_manager(ctx: Dict[str, Any]) -> bool:
    if not isinstance(ctx, dict):
        return False
    sm = ctx.get("state_manager")
    return sm is not None and hasattr(sm, "config")
