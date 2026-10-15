"""SHIM → ``engine.library.items``.

Kept import path: ``engine.library_items``.
Do not add new behavior here — edit ``engine.library.items``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.library.items")
