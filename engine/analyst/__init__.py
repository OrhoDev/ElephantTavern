"""Analyst package — lazy public barrel (``from engine.analyst import …``).

Submodules load on demand so ``from engine.analyst.attributes import …`` does not
pull in ``extract`` (which imports ``engine.context.runtime``).
"""

from __future__ import annotations

import importlib
from typing import Any

_EXPORT_MODULES = (
    "engine.memory_store",
    "engine.analyst.types",
    "engine.analyst.time_skip",
    "engine.analyst.extract",
    "engine.analyst.validate",
    "engine.analyst.pipeline",
)

_CACHE: dict[str, Any] = {}


def __getattr__(name: str) -> Any:
    if name in _CACHE:
        return _CACHE[name]
    for mod_path in _EXPORT_MODULES:
        mod = importlib.import_module(mod_path)
        if hasattr(mod, name):
            val = getattr(mod, name)
            _CACHE[name] = val
            return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    names: set[str] = set()
    for mod_path in _EXPORT_MODULES:
        mod = importlib.import_module(mod_path)
        names.update(n for n in dir(mod) if not n.startswith("_"))
    return sorted(names)
