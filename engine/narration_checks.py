"""SHIM → ``engine.narration_panels.checks``.

Kept import path: ``engine.narration_checks``.
Do not add new behavior here — edit ``engine.narration_panels.checks``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.narration_panels.checks")
