"""SHIM → ``engine.narration_panels.quality``.

Kept import path: ``engine.narration_quality``.
Do not add new behavior here — edit ``engine.narration_panels.quality``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.narration_panels.quality")
