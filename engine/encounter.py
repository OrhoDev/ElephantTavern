"""Compatibility alias — occupancy lives in ``engine.combat_state.encounter``."""

from engine.combat_state import encounter as _impl
import sys

sys.modules[__name__] = _impl
