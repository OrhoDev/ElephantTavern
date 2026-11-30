"""Attached bars clamp, drop unknown keys, and pick a band from the number."""

from types import SimpleNamespace

from engine.resource_bars import (
    apply_resource_attribute,
    clamp_resource_value,
    select_band,
    sync_resource_bars_into_context,
)


CORRUPTION = {
    "id": "corruption",
    "name": "Corruption",
    "stat_key": "corruption",
    "minimum": 0,
    "maximum": 100,
    "start": 0,
    "color": "#6b2d5b",
    "bands": [
        {"min": 0, "max": 30, "caption": "Steady", "instruction": "Still choosing."},
        {"min": 70, "max": 100, "caption": "Lost", "instruction": "Speech slurs."},
    ],
}


def test_select_band_uses_committed_value():
    bands = CORRUPTION["bands"]
    assert select_band(10, bands)["caption"] == "Steady"
    assert select_band(80, bands)["caption"] == "Lost"
    assert select_band(50, bands) is None


def test_clamp_and_unknown_key(monkeypatch):
    assert clamp_resource_value(CORRUPTION, 500) == 100
    assert clamp_resource_value(CORRUPTION, "nope") is None

    monkeypatch.setattr("engine.library.bars.get_bar", lambda bar_id: CORRUPTION if bar_id == "corruption" else None)
    character = {"name": "Ren", "state": {"stats": {"corruption": 10, "max_corruption": 100}}}
    ctx = {
        "characters": [character],
        "state_manager": SimpleNamespace(config={"resource_bars": ["corruption", "ammo"]}),
    }

    unknown = {"entity": "Ren", "new_value": 40}
    assert apply_resource_attribute(unknown, "resources.ammo", ctx) is False
    assert unknown["flag"] == "resource_not_attached"
    assert character["state"]["stats"]["corruption"] == 10

    applied = {"entity": "Ren", "new_value": 500}
    assert apply_resource_attribute(applied, "resources.corruption", ctx) is True
    assert applied["new_value"] == 100
    assert character["state"]["stats"]["corruption"] == 100
    assert character["state"]["resource_captions"]["corruption"] == "Lost"

    text = {"entity": "Ren", "new_value": "later"}
    assert apply_resource_attribute(text, "resources.corruption", ctx) is False
    assert text["flag"] == "resource_not_numeric"


def test_sync_resource_bars_fills_live_roster(monkeypatch):
    monkeypatch.setattr(
        "engine.library.bars.get_bar",
        lambda bar_id: CORRUPTION if bar_id == "corruption" else None,
    )
    character = {
        "name": "Ren",
        "state": {"stats": {"hp": 40, "max_hp": 40, "energy": 20, "max_energy": 20}},
    }
    ctx = {
        "characters": [character],
        "state_manager": SimpleNamespace(
            config={
                "resource_bars": ["corruption"],
                "system_math": {"health_stat": "HP", "energy_stat": "Energy"},
            }
        ),
    }
    assert sync_resource_bars_into_context(ctx) == 1
    stats = character["state"]["stats"]
    assert stats["corruption"] == 0
    assert stats["max_corruption"] == 100
    assert character["state"]["resource_captions"]["corruption"] == "Steady"
