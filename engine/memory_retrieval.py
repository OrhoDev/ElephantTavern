"""Compatibility alias — implementation lives in ``engine.memory.retrieval``."""

from engine.memory import retrieval as _impl
import sys

sys.modules[__name__] = _impl
