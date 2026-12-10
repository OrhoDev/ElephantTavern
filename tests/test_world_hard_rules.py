"""World hard_rules.json authoring + SQLite sync for the referee."""

from __future__ import annotations

import json

from engine.memory_store import get_active_rules, get_entity_id_by_name
from engine.studio.world_authoring import (
    load_hard_rules,
    normalize_hard_rules_list,
    save_hard_rules,
    sync_world_hard_rules_to_db,
)


def test_normalize_hard_rules_accepts_strings_and_objects():
    rows = normalize_hard_rules_list([
        "Characters cannot fly unless a technique grants flight.",
        {"id": "no-mind-read", "text": "NPCs cannot read minds unless a technique is active."},
        {"rule_text": "Characters cannot fly unless a technique grants flight."},  # dedupe
        {"text": "   "},
    ])
    assert len(rows) == 2
    assert rows[0]["text"].startswith("Characters cannot fly")
    assert rows[1]["id"] == "no-mind-read"


def test_normalize_truncates_to_300():
    long = "x" * 400
    rows = normalize_hard_rules_list([long])
    assert len(rows[0]["text"]) == 300


def test_save_load_and_sync_hard_rules(tmp_path, monkeypatch):
    world_id = "ruleworld"
    world_dir = tmp_path / "worlds" / world_id
    world_dir.mkdir(parents=True)
    (world_dir / "config.json").write_text(json.dumps({"world_name": "Rule World"}), encoding="utf-8")

    monkeypatch.setattr("engine.studio.world_authoring.WORLDS_DIR", tmp_path / "worlds")
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)

    saved = save_hard_rules(world_id, [
        {"id": "no-flight", "text": "Characters cannot fly unless a technique grants flight."},
        "Death is permanent; no resurrection without a named rite.",
    ])
    assert len(saved) == 2
    assert (world_dir / "hard_rules.json").is_file()

    loaded = load_hard_rules(world_id)
    assert loaded[0]["id"] == "no-flight"
    assert "Death is permanent" in loaded[1]["text"]

    eid = get_entity_id_by_name(world_id, world_id=world_id)
    assert eid is not None
    db_rules = get_active_rules("world", int(eid))
    assert len(db_rules) == 2

    # Pack replace: dropping a rule soft-deletes it in SQLite.
    save_hard_rules(world_id, [saved[0]])
    db_rules2 = get_active_rules("world", int(eid))
    assert len(db_rules2) == 1
    assert "fly" in db_rules2[0]["rule_text"]


def test_load_payload_does_not_migrate_legacy_hard_rules(tmp_path, monkeypatch):
    world_id = "migrate_rules"
    world_dir = tmp_path / "worlds" / world_id
    world_dir.mkdir(parents=True)
    cfg = {
        "world_name": "Migrate",
        "hard_rules": ["No time travel without a named ritual."],
    }
    (world_dir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    before = (world_dir / "config.json").read_bytes()

    monkeypatch.setattr("engine.studio.world_authoring.WORLDS_DIR", tmp_path / "worlds")
    monkeypatch.setattr("engine.studio.media_manager.WORLDS_DIR", tmp_path / "worlds")
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    monkeypatch.setattr("engine.character_storage.migrate_monolithic_if_needed", lambda: None)
    monkeypatch.setattr("engine.character_storage.list_world_character_ids", lambda _wid: [])

    rows = load_hard_rules(world_id)
    assert len(rows) == 1
    assert "time travel" in rows[0]["text"]
    assert not (world_dir / "hard_rules.json").exists()
    assert (world_dir / "config.json").read_bytes() == before

    from engine.studio.world_authoring import studio_world_payload

    payload = studio_world_payload(world_id)
    assert "time travel" in payload["hard_rules"][0]["text"]
    assert not (world_dir / "hard_rules.json").exists()
    assert (world_dir / "config.json").read_bytes() == before

    save_hard_rules(world_id, rows)
    assert (world_dir / "hard_rules.json").is_file()
    loaded_cfg = json.loads((world_dir / "config.json").read_text(encoding="utf-8"))
    assert "hard_rules" not in loaded_cfg
    assert loaded_cfg["world_name"] == "Migrate"


def test_sync_empty_clears_world_rules(tmp_path, monkeypatch):
    world_id = "clear_rules"
    world_dir = tmp_path / "worlds" / world_id
    world_dir.mkdir(parents=True)
    (world_dir / "config.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr("engine.studio.world_authoring.WORLDS_DIR", tmp_path / "worlds")
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)

    save_hard_rules(world_id, ["Rule A."])
    eid = get_entity_id_by_name(world_id, world_id=world_id)
    assert len(get_active_rules("world", int(eid))) == 1

    sync_world_hard_rules_to_db([], world_id=world_id)
    assert get_active_rules("world", int(eid)) == []
