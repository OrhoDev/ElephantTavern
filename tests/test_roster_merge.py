from engine.roster_merge import merge_character_roster_from_snapshot
from engine.vitals_apply import apply_vitals_delta


def test_merge_character_stats_from_snapshot():
    live = {
        "turn_count": 3,
        "characters": [
            {"name": "Jordan Reed", "state": {"stats": {"hp": 100, "max_hp": 100}}},
        ],
    }
    snap = {
        "turn_count": 3,
        "characters": [
            {"name": "Jordan Reed", "state": {"stats": {"hp": 70, "max_hp": 100}, "conditions": ["concussion"]}},
        ],
    }
    assert merge_character_roster_from_snapshot(live, snap) is True
    assert live["characters"][0]["state"]["stats"]["hp"] == 70
    assert "concussion" in live["characters"][0]["state"]["conditions"]


def test_merge_rejects_stale_snapshot_turn():
    live = {"turn_count": 5, "characters": [{"name": "A", "state": {"stats": {"hp": 50}}}]}
    snap = {"turn_count": 4, "characters": [{"name": "A", "state": {"stats": {"hp": 10}}}]}
    assert merge_character_roster_from_snapshot(live, snap, turn_no=4) is False
    assert live["characters"][0]["state"]["stats"]["hp"] == 50


def test_apply_vitals_delta_major_hit():
    char = {"name": "Jordan Reed", "state": {"stats": {"hp": 100, "max_hp": 100}}}
    changed, kinds = apply_vitals_delta(
        char,
        {"entity": "Jordan Reed", "impact_severity": "major", "ce_delta": 0},
        {},
    )
    assert changed is True
    assert "hp" in kinds
    assert char["state"]["stats"]["hp"] == 70
