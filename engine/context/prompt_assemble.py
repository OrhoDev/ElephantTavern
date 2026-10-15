"""SHIM → ``engine.context.prompts.assemble``.

Kept import path: ``engine.context.prompt_assemble``.
Do not add new behavior here — edit ``engine.context.prompts.assemble``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.context.prompts.assemble")
