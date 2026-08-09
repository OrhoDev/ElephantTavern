"""Backward-compatible package entry — re-exports symbols from ``api._app_main``."""

from __future__ import annotations

from api._app_main import (  # noqa: F401
    GLOBAL_STATUS,
    GAME_SESSION,
    StudioWorldSaveBody,
    _analyst_live_summary,
    _derive_bootstrap_messages,
    _import_resolve_world_id,
    _merge_snapshot_into_context,
    app,
    session_live,
)

__all__ = [
    "GLOBAL_STATUS",
    "GAME_SESSION",
    "StudioWorldSaveBody",
    "_analyst_live_summary",
    "_derive_bootstrap_messages",
    "_import_resolve_world_id",
    "_merge_snapshot_into_context",
    "app",
    "session_live",
]
