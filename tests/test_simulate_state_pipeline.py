"""CI wrapper for scripts/simulate_state_pipeline.py beats."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "simulate_state_pipeline.py"


def _load_sim():
    spec = importlib.util.spec_from_file_location("simulate_state_pipeline", _SCRIPT)
    assert spec and spec.loader
    import sys

    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_state_pipeline_simulation_beats():
    if not _SCRIPT.is_file():
        import pytest

        pytest.skip("local sim script is not in this checkout")
    sim = _load_sim()
    results = sim.run_all_beats()
    failed = [r for r in results if not r.ok]
    assert not failed, "\n".join(f"{r.name}: {r.detail}" for r in failed)
