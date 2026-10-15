"""SHIM → ``engine.library.io``.

Kept import path: ``engine.library_io``.
Do not add new behavior here — edit ``engine.library.io``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.library.io")
