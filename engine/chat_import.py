"""SHIM → ``engine.importing.chat_import``.

Kept import path: ``engine.chat_import``.
Do not add new behavior here — edit ``engine.importing.chat_import``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.importing.chat_import")
