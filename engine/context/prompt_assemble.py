"""Compatibility alias — ``engine.context.prompts.assemble``."""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.context.prompts.assemble")
