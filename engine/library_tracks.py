"""SHIM → ``engine.library.tracks``.

Kept import path: ``engine.library_tracks``.
Do not add new behavior here — edit ``engine.library.tracks``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.library.tracks")
