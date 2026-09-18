"""Compatibility shim — implementation lives in ``engine.provider_json_schema``.

Narration structured request/stream helpers remain in
``engine.llm_router.structured_output`` (different module, different job).
"""

from engine.provider_json_schema import *  # noqa: F401,F403
from engine import provider_json_schema as _impl

__all__ = [name for name in dir(_impl) if not name.startswith("__")]
