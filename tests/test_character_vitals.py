"""Character vitals bootstrap for play UI."""

from __future__ import annotations

from engine.character_vitals import ensure_character_stats


def test_ensure_character_stats_fills_missing_on_state_without_stats():
    jordan = {
        "name": "Jordan Reed",
        "state": {
            "form": "base",
            "relationships": {},
            "conditions": [],
        },
        "inventory": [{"id": "hospital-pager", "qty": 1}],
    }
    ensure_character_stats(
        jordan,
        {
            "health_stat": "HP",
            "energy_stat": "Willpower",
            "base_max_health": 120,
            "base_max_energy": 80,
        },
    )
    stats = jordan["state"]["stats"]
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


def test_ensure_character_stats_clamps_imported_hp_to_system_max():
    row = {
        "name": "Imported",
        "state": {"stats": {"hp": 99999, "max_hp": 99999, "energy": 99999, "max_energy": 99999}},
    }
    ensure_character_stats(row, {"base_max_health": 100, "base_max_energy": 80})
    stats = row["state"]["stats"]
    assert stats["hp"] == 100
    assert stats["max_hp"] == 100
    assert stats["energy"] == 80
    assert stats["max_energy"] == 80


def test_ensure_character_stats_keeps_authored_values_under_cap():
    row = {
        "name": "Imported",
        "state": {"stats": {"hp": 80, "max_hp": 80, "energy": 40, "max_energy": 40}},
    }
    ensure_character_stats(row, {"base_max_health": 120, "base_max_energy": 100})
    assert row["state"]["stats"] == {
        "hp": 80,
        "max_hp": 80,
        "energy": 40,
        "max_energy": 40,
    }


def test_ensure_character_stats_trait_override_raises_the_cap():
    row = {
        "name": "Titan",
        "base_techniques": ["titan"],
        "state": {"stats": {"hp": 200, "max_hp": 99999, "energy": 40, "max_energy": 40}},
    }
    ensure_character_stats(
        row,
        {
            "base_max_health": 100,
            "base_max_energy": 50,
            "trait_overrides": {"titan": {"max_health": 250}},
        },
    )
    stats = row["state"]["stats"]
    assert stats["hp"] == 200
    assert stats["max_hp"] == 250
    assert stats["energy"] == 40
    assert stats["max_energy"] == 40
