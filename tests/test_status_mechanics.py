"""Status mechanics — catalog-driven ticks / blockers."""

from __future__ import annotations

import pytest

from engine.status_mechanics import (
    apply_status_to_character,
    normalize_mechanics,
    resolve_mechanics,
    status_blocks_techniques,
    tick_character_statuses,
)


def test_normalize_mechanics_safe_defaults():
    m = normalize_mechanics(None)
    assert m["block_techniques"] is False
    assert m["tick"] is None
    assert m["auto_expire"] is True
    assert m["duration_default"] == 3


def test_normalize_mechanics_tick_and_until_cleared():
    m = normalize_mechanics({
        "block_techniques": True,
        "tick": {"mode": "lose", "amount": 7, "stat": "energy"},
        "auto_expire": False,
        "duration_default": 99,
    })
    assert m["block_techniques"] is True
    assert m["tick"] == {"mode": "lose", "amount": 7, "stat": "energy"}
    assert m["auto_expire"] is False
    assert m["duration_default"] is None


def test_legacy_blocker_and_dot(monkeypatch):
    import engine.status_mechanics as sm

    monkeypatch.setattr(sm, "lookup_status_entry", lambda _k: None)
    assert resolve_mechanics("Stunned")["block_techniques"] is True
    assert resolve_mechanics("poisoned")["tick"]["amount"] == 10
    assert status_blocks_techniques({"Stunned": 2}) == "Stunned"
    assert status_blocks_techniques({"Bleeding": 2}) is None


def test_tick_character_applies_dot_and_expires(tmp_path, monkeypatch):
    import engine.library_io as lib_io
    import engine.library_ops as ops

    status_file = tmp_path / "status.json"
    status_dir = tmp_path / "status"
    monkeypatch.setattr(ops, "STATUS_FILE", status_file)
    monkeypatch.setattr(ops, "STATUS_MEDIA_DIR", status_dir)
    monkeypatch.setattr(lib_io, "STATUS_FILE", status_file)
    monkeypatch.setattr(lib_io, "STATUS_MEDIA_DIR", status_dir)
    status_file.write_text("{}", encoding="utf-8")
    status_dir.mkdir(parents=True, exist_ok=True)

    created = ops.create_status_effect({
        "name": "Ash Lung",
        "description": "Cough",
        "mechanics": {
            "block_techniques": False,
            "tick": {"mode": "lose", "amount": 4, "stat": "hp"},
            "duration_default": 2,
            "auto_expire": True,
        },
    })
    assert created["mechanics"]["tick"]["amount"] == 4

    char = {
        "name": "Mira",
        "state": {
            "stats": {"hp": 40, "max_hp": 40, "energy": 10, "max_energy": 10},
            "status_effects": {},
            "conditions": [],
        },
    }
    key, turns = apply_status_to_character(char, "Ash Lung")
    assert key == "Ash Lung"
    assert turns == 2
    assert char["state"]["status_effects"]["Ash Lung"] == 2

    tick_character_statuses(char)
    assert char["state"]["stats"]["hp"] == 36
    assert char["state"]["status_effects"]["Ash Lung"] == 1

    tick_character_statuses(char)
    assert char["state"]["stats"]["hp"] == 32
    assert "Ash Lung" not in char["state"]["status_effects"]


def test_catalog_blocker_and_adjust(tmp_path, monkeypatch):
    import engine.library_io as lib_io
    import engine.library_ops as ops

    status_file = tmp_path / "status.json"
    status_dir = tmp_path / "status"
    monkeypatch.setattr(ops, "STATUS_FILE", status_file)
    monkeypatch.setattr(ops, "STATUS_MEDIA_DIR", status_dir)
    monkeypatch.setattr(lib_io, "STATUS_FILE", status_file)
    monkeypatch.setattr(lib_io, "STATUS_MEDIA_DIR", status_dir)
    status_file.write_text("{}", encoding="utf-8")
    status_dir.mkdir(parents=True, exist_ok=True)

    ops.create_status_effect({
        "name": "Locked Aura",
        "mechanics": {
            "block_techniques": True,
            "adjust": {"stat": "energy", "delta": -3},
            "auto_expire": True,
            "duration_default": 1,
        },
    })

    char = {
        "name": "Ren",
        "state": {
            "stats": {"hp": 20, "max_hp": 20, "energy": 10, "max_energy": 10},
            "status_effects": {},
            "conditions": [],
        },
    }
    apply_status_to_character(char, "Locked Aura")
    assert char["state"]["stats"]["energy"] == 7
    assert status_blocks_techniques(char["state"]["status_effects"]) == "Locked Aura"

    tick_character_statuses(char)
    assert "Locked Aura" not in char["state"]["status_effects"]
    assert char["state"]["stats"]["energy"] == 10  # adjust reversed on expiry


