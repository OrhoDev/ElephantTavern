"""Context package — session state, prompts, and history.

Public barrel. Implementation lives in ``runtime``, ``session_persist``, and
``engine.context.prompts``. Star-import from ``runtime`` omits underscore names;
callers still import those from this package explicitly.
"""

from engine.context.runtime import *  # noqa: F401,F403
import engine.context.prompts as _prompts
import engine.context.runtime as _runtime
import engine.context.session_persist as _session_persist


def _export_module(mod) -> None:
    for name, value in vars(mod).items():
        if name.startswith("__"):
            continue
        globals()[name] = value


_export_module(_session_persist)
_export_module(_prompts)
_export_module(_runtime)
del _export_module, _session_persist, _prompts, _runtime
