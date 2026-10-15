"""SHIM → ``engine.providers.openai_compat``.

Kept import path: ``engine.engine_openai_compat``.
Do not add new behavior here — edit ``engine.providers.openai_compat``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.providers.openai_compat")
