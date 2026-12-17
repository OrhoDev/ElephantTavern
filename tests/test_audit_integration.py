"""CI wrapper for scripts/audit_integration.py beats."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_SCRIPT = _ROOT / "scripts" / "audit_integration.py"
_SIM = _ROOT / "scripts" / "simulate_state_pipeline.py"


def _load_audit():
    spec = importlib.util.spec_from_file_location("audit_integration", _SCRIPT)
    assert spec and spec.loader
    import sys

    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.skipif(
    not _SIM.is_file(),
    reason="scripts/simulate_state_pipeline.py is local-lab only (gitignored)",
)
def test_backend_integration_audit_beats():
    audit = _load_audit()
    results = audit.run_all_beats()
    failed = [r for r in results if not r.ok]
    assert not failed, "\n".join(f"{r.name}: {r.detail}" for r in failed)
