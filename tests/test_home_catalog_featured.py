"""Home catalog exposes featured demo worlds."""

import pytest

from engine.home_catalog import build_home_catalog


def test_ashfall_crossing_featured_when_present():
    cat = build_home_catalog()
    worlds = cat.get("worlds") or []
    ashfall = next((w for w in worlds if w.get("id") == "ashfall_crossing"), None)
    if ashfall is None:
        pytest.skip("ashfall_crossing not in workspace")
    assert ashfall.get("featured") is True
    assert ashfall.get("demo_persona_id") == "jordan_reed"
    assert ashfall.get("default_scene") == "Crossing Gate"
