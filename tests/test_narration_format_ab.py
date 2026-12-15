"""Offline checks for narration format A/B harness."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "narration_ab" / "fixtures.json"


def test_fixtures_file_loads():
    meta = json.loads(FIXTURES.read_text(encoding="utf-8"))
    assert meta["version"] == 1
    assert len(meta["fixtures"]) >= 5


def test_offline_scorecard_script_runs():
    import subprocess
    import sys

    if not (ROOT / "scripts" / "narration_format_ab_offline.py").is_file():
        pytest.skip("local narration scorecard is not in this checkout")
    r = subprocess.run(
        [sys.executable, "scripts/narration_format_ab_offline.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr


def test_ab_builds_system_and_user_prompt():
    if not (ROOT / "scripts" / "narration_format_ab.py").is_file():
        pytest.skip("local narration scorecard is not in this checkout")
    from scripts.narration_format_ab import (
        _build_user_prompt,
        _fixture_roster,
        _load_fixtures,
        _system_for_variant,
    )

    meta = _load_fixtures(FIXTURES)
    row = meta["fixtures"][0]
    roster = _fixture_roster(meta, row)
    user = _build_user_prompt(row, meta)
    assert "<user_action>" in user
    tagged = _system_for_variant("tagged", meta, roster)
    screenplay = _system_for_variant("screenplay", meta, roster)
    assert "roster element tags" in tagged
    assert 'Name: "Spoken words here."' in screenplay
    assert tagged != screenplay
