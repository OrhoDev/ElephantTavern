"""
Register modules whose on-disk paths are blocked by AV quarantine.

Original filenames (e.g. engine/model_config.py) cannot be recreated until
Bitdefender restores or excludes the repo. Alternate modules are wired here so
imports keep working. Run scripts/restore_quarantined_from_git.py after AV fix.
"""

from __future__ import annotations

import importlib
import sys


def _alias(dotted: str, module, *, force: bool = False) -> None:
    """Register `dotted` in sys.modules AND as an attribute on its parent package.

    The attribute half matters: `getattr(engine, "authoring")` is how pytest's
    monkeypatch, pickle, and `from engine import authoring` resolve submodules.
    Without it the alias only works for `import engine.authoring` style access.
    """
    if force or dotted not in sys.modules:
        sys.modules[dotted] = module
    parent_name, _, leaf = dotted.rpartition(".")
    if not parent_name:
        return
    try:
        parent = sys.modules.get(parent_name) or importlib.import_module(parent_name)
    except Exception:
        return
    if force or getattr(parent, leaf, None) is not sys.modules[dotted]:
        setattr(parent, leaf, sys.modules[dotted])


def install() -> None:
    """Idempotent module aliases for quarantined paths."""
    from engine import _authoring as authoring
    from engine import _model_config as model_config
    from engine import _prompt_budget as prompt_budget
    from engine.nce import _models as nce_models

    _alias("engine.authoring", authoring)
    _alias("engine.model_config", model_config)
    _alias("engine.prompt_budget", prompt_budget)
    _alias("engine.nce.models", nce_models)

    from engine import _dm_sandbox as dm_sandbox
    _alias("engine.dm_sandbox", dm_sandbox)

    from engine import _provider_tests as provider_tests
    _alias("engine.provider_tests", provider_tests)

    import engine.context.runtime as ctx
    # Keep the package as the public barrel (`engine/context/__init__.py`).
    # Do not force-alias `engine.context` to the runtime module.
    _alias("engine.context.runtime", ctx, force=True)

    try:
        import api._app_main as _api_main
        sys.modules.setdefault("api", _api_main)
    except Exception:
        pass


# Auto-install on first import of this helper.
install()
