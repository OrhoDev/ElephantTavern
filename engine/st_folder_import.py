"""SHIM → ``engine.importing.st_folder_import``.

Kept import path: ``engine.st_folder_import``.
Do not add new behavior here — edit ``engine.importing.st_folder_import``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.importing.st_folder_import")
