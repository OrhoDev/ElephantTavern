"""Single writer for band-native chrono plan commits."""

from __future__ import annotations

from typing import Any, Dict, Optional


def apply_chrono_plan(
    context: Dict[str, Any],
    plan: Dict[str, Any],
    *,
    source: str = "python_heuristic",
    diagnostic_minutes: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Apply a resolved chrono plan (band advance + pressure reset + clock sync)."""
    from engine.chrono_commit import commit_chrono_advance

    return commit_chrono_advance(
        context,
        plan,
        source=source,
        diagnostic_minutes=diagnostic_minutes,
    )
