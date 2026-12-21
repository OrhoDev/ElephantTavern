"""World lore section merge and schema normalization."""

import json
from pathlib import Path

from engine.studio.world_authoring import merge_world_lore_sections, normalize_character_schema


def test_normalize_character_schema_object():
    rows = normalize_character_schema({
        "level": "number",
        "band_affiliation": "string",
    })
    assert len(rows) == 2
    assert rows[0]["name"] == "level"
    assert rows[0]["type"] == "number"


def test_merge_world_lore_sections_writes_top_level_keys(tmp_path, monkeypatch):
    import engine.studio.world_authoring as wa

    monkeypatch.setattr(wa, "WORLDS_DIR", tmp_path)
    wid = "demo"
    (tmp_path / wid).mkdir()
    (tmp_path / wid / "config.json").write_text("{}", encoding="utf-8")

    merge_world_lore_sections(
        wid,
        {
            "setting": "Ashfall in winter.",
            "factions": "1. Free Company\n2. Guild Wardens",
        },
        intro_message="Snow falls.",
    )

    data = json.loads((tmp_path / wid / "world.json").read_text(encoding="utf-8"))
    assert data["intro_message"] == "Snow falls."
    assert data["setting"] == "Ashfall in winter."
    assert "factions" in data
    assert "sections" not in data


def test_merge_world_lore_sections_keeps_unknown_string_keys(tmp_path, monkeypatch):
    import engine.studio.world_authoring as wa

    monkeypatch.setattr(wa, "WORLDS_DIR", tmp_path)
    wid = "demo"
    (tmp_path / wid).mkdir()
    (tmp_path / wid / "world.json").write_text(
        json.dumps({
            "setting": "Old setting.",
            "author_note": "Keep this hand edit.",
            "world_name": "Demo",
            "nested": {"ok": True},
        }),
        encoding="utf-8",
    )

    merge_world_lore_sections(wid, {"setting": "New setting."}, intro_message="Hi.")

    data = json.loads((tmp_path / wid / "world.json").read_text(encoding="utf-8"))
    assert data["setting"] == "New setting."
    assert data["intro_message"] == "Hi."
    assert data["author_note"] == "Keep this hand edit."
    assert data["world_name"] == "Demo"
    assert data["nested"] == {"ok": True}


def test_world_lore_includes_imported_lorebook(tmp_path, monkeypatch):
    import api.routers.catalog as catalog

    world = tmp_path / "worlds" / "demo"
    (world / "lorebooks").mkdir(parents=True)
    (world / "world.json").write_text('{"setting": "A city by the gate."}', encoding="utf-8")
    (world / "lorebooks" / "notes.json").write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "name": "Old Gate",
                        "content": "The road runs to [[A City By The Gate]] and stops.",
                        "enabled": True,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(catalog, "_PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(catalog, "_validate_world_slug", lambda slug: slug)
    out = catalog.get_world_lore("demo")
    imported = next(row for row in out["entries"] if row["title"] == "Old Gate")
    assert imported["category"] == "Imported"
    assert "Old Gate" in imported["preview"] or "road" in imported["body"]
    assert len(imported["preview"]) <= 400
