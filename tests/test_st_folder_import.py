"""SillyTavern data-folder scan (dry-run) and isolated import."""

from __future__ import annotations

from pathlib import Path

from engine.st_folder_import import LOSS_NOTES, import_st_folder, scan_st_folder

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "st_user_data"


def test_st_scan_fixture_tree_is_dry_run():
    preview = scan_st_folder(str(FIXTURE))
    assert preview["counts"]["cards"] == 1
    assert preview["counts"]["chats"] == 1
    assert preview["counts"]["lorebooks"] == 1
    assert preview["counts"]["personas"] == 1
    assert preview["cards"][0]["name"] == "Nyx"
    assert preview["chats"][0]["character_folder"] == "nyx"
    assert preview["lorebooks"][0]["entry_count"] >= 1
    assert preview["personas"][0]["name"] == "Jordan Reed"
    assert preview["loss"] == LOSS_NOTES
    src = Path("engine/st_folder_import.py").read_text(encoding="utf-8")
    assert "from api.state" not in src
    assert "import api.state" not in src
    assert "GAME_SESSION[" not in src


def test_st_import_fixture_isolated(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    for mod in (
        "engine.authoring",
        "engine.card_ingestor",
        "engine.character_storage",
        "engine.studio.world_authoring",
        "engine.studio.studio_character_import",
        "engine.studio.library_manager",
        "engine.studio.media_manager",
        "engine.dm_sandbox",
        "engine.catalog_resolve",
    ):
        monkeypatch.setattr(f"{mod}.WORLDS_DIR", worlds)

    sess_db = tmp_path / "saves" / "engine.db"
    sess_db.parent.mkdir()
    monkeypatch.setattr("engine.session_store.DB_PATH", sess_db)
    monkeypatch.setattr("engine.session_store._schema_ready", False)
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "saves" / "mem.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    from engine.memory_store import ensure_schema

    ensure_schema()

    from api.state import GAME_SESSION

    before = dict(GAME_SESSION)
    out = import_st_folder(str(FIXTURE), collision="rename", world_id="standalone")
    assert GAME_SESSION == before
    assert out["success"] is True
    assert out["counts"]["cards"] == 1
    assert out["counts"]["chats"] >= 1
    assert out["counts"]["lorebooks"] == 1
    assert out["counts"]["personas"] == 1
    assert out["cards"][0]["name"] == "Nyx"
    lib = tmp_path / "library" / "characters" / "nyx.json"
    assert lib.is_file()
    lore = worlds / "standalone" / "lorebooks"
    assert any(lore.glob("*.json"))
    assert out["loss"] == LOSS_NOTES
