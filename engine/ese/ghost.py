"""ESE submodule."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple

from engine.vitals_apply import should_skip_ghost_command

def apply_ghost_commands_after_analyst(
    commands: List[str],
    context: Dict[str, Any],
    vitals_applied: Dict[str, Set[str]],
    *,
    turn_events: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[List[str], Dict[str, Set[str]]]:
    """Run ghost SYS_COMMAND fallbacks after analyst, deduping vitals classes."""
    from engine.chat import handle_command

    merged: Dict[str, Set[str]] = {
        str(k).strip().lower(): set(v) for k, v in (vitals_applied or {}).items()
    }
    applied: List[str] = []
    for cmd in commands or []:
        if should_skip_ghost_command(cmd, merged):
            continue
        handle_command(cmd, context, turn_events)
        applied.append(cmd)
    return applied, merged
