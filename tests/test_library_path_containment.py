"""Path containment for library world configs, track files, and character imports."""

from __future__ import annotations

import json

import pytest
from fastapi import HTTPException

import engine.library.io as lib_io
from api.routers.library import (
    LibraryLinkBody,
    library_delete_item,
    library_delete_technique,
    library_delete_track,
    library_link_item,
    library_link_technique,
    library_link_track,
    library_unlink_item,
    library_unlink_technique,
    library_unlink_track,
)
from engine import character_storage as cs
from engine.library.bulk_import import import_library_characters, import_tracks_metadata
from engine.library.io import _save_world_config
from engine.library.techniques import link_technique, unlink_technique
from engine.library.tracks import delete_track, link_track, unlink_track


def test_world_config_rejects_path_escape(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    lib = tmp_path / "library"
    lib.mkdir()
    tech_file = lib / "techniques.json"
    tech_file.write_text(
        json.dumps({"ember": {"id": "ember", "name": "Ember", "used_by": []}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(lib_io, "WORLDS_DIR", worlds)
    monkeypatch.setattr(lib_io, "LIBRARY_DIR", lib)
    monkeypatch.setattr(lib_io, "TECHNIQUES_FILE", tech_file)

    with pytest.raises(ValueError):
        _save_world_config("../../library", {"tracks": ["x"]})
    with pytest.raises(ValueError) as engine_exc:
        link_technique("ember", world_id="../../library")
    with pytest.raises(HTTPException) as http_exc:
        library_link_technique("ember", LibraryLinkBody(world_id="../../library"))
    assert http_exc.value.status_code == 400
    assert http_exc.value.detail == str(engine_exc.value)
    with pytest.raises(ValueError) as unlink_exc:
        unlink_technique("ember", world_id="../../library")
    with pytest.raises(HTTPException) as unlink_http:
        library_unlink_technique("ember", LibraryLinkBody(world_id="../../library"))
    assert unlink_http.value.status_code == 400
    assert unlink_http.value.detail == str(unlink_exc.value)

    assert not (lib / "config.json").exists()
    assert not (tmp_path / "config.json").exists()
    assert list(worlds.iterdir()) == []
    saved = json.loads(tech_file.read_text(encoding="utf-8"))
    assert saved["ember"]["used_by"] == []

    _save_world_config("ash-fall", {"world_name": "Ash Fall"})
    written = worlds / "ash-fall" / "config.json"
    assert written.is_file()
    assert json.loads(written.read_text(encoding="utf-8"))["world_name"] == "Ash Fall"


def test_track_import_and_delete_reject_escape(tmp_path, monkeypatch):
    tracks = tmp_path / "tracks"
    tracks.mkdir()
    sibling = tmp_path / "techniques.json"
    sibling.write_text('{"keep": true}', encoding="utf-8")
    (tracks / "theme.mp3").write_bytes(b"ID3fake")
    meta = tracks / "metadata.json"
    meta.write_text(
        json.dumps(
            {
                "evil": {
                    "id": "evil",
                    "name": "Evil",
                    "file": "../techniques.json",
                    "tags": [],
                    "used_by": [],
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(lib_io, "TRACKS_DIR", tracks)
    monkeypatch.setattr(lib_io, "TRACKS_META_FILE", meta)

    out = import_tracks_metadata(
        {
            "sneak": {"name": "Sneak", "file": "../techniques.json"},
            "theme": {"name": "Theme", "file": "theme.mp3"},
        }
    )
    assert out["imported"] == ["theme"]
    assert out["rejected"] == ["sneak"]
    assert json.loads(sibling.read_text(encoding="utf-8")) == {"keep": True}

    with pytest.raises(ValueError) as engine_exc:
        delete_track("evil", force=True)
    with pytest.raises(HTTPException) as http_exc:
        library_delete_track("evil", force=True)
    assert http_exc.value.status_code == 400
    assert http_exc.value.detail == str(engine_exc.value)
    assert json.loads(sibling.read_text(encoding="utf-8")) == {"keep": True}
    saved = json.loads(meta.read_text(encoding="utf-8"))
    assert "evil" in saved
    assert "sneak" not in saved
    assert (tracks / "theme.mp3").is_file()

    deleted = delete_track("theme", force=True)
    assert deleted["deleted"] is True
    assert not (tracks / "theme.mp3").exists()
    assert sibling.is_file()
    assert json.loads(sibling.read_text(encoding="utf-8")) == {"keep": True}


def test_import_characters_rejects_path_keys(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    monkeypatch.setattr(cs, "WORLDS_DIR", worlds)

    out = import_library_characters(
        {
            "hero": {"name": "Hero"},
            "evil/../../x": {"name": "One"},
            "evil/../x": {"name": "Two"},
        }
    )
    assert out["imported"] == ["hero"]
    assert set(out["rejected"]) == {"evil/../../x", "evil/../x"}
    chars = tmp_path / "library" / "characters"
    assert sorted(p.name for p in chars.glob("*.json")) == ["hero.json"]
    assert not (chars / "evil_x.json").exists()


def test_link_routes_return_400_with_engine_message(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    lib = tmp_path / "library"
    tracks = lib / "tracks"
    tracks.mkdir(parents=True)
    (tracks / "theme.mp3").write_bytes(b"ID3fake")
    tech_file = lib / "techniques.json"
    tech_file.write_text(
        json.dumps({"ember": {"id": "ember", "name": "Ember", "used_by": []}}),
        encoding="utf-8",
    )
    items_file = lib / "items.json"
    items_file.write_text(
        json.dumps({"potion": {"id": "potion", "name": "Potion", "used_by": []}}),
        encoding="utf-8",
    )
    meta = tracks / "metadata.json"
    meta.write_text(
        json.dumps(
            {
                "theme": {
                    "id": "theme",
                    "name": "Theme",
                    "file": "theme.mp3",
                    "tags": [],
                    "used_by": [],
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(lib_io, "WORLDS_DIR", worlds)
    monkeypatch.setattr(lib_io, "LIBRARY_DIR", lib)
    monkeypatch.setattr(lib_io, "TECHNIQUES_FILE", tech_file)
    monkeypatch.setattr(lib_io, "ITEMS_FILE", items_file)
    monkeypatch.setattr(lib_io, "TRACKS_DIR", tracks)
    monkeypatch.setattr(lib_io, "TRACKS_META_FILE", meta)
    escape = LibraryLinkBody(world_id="../../library")

    with pytest.raises(ValueError) as link_exc:
        link_track("theme", world_id="../../library")
    with pytest.raises(HTTPException) as link_http:
        library_link_track("theme", escape)
    assert link_http.value.status_code == 400
    assert link_http.value.detail == str(link_exc.value)

    with pytest.raises(ValueError) as unlink_exc:
        unlink_track("theme", world_id="../../library")
    with pytest.raises(HTTPException) as unlink_http:
        library_unlink_track("theme", escape)
    assert unlink_http.value.status_code == 400
    assert unlink_http.value.detail == str(unlink_exc.value)

    from engine.library.items import link_item, unlink_item

    with pytest.raises(ValueError) as item_exc:
        unlink_item("potion", world_id="../../library")
    with pytest.raises(HTTPException) as item_http:
        library_unlink_item("potion", escape)
    assert item_http.value.status_code == 400
    assert item_http.value.detail == str(item_exc.value)

    with pytest.raises(ValueError) as link_item_exc:
        link_item("potion", world_id="../../library")
    with pytest.raises(HTTPException) as link_item_http:
        library_link_item("potion", escape)
    assert link_item_http.value.status_code == 400
    assert link_item_http.value.detail == str(link_item_exc.value)

    assert json.loads(tech_file.read_text(encoding="utf-8"))["ember"]["used_by"] == []
    assert json.loads(items_file.read_text(encoding="utf-8"))["potion"]["used_by"] == []
    assert json.loads(meta.read_text(encoding="utf-8"))["theme"]["used_by"] == []
    assert (tracks / "theme.mp3").is_file()
    assert list(worlds.iterdir()) == []
    assert not (lib / "config.json").exists()


def test_force_delete_routes_return_400_when_used_by_escapes(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    lib = tmp_path / "library"
    lib.mkdir()
    tech_file = lib / "techniques.json"
    tech_file.write_text(
        json.dumps(
            {"ember": {"id": "ember", "name": "Ember", "used_by": ["../../library"]}}
        ),
        encoding="utf-8",
    )
    items_file = lib / "items.json"
    items_file.write_text(
        json.dumps(
            {"potion": {"id": "potion", "name": "Potion", "used_by": ["../../library"]}}
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(lib_io, "WORLDS_DIR", worlds)
    monkeypatch.setattr(lib_io, "LIBRARY_DIR", lib)
    monkeypatch.setattr(lib_io, "TECHNIQUES_FILE", tech_file)
    monkeypatch.setattr(lib_io, "ITEMS_FILE", items_file)
    monkeypatch.setattr(lib_io, "TECHNIQUES_MEDIA_DIR", lib / "technique-icons")
    monkeypatch.setattr(lib_io, "ITEMS_MEDIA_DIR", lib / "item-icons")

    from engine.library.items import delete_item
    from engine.library.techniques import delete_technique

    with pytest.raises(ValueError) as tech_exc:
        delete_technique("ember", force=True)
    with pytest.raises(HTTPException) as tech_http:
        library_delete_technique("ember", force=True)
    assert tech_http.value.status_code == 400
    assert tech_http.value.detail == str(tech_exc.value)

    with pytest.raises(ValueError) as item_exc:
        delete_item("potion", force=True)
    with pytest.raises(HTTPException) as item_http:
        library_delete_item("potion", force=True)
    assert item_http.value.status_code == 400
    assert item_http.value.detail == str(item_exc.value)

    assert "ember" in json.loads(tech_file.read_text(encoding="utf-8"))
    assert "potion" in json.loads(items_file.read_text(encoding="utf-8"))
    assert list(worlds.iterdir()) == []
    assert not (lib / "config.json").exists()


def test_missing_technique_link_stays_404(tmp_path, monkeypatch):
    tech_file = tmp_path / "techniques.json"
    tech_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(lib_io, "TECHNIQUES_FILE", tech_file)
    with pytest.raises(HTTPException) as ei:
        library_link_technique("missing", LibraryLinkBody(world_id="../../library"))
    assert ei.value.status_code == 404


def test_unexpected_link_error_is_not_mapped_to_400(monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("not a containment error")

    monkeypatch.setattr("engine.library_ops.link_technique", boom)
    with pytest.raises(RuntimeError, match="not a containment error"):
        library_link_technique("ember", LibraryLinkBody(world_id="ash-fall"))

    monkeypatch.setattr("engine.library_ops.link_item", boom)
    with pytest.raises(RuntimeError, match="not a containment error"):
        library_link_item("potion", LibraryLinkBody(world_id="ash-fall"))
