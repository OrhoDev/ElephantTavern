"""SHIM → ``engine.providers.openai``.

Kept import path: ``engine.engine_openai``.
Do not add new behavior here — edit ``engine.providers.openai``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.providers.openai")
