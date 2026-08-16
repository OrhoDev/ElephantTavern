"""Context package — session state, prompts, and history.

Public barrel. Implementation lives in `runtime`, `session_persist`, and `prompt_blocks`.
Star-import from `runtime` omits underscore names; callers still import those from this
package, so they are copied onto the barrel explicitly.
"""

from engine.context.runtime import *  # noqa: F401,F403
import engine.context.prompt_blocks as _prompt_blocks
import engine.context.runtime as _runtime
import engine.context.session_persist as _session_persist


def _export_module(mod) -> None:
    for name, value in vars(mod).items():
        if name.startswith("__"):
                continue
        globals()[name] = value


_export_module(_session_persist)
_export_module(_prompt_blocks)
_export_module(_runtime)
del _export_module, _session_persist, _prompt_blocks, _runtime
