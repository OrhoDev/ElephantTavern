"""Gauntlet scorecard SVG renderer."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_SCRIPT = ROOT / "scripts" / "render_gauntlet_scorecard.py"
if not _SCRIPT.is_file():
    import pytest

    pytest.skip(
        "local gauntlet renderer is not in this checkout",
        allow_module_level=True,
    )
_spec = importlib.util.spec_from_file_location(
    "render_gauntlet_scorecard",
    _SCRIPT,
)
assert _spec and _spec.loader
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
load_report = _mod.load_report
render_scorecard = _mod.render_scorecard


def test_scorecard_includes_counts_and_check_names():
    sample = Path(__file__).resolve().parent.parent / "docs" / "media" / "gauntlet-sample.json"
    svg = render_scorecard(load_report(sample), source_name=sample.name)
    assert 'aria-label="Ashfall gauntlet scorecard"' in svg
    assert "ElephantTavern" in svg
    assert 'fill="#141416"' in svg
    assert 'fill="#E4E4E7"' in svg
    assert ">6</text>" in svg
    assert ">0</text>" in svg
    assert ">1</text>" in svg
    assert "memory:watchword_in_retrieval" in svg
    assert "dm:secret_isolated" in svg
    assert "12/12 turns ok" in svg
    assert "Inter, system-ui" in svg
    assert "JetBrains Mono" in svg


def test_scorecard_escapes_check_names():
    svg = render_scorecard(
        {
            "summary": {"checks_ok": 0, "checks_fail": 1, "checks_warn": 0, "turns_ok": 0, "turns_total": 1},
            "checks": [{"name": "<leak>", "ok": False, "severity": "fail"}],
        }
    )
    assert "<leak>" not in svg
    assert "&lt;leak&gt;" in svg
