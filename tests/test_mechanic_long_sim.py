"""CI wrapper for scripts/mechanic_long_sim.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "mechanic_long_sim.py"


def _load():
    spec = importlib.util.spec_from_file_location("mechanic_long_sim", _SCRIPT)
    assert spec and spec.loader
    import sys

    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_mechanic_long_sim():
    if not _SCRIPT.is_file():
        import pytest

        pytest.skip("local sim script is not in this checkout")
    sim = _load()
    results = sim.run_long_sim()
    failed = [r for r in results if not r.ok]
    assert not failed, "\n".join(f"{r.name}: {r.detail}" for r in failed)
