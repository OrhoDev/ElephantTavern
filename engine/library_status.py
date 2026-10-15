"""SHIM → ``engine.library.status``.

Kept import path: ``engine.library_status``.
Do not add new behavior here — edit ``engine.library.status``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.library.status")
