"""Compatibility alias — implementation lives in ``engine.memory.replay``."""

from engine.memory import replay as _impl
import sys

sys.modules[__name__] = _impl
