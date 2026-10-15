"""SHIM → ``engine.providers.gemini``.

Kept import path: ``engine.engine_gemini``.
Do not add new behavior here — edit ``engine.providers.gemini``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.providers.gemini")
