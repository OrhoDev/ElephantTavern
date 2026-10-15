"""SHIM → ``engine.context.prompts.system``.

Kept import path: ``engine.context.prompt_system``.
Do not add new behavior here — edit ``engine.context.prompts.system``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.context.prompts.system")
