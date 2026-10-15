"""SHIM → ``engine.library.ops``.

Kept import path: ``engine.library_ops``.
Do not add new behavior here — edit ``engine.library.ops``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.library.ops")
