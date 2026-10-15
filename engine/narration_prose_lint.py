"""SHIM → ``engine.narration_panels.prose_lint``.

Kept import path: ``engine.narration_prose_lint``.
Do not add new behavior here — edit ``engine.narration_panels.prose_lint``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.narration_panels.prose_lint")
