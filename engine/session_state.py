"""Compatibility alias — roster location seeding lives in ``session_persist``."""

from engine.context import session_persist as _impl
import sys

sys.modules[__name__] = _impl
