"""SHIM → ``engine.narration_panels.pacing``.

Kept import path: ``engine.narration_pacing``.
Do not add new behavior here — edit ``engine.narration_panels.pacing``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.narration_panels.pacing")
