"""Event-sourced mode flags and per-session extraction/embedding settings.

This is settings resolution, not an LLM router. Episodic writes go through the
analyst stage in :mod:`engine.pipeline`. Do not add a second memory writer on
the play loop.
"""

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


def resolve_memory_extraction_tier(mode: str, override: Optional[str] = None) -> str:
    if override and str(override).strip().upper() in {"A", "B", "C", "API"}:
        o = str(override).strip().upper()
        return "A" if o == "API" else o
    return "A" if (mode or "").lower() == "api" else "B"


def resolve_memory_router_tier(mode: str, override: Optional[str] = None) -> str:
    """Deprecated alias for :func:`resolve_memory_extraction_tier`."""
    return resolve_memory_extraction_tier(mode, override)


def resolve_memory_embeddings_enabled(config: Optional[dict] = None) -> bool:
    cfg = config or {}
    rag = cfg.get("rag") or {}
    if not rag.get("enabled", True):
        return False
    try:
        from engine.embedding import probe_embedder

        return probe_embedder(cfg)
    except Exception:
        return False
