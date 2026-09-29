"""Compatibility alias — ``engine.context.prompts.blocks``."""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("engine.context.prompts.blocks")
