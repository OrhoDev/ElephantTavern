"""SHIM → ``engine.providers.local``.

Kept import path: ``engine.engine_local``.
Do not add new behavior here — edit ``engine.providers.local``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.providers.local")
