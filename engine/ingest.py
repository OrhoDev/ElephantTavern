"""SHIM → ``engine.importing.ingest``.

Kept import path: ``engine.ingest``.
Do not add new behavior here — edit ``engine.importing.ingest``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.importing.ingest")
