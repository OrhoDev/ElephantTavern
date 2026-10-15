"""SHIM → ``engine.context.prompts.blocks``.

Kept import path: ``engine.context.prompt_blocks``.
Do not add new behavior here — edit ``engine.context.prompts.blocks``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.context.prompts.blocks")
