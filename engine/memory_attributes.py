"""Compatibility alias — implementation lives in ``engine.memory.attributes``."""

from engine.memory import attributes as _impl
import sys

sys.modules[__name__] = _impl
