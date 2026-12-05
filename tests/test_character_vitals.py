"""Character vitals bootstrap for play UI."""

from __future__ import annotations

from engine.character_vitals import ensure_character_stats


def test_ensure_character_stats_fills_missing_on_state_without_stats():
    jack = {
        "name": "Jordan Reed",
        "state": {
            "form": "base",
            "relationships": {},
            "conditions": [],
        },
        "inventory": [{"id": "hospital-pager", "qty": 1}],
    }
    ensure_character_stats(
        jack,
        {
            "health_stat": "HP",
            "energy_stat": "Willpower",
            "base_max_health": 120,
            "base_max_energy": 80,
        },
    )
    stats = jack["state"]["stats"]
    assert stats["hp"] == 120
    assert stats["max_hp"] == 120
    assert stats["energy"] == 80
    assert stats["max_energy"] == 80


def test_ensure_character_stats_preserves_existing_hp():
    row = {
        "name": "You",
        "state": {"stats": {"hp": 42, "max_hp": 100, "energy": 50, "max_energy": 100}},
    }
    ensure_character_stats(row, {"base_max_health": 100, "base_max_energy": 100})
    assert row["state"]["stats"]["hp"] == 42
