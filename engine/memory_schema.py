"""Compatibility alias — implementation lives in ``engine.memory.schema``."""

from engine.memory import schema as _impl
import sys

sys.modules[__name__] = _impl
