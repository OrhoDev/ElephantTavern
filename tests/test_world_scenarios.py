from engine.character_scenarios import normalize_scenario_preset_list
from engine.studio.world_authoring import load_scenarios, save_scenarios


def test_save_and_load_scenarios(tmp_path, monkeypatch):
    from engine.studio import world_authoring as wa

    world_id = "test_world"
    world_dir = tmp_path / "worlds" / world_id
    world_dir.mkdir(parents=True)
    (world_dir / "config.json").write_text('{"world_name": "Test"}', encoding="utf-8")

    monkeypatch.setattr(wa, "WORLDS_DIR", tmp_path / "worlds")

    saved = save_scenarios(world_id, [
        {"title": "Morning", "scenario": "Jack and Kim are at home packing to leave."},
        {"title": "Duplicate", "scenario": "Jack and Kim are at home packing to leave."},
    ])
    assert len(saved) == 1
    assert saved[0]["title"] == "Morning"

    loaded = load_scenarios(world_id)
    assert loaded == saved
    assert (world_dir / "scenarios.json").is_file()


def test_normalize_scenario_preset_list_wrapper():
    rows = normalize_scenario_preset_list({
        "scenarios": [
            {"title": "Road trip", "scenario": "They are loading the truck in the parking lot."},
        ],
    })
    assert rows[0]["title"] == "Road trip"
    assert "truck" in rows[0]["scenario"]
