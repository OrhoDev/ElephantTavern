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


def test_merge_rejects_later_snapshot_after_rewind():
    live = {"turn_count": 3, "characters": [{"name": "A", "state": {"stats": {"hp": 50}}}]}
    snap = {"turn_count": 10, "characters": [{"name": "A", "state": {"stats": {"hp": 10}}}]}
    assert merge_character_roster_from_snapshot(live, snap, turn_no=10) is False
    assert live["characters"][0]["state"]["stats"]["hp"] == 50


def test_merge_copies_inventory_and_scene():
    live = {
        "turn_count": 3,
        "scene": "Old Hall",
        "characters": [
            {"name": "Jordan Reed", "state": {"stats": {"hp": 100}, "inventory": []}},
        ],
    }
    snap = {
        "turn_count": 3,
        "scene": "Crossing Gate",
        "characters": [
            {
                "name": "Jordan Reed",
                "state": {
                    "stats": {"hp": 100},
                    "inventory": [{"id": "bone-charm", "qty": 1}],
                },
            },
        ],
    }
    assert merge_character_roster_from_snapshot(live, snap, turn_no=3) is True
    assert live["scene"] == "Crossing Gate"
    assert live["characters"][0]["state"]["inventory"][0]["id"] == "bone-charm"


def test_merge_copies_companion_location_with_scene():
    live = {
        "turn_count": 3,
        "scene": "Ember Market",
        "characters": [
            {"name": "Ren Carver", "location": {"current": "Ember Market"}, "state": {}},
        ],
    }
    snap = {
        "turn_count": 3,
        "scene": "Apartment",
        "characters": [
            {"name": "Ren Carver", "location": {"current": "Apartment"}, "state": {}},
        ],
    }
    assert merge_character_roster_from_snapshot(live, snap, turn_no=3) is True
    assert live["scene"] == "Apartment"
    assert live["characters"][0]["location"]["current"] == "Apartment"


def test_merge_adds_spawned_npc():
    live = {
        "turn_count": 2,
        "user_character": "ren_carver",
        "characters": [{"name": "Ren Carver", "character_id": "ren_carver", "state": {}}],
    }
    snap = {
        "turn_count": 2,
        "characters": [
            {"name": "Ren Carver", "character_id": "ren_carver", "state": {}},
            {"name": "Mira Ashford", "character_id": "mira_ashford", "state": {}},
        ],
    }
    assert merge_character_roster_from_snapshot(live, snap, turn_no=2) is True
    names = {c["name"] for c in live["characters"]}
    assert names == {"Ren Carver", "Mira Ashford"}


def test_merge_removes_despawned_npc():
    live = {
        "turn_count": 3,
        "user_character": "ren_carver",
        "characters": [
            {"name": "Ren Carver", "character_id": "ren_carver", "state": {}},
            {"name": "Mira Ashford", "character_id": "mira_ashford", "state": {}},
        ],
    }
    snap = {
        "turn_count": 3,
        "characters": [{"name": "Ren Carver", "character_id": "ren_carver", "state": {}}],
    }
    assert merge_character_roster_from_snapshot(live, snap, turn_no=3) is True
    assert [c["name"] for c in live["characters"]] == ["Ren Carver"]


def test_merge_keeps_player_when_missing_from_snapshot():
    live = {
        "turn_count": 3,
        "user_character": "mira_ashford",
        "characters": [
            {"name": "Mira Ashford", "character_id": "mira_ashford", "state": {}},
            {"name": "Sera Voss", "character_id": "sera_voss", "state": {}},
        ],
    }
    snap = {
        "turn_count": 3,
        "characters": [{"name": "Sera Voss", "character_id": "sera_voss", "state": {}}],
    }
    assert merge_character_roster_from_snapshot(live, snap, turn_no=3) in (True, False)
    names = {c["name"] for c in live["characters"]}
    assert names == {"Mira Ashford", "Sera Voss"}


def test_merge_publishes_chrono_from_snapshot():
    live = {
        "turn_count": 6,
        "chrono": {"enabled": True, "day": 1, "minutes": 9 * 60},
        "characters": [{"name": "Ren Carver", "character_id": "ren_carver", "state": {}}],
    }
    snap = {
        "turn_count": 6,
        "chrono": {"enabled": True, "day": 8, "minutes": 9 * 60},
        "characters": [{"name": "Ren Carver", "character_id": "ren_carver", "state": {}}],
    }
    assert merge_character_roster_from_snapshot(live, snap, turn_no=6) is True
    assert live["chrono"]["day"] == 8
    assert live["chrono"] is not snap["chrono"]


def test_apply_vitals_delta_major_hit():
    char = {"name": "Jordan Reed", "state": {"stats": {"hp": 100, "max_hp": 100}}}
    changed, kinds = apply_vitals_delta(
        char,
        {"entity": "Jordan Reed", "impact_severity": "major", "ce_delta": 0},
        {},
    )
    assert changed is True
    assert "hp" in kinds
    assert 60 <= char["state"]["stats"]["hp"] <= 75
