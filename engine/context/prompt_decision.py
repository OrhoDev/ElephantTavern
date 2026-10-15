"""SHIM → ``engine.context.prompts.decision``.

Kept import path: ``engine.context.prompt_decision``.
Do not add new behavior here — edit ``engine.context.prompts.decision``.
"""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.context.prompts.decision")
