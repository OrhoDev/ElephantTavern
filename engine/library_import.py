"""SHIM → ``engine.library.bulk_import``.

Kept import path: ``engine.library_import``.
Do not add new behavior here — edit ``engine.library.bulk_import``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.library.bulk_import")
