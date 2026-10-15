"""COMPAT AGGREGATOR → prompts + roster_labels + session_lifecycle/persist.

Kept import path: ``engine.context.runtime``.
Implementation lives in those modules; callers and tests that import or patch
this module keep working. Do not add new behavior here — edit the parts.
"""

from __future__ import annotations

import sys

from engine.context.session_persist import (  # noqa: F401
    SAVES_DIR,
    delete_session,
    export_session,
    import_session,
    list_sessions,
    load_session,
    patch_session_metadata,
    record_narration_feedback,
    save_session,
)
import engine.context.prompts as _prompts
import engine.context.roster_labels as _roster
import engine.context.session_lifecycle as _lifecycle
import engine.context.session_persist as _session_persist


def _export_module(mod) -> None:
    for name, value in vars(mod).items():
        if name.startswith("__"):
            continue
        globals()[name] = value


_export_module(_session_persist)
_export_module(_roster)
_export_module(_prompts)
_export_module(_lifecycle)

_RUNTIME_PATCH_POINTS = (
    "search_session_turns",
    "enqueue_event_embedding",
)


def _install_runtime_patch_bridge() -> None:
    pkg = sys.modules[__name__]
    impl_by_name = {
        "search_session_turns": _prompts,
        "enqueue_event_embedding": _lifecycle,
    }
    for name in _RUNTIME_PATCH_POINTS:
        impl = impl_by_name[name]
        orig = getattr(impl, name)
        setattr(pkg, name, orig)

        def _bridge(*args, _name=name, **kwargs):
            return getattr(pkg, _name)(*args, **kwargs)

        _bridge.__name__ = name
        _bridge.__qualname__ = name
        setattr(impl, name, _bridge)


_install_runtime_patch_bridge()
del (
    _export_module,
    _install_runtime_patch_bridge,
    _prompts,
    _roster,
    _lifecycle,
    _session_persist,
    _RUNTIME_PATCH_POINTS,
)
