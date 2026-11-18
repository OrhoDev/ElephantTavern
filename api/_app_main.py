from __future__ import annotations

from pathlib import Path
import sys

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(_PROJECT_ROOT / "engine"))

# Windows consoles default to cp1252 write + OEM read; force UTF-8 before any
# turn_console / pipeline prints (─ → · — …).
try:
    from engine.stdio_utf8 import force_utf8_stdio

    force_utf8_stdio()
except Exception:
    pass

from engine.paths import ensure_data_layout
from engine.keys import load_keys

ensure_data_layout()
load_keys()

try:
    from engine.dev_cursor_llm import cursor_dev_status_line
    import logging as _logging

    _logging.getLogger(__name__).info("[startup] %s", cursor_dev_status_line())
except Exception:
    pass

from api.app import create_app
from api.state import GAME_SESSION, GLOBAL_STATUS  # noqa: F401
from api.routers.studio import StudioWorldSaveBody  # noqa: F401
from api.routers.session import (
    analyst_live_summary as _analyst_live_summary,
    merge_snapshot_into_context as _merge_snapshot_into_context,
    session_live,
)
from api.routers.import_cards import _import_resolve_world_id
from api.init_runtime import _derive_bootstrap_messages  # noqa: F401

app = create_app()

__all__ = [
    "app",
    "GAME_SESSION",
    "GLOBAL_STATUS",
    "StudioWorldSaveBody",
    "_analyst_live_summary",
    "_derive_bootstrap_messages",
    "_import_resolve_world_id",
    "_merge_snapshot_into_context",
    "session_live",
]
