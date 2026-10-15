"""SHIM → ``engine.providers.groq``.

Kept import path: ``engine.engine_groq``.
Do not add new behavior here — edit ``engine.providers.groq``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.providers.groq")
