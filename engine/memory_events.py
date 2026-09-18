"""Compatibility alias — implementation lives in ``engine.memory.events``."""

from engine.memory import events as _impl
import sys

sys.modules[__name__] = _impl
