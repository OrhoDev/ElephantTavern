"""SHIM → ``engine.importing.card_parser``.

Kept import path: ``engine.card_parser``.
Do not add new behavior here — edit ``engine.importing.card_parser``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.importing.card_parser")
