"""SHIM → ``engine.importing.card_ingestor``.

Kept import path: ``engine.card_ingestor``.
Do not add new behavior here — edit ``engine.importing.card_ingestor``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.importing.card_ingestor")
