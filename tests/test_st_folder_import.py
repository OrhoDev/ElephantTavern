"""SillyTavern data-folder scan (dry-run) and isolated import."""

from __future__ import annotations

import json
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
    plugin = FIXTURE / "extensions" / "st-memory-enhancement" / "index.js"
    assert plugin.is_file()
    blob = " ".join(
        str(row.get("path") or "")
        for kind in ("cards", "chats", "lorebooks", "personas")
        for row in preview[kind]
    )
    assert "st-memory-enhancement" not in blob
    assert "PLUGIN_SHOULD_NOT_IMPORT" not in blob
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
    imported_text = lib.read_text(encoding="utf-8")
    assert "PLUGIN_SHOULD_NOT_IMPORT" not in imported_text
    assert "st-memory-enhancement" not in imported_text


_LORE_SENTENCE = "THE_GATE_RUMOR_ONLY_IN_WORLDINFO"
_REGEX_FIND = "FIND_TOKEN_REX_ALLEY"
_REGEX_REPLACE = "REPLACED_TOKEN_SHOULD_NOT_APPLY"


def _isolate_import_dirs(tmp_path, monkeypatch):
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
    return worlds


def _write_lore_and_regex_user(root: Path) -> None:
    """World Info file plus a card that carries regex scripts. No extensions folder."""
    (root / "worlds").mkdir(parents=True)
    (root / "characters").mkdir()
    (root / "worlds" / "gate-rumor.json").write_text(
        json.dumps(
            {
                "name": "Gate rumor",
                "entries": {
                    "0": {
                        "uid": 0,
                        "key": ["gate", "rumor"],
                        "comment": "Gate rumor",
                        "content": _LORE_SENTENCE,
                        "constant": False,
                        "order": 100,
                        "disable": False,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    (root / "characters" / "rex.json").write_text(
        json.dumps(
            {
                "spec": "chara_card_v2",
                "spec_version": "2.0",
                "data": {
                    "name": "Rex",
                    "description": f"Rex waits at {_REGEX_FIND}.",
                    "personality": "Quiet",
                    "scenario": "Gate",
                    "first_mes": "Rex nods.",
                    "extensions": {
                        "regex_scripts": [
                            {
                                "scriptName": "swap alley token",
                                "findRegex": _REGEX_FIND,
                                "replaceString": _REGEX_REPLACE,
                                "placement": [1, 2],
                            }
                        ]
                    },
                },
            }
        ),
        encoding="utf-8",
    )


def test_world_info_imports_and_card_regex_does_not_run(tmp_path, monkeypatch):
    user = tmp_path / "st-user"
    _write_lore_and_regex_user(user)
    worlds = _isolate_import_dirs(tmp_path, monkeypatch)

    preview = scan_st_folder(str(user))
    assert preview["counts"]["cards"] == 1
    assert preview["counts"]["lorebooks"] == 1
    assert preview["counts"]["chats"] == 0
    assert preview["cards"][0]["name"] == "Rex"
    lore_src = Path(preview["lorebooks"][0]["path"]).read_text(encoding="utf-8")
    assert _LORE_SENTENCE in lore_src

    from api.state import GAME_SESSION

    before = dict(GAME_SESSION)
    out = import_st_folder(str(user), collision="rename", world_id="standalone")
    assert GAME_SESSION == before
    assert out["success"] is True
    assert out["counts"]["cards"] == 1
    assert out["counts"]["lorebooks"] == 1
    assert out["cards"][0]["name"] == "Rex"

    written = list((worlds / "standalone" / "lorebooks").glob("*.json"))
    assert written
    lore_text = "\n".join(path.read_text(encoding="utf-8") for path in written)
    assert _LORE_SENTENCE in lore_text

    lib = tmp_path / "library" / "characters" / "rex.json"
    assert lib.is_file()
    saved = json.loads(lib.read_text(encoding="utf-8"))
    body = " ".join(
        str(saved.get(key) or "")
        for key in ("description", "appearance", "background", "scenario", "first_message")
    )
    assert _REGEX_FIND in body
    assert _REGEX_REPLACE not in body
    assert _REGEX_REPLACE not in lore_text
    without_raw = {key: value for key, value in saved.items() if key != "original_card"}
    assert "regex_scripts" not in json.dumps(without_raw)
    raw = saved.get("original_card")
    if isinstance(raw, dict):
        blob = json.dumps(raw)
        assert "regex_scripts" in blob
        assert _REGEX_REPLACE in blob
