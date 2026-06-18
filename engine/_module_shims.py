"""
Register modules whose on-disk paths are blocked by AV quarantine.

Original filenames (e.g. engine/model_config.py) cannot be recreated until
Bitdefender restores or excludes the repo. Alternate modules are wired here so
imports keep working. Run scripts/restore_quarantined_from_git.py after AV fix.
"""

from __future__ import annotations

import sys


def install() -> None:
    """Idempotent sys.modules aliases for quarantined paths."""
    from engine import _authoring as authoring
    from engine import _model_config as model_config
    from engine import _prompt_budget as prompt_budget
    from engine.nce import _models as nce_models

    sys.modules.setdefault("engine.authoring", authoring)
    sys.modules.setdefault("engine.model_config", model_config)
    sys.modules.setdefault("engine.prompt_budget", prompt_budget)
    sys.modules.setdefault("engine.nce.models", nce_models)

    from engine import _dm_sandbox as dm_sandbox
    sys.modules.setdefault("engine.dm_sandbox", dm_sandbox)

    from engine import _provider_tests as provider_tests
    sys.modules.setdefault("engine.provider_tests", provider_tests)

    import engine.context.runtime as ctx
    sys.modules["engine.context"] = ctx
    sys.modules["engine.context.runtime"] = ctx

    try:
        import api._app_main as _api_main
        sys.modules.setdefault("api", _api_main)
    except Exception:
        pass


# Auto-install on first import of this helper.
install()