def test_until_cleared_does_not_expire(tmp_path, monkeypatch):
    import engine.library_io as lib_io
    import engine.library_ops as ops

    status_file = tmp_path / "status.json"
    status_dir = tmp_path / "status"
    monkeypatch.setattr(ops, "STATUS_FILE", status_file)
    monkeypatch.setattr(ops, "STATUS_MEDIA_DIR", status_dir)
    monkeypatch.setattr(lib_io, "STATUS_FILE", status_file)
    monkeypatch.setattr(lib_io, "STATUS_MEDIA_DIR", status_dir)
    status_file.write_text("{}", encoding="utf-8")
    status_dir.mkdir(parents=True, exist_ok=True)

    ops.create_status_effect({
        "name": "Ash Mark",
        "mechanics": {"auto_expire": False, "block_techniques": False},
    })
    char = {
        "name": "A",
        "state": {"stats": {"hp": 10, "max_hp": 10}, "status_effects": {}, "conditions": []},
    }
    _, turns = apply_status_to_character(char, "Ash Mark", duration=5)
    assert turns == -1
    tick_character_statuses(char)
    tick_character_statuses(char)
    assert char["state"]["status_effects"]["Ash Mark"] == -1


def test_bleeding_tick_to_zero_leaves_incapacitated_and_bleeding(monkeypatch):
    import engine.status_mechanics as sm

    monkeypatch.setattr(sm, "lookup_status_entry", lambda _k: None)
    char = {
        "name": "Ice",
        "state": {
            "stats": {"hp": 3, "max_hp": 20},
            "status_effects": {"Bleeding": -1},
            "conditions": ["Bleeding"],
        },
    }
    tick_character_statuses(char)
    assert char["state"]["stats"]["hp"] == 0
    assert char["state"]["conditions"] == ["Bleeding", "Incapacitated"]
    assert "Bleeding" in char["state"]["status_effects"]

    living = {
        "name": "Mira",
        "state": {
            "stats": {"hp": 8, "max_hp": 20},
            "status_effects": {"Bleeding": -1},
            "conditions": ["Bleeding", "Incapacitated"],
        },
    }
    tick_character_statuses(living)
    assert living["state"]["stats"]["hp"] == 3
    assert living["state"]["conditions"] == ["Bleeding"]
    assert "Bleeding" in living["state"]["status_effects"]


@pytest.mark.parametrize("delta, start, during", [(-20, 5, 0), (20, 100, 100), (-20, 60, 40)])
@pytest.mark.parametrize("cleared", [True, False])
def test_an_adjust_gives_back_only_what_it_took(monkeypatch, delta, start, during, cleared):
    import engine.status_mechanics as sm

    entry = {"id": "hexed", "name": "Hexed", "mechanics": {"adjust": {"stat": "hp", "delta": delta}, "duration_default": 1}}
    monkeypatch.setattr(sm, "lookup_status_entry", lambda _k: entry)
    char = {"name": "Ren", "state": {"stats": {"hp": start, "max_hp": 100}, "status_effects": {}, "conditions": []}}
    apply_status_to_character(char, "Hexed")
    assert char["state"]["stats"]["hp"] == during
    assert ("Incapacitated" in char["state"]["conditions"]) == (during == 0)
    if cleared:
        sm.remove_status_from_character(char, "Hexed")
    else:
        tick_character_statuses(char)
    assert char["state"]["stats"]["hp"] == start
    assert char["state"]["conditions"] == []
    assert "status_adjusted" not in char["state"]
