"""Event-sourced memory mode helpers."""

from __future__ import annotations

from typing import Any, Dict, Optional

MEMORY_MODE_EVENT_SOURCED = "event_sourced"


def is_event_sourced_context(context: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(context, dict):
        return False
    if str(context.get("memory_mode") or "").strip().lower() == MEMORY_MODE_EVENT_SOURCED:
        return True
    return False


def is_event_sourced_metadata(metadata: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(metadata, dict):
        return False
    return str(metadata.get("memory_mode") or "").strip().lower() == MEMORY_MODE_EVENT_SOURCED


def is_event_sourced_session(
    context: Optional[Dict[str, Any]] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> bool:
    return is_event_sourced_context(context) or is_event_sourced_metadata(metadata)


def enable_event_sourced_mode(context: Dict[str, Any]) -> None:
    """Mark a session for checkpoint + ese_ledger replay (not legacy JSON authority).

    Character DM uses the same mode on its private ``memory_session_id``.
    ``memory_isolated`` is a cross-world leak firewall, not a memory off switch.
    """
    context["memory_mode"] = MEMORY_MODE_EVENT_SOURCED
