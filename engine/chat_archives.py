"""SHIM → ``engine.importing.chat_archives``.

Kept import path: ``engine.chat_archives``.
Do not add new behavior here — edit ``engine.importing.chat_archives``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.importing.chat_archives")
