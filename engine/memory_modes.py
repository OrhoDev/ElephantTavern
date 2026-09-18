"""Compatibility alias — implementation lives in ``engine.memory.policy``."""

from engine.memory import policy as _impl
import sys

sys.modules[__name__] = _impl
