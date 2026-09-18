"""Compatibility shim — implementation lives in ``engine.studio.studio_analyst``."""

from engine.studio.studio_analyst import *  # noqa: F401,F403
from engine.studio import studio_analyst as _impl

__all__ = [name for name in dir(_impl) if not name.startswith("__")]
