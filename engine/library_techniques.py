"""SHIM → ``engine.library.techniques``.

Kept import path: ``engine.library_techniques``.
Do not add new behavior here — edit ``engine.library.techniques``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.library.techniques")
