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
    assert saved[0]["first_message"] == "Jack and Kim are at home packing to leave."
    assert saved[0]["context"] == "Jack and Kim are at home packing to leave."

    loaded = load_scenarios(world_id)
    assert loaded == saved
    assert (world_dir / "scenarios.json").is_file()
    on_disk = (world_dir / "scenarios.json").read_text(encoding="utf-8")
    assert "first_message" in on_disk
    assert '"scenario"' not in on_disk


def test_save_and_load_scenarios_keeps_location_and_characters(tmp_path, monkeypatch):
    from engine.studio import world_authoring as wa

    world_id = "test_world"
    world_dir = tmp_path / "worlds" / world_id
    world_dir.mkdir(parents=True)
    (world_dir / "config.json").write_text('{"world_name": "Test"}', encoding="utf-8")
    monkeypatch.setattr(wa, "WORLDS_DIR", tmp_path / "worlds")

    saved = wa.save_scenarios(world_id, [
        {
            "title": "Gate",
            "scenario": "Ash at the booth.",
            "location": "Crossing Gate",
            "characters": ["Guild Officer Kesh", "mira_ashford"],
            "unknown_key": "ignored",
        },
        {
            "title": "Empty extras",
            "scenario": "Just prose.",
            "location": "  ",
            "characters": [],
        },
    ])
    assert saved[0]["location"] == "Crossing Gate"
    assert saved[0]["characters"] == ["Guild Officer Kesh", "mira_ashford"]
    assert "unknown_key" not in saved[0]
    assert "location" not in saved[1]
    assert "characters" not in saved[1]
    assert wa.load_scenarios(world_id) == saved


def test_normalize_scenario_preset_list_wrapper():
    rows = normalize_scenario_preset_list({
        "scenarios": [
            {"title": "Road trip", "scenario": "They are loading the truck in the parking lot."},
        ],
    })
    assert rows[0]["title"] == "Road trip"
    assert "truck" in rows[0]["scenario"]


def test_pack_scenarios_include_location_and_cast():
    ash = load_scenarios("ashfall_crossing")
    gate = next(row for row in ash if row["title"] == "Ash Arrives")
    assert gate["location"] == "Crossing Gate"
    assert gate["characters"] == ["Guild Officer Kesh"]

    scott = load_scenarios("scott_pilgrim")
    chaos = next(row for row in scott if row["title"] == "Chaos Theatre After Hours")
    assert chaos["location"] == "Chaos Theatre"
    assert "Gideon Graves" in chaos["characters"]
    assert "Ramona Flowers" in chaos["characters"]
