"""SHIM → ``engine.providers.anthropic``.

Kept import path: ``engine.engine_anthropic``.
Do not add new behavior here — edit ``engine.providers.anthropic``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.providers.anthropic")
