"""Studio world save API - lore_sections body validation."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

import api as api_mod


def _client():
    return TestClient(api_mod.app)


def test_studio_world_save_lore_sections(tmp_path, monkeypatch):
    from engine.studio import world_authoring as wa

    monkeypatch.setattr(wa, "WORLDS_DIR", tmp_path)
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "config.json").write_text("{}", encoding="utf-8")

    r = _client().post(
        "/api/studio/world/save",
        json={
            "world_id": "demo",
            "lore_sections": [
                {"key": "setting", "text": "Test setting prose."},
                {"key": "factions", "text": "Test factions."},
            ],
            "intro_message": "Welcome.",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "saved"
    data = json.loads((tmp_path / "demo" / "world.json").read_text(encoding="utf-8"))
    assert data["setting"] == "Test setting prose."
    assert data["intro_message"] == "Welcome."


def test_studio_world_save_body_model_import():
    body = api_mod.StudioWorldSaveBody.model_validate(
        {
            "world_id": "ashfall_crossing",
            "lore_sections": [{"key": "physics", "text": "Rules of combat."}],
        }
    )
    assert body.lore_sections is not None
    assert body.lore_sections[0].key == "physics"


def test_damage_ranges_are_saved_with_the_world(tmp_path, monkeypatch):
    from engine.studio import world_authoring as wa

    monkeypatch.setattr(wa, "WORLDS_DIR", tmp_path)
    (tmp_path / "demo").mkdir()
    cfg = tmp_path / "demo" / "config.json"
    cfg.write_text(json.dumps({"system_math": {"health_stat": "HP", "damage_tiers": {"minor": 5, "fatal": None}}}), encoding="utf-8")

    sent = {"medium": [20, 12], "major": "lots"}
    r = _client().post("/api/studio/world/settings", json={"world_id": "demo", "system_math": {"damage_tiers": sent}})
    assert r.status_code == 200, r.text
    saved = json.loads(cfg.read_text(encoding="utf-8"))["system_math"]
    assert saved == {"health_stat": "HP", "damage_tiers": {"minor": 5, "fatal": None, "medium": [12, 20]}}
