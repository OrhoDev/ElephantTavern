"""Unit checks for ElephantTavern character import helpers."""

import pytest

from engine.studio.studio_character_import import (
    card_to_character,
    extract_chara_from_png,
    normalize_card,
)


def test_normalize_v2_flat():
    v2_raw = {
        "name": "Test",
        "description": "A warrior",
        "personality": "Brave",
        "first_mes": "Hello",
    }
    norm = normalize_card(v2_raw)
    assert norm["name"] == "Test"
    assert norm["first_message"] == "Hello"
    assert norm["source_format"] == "V2"


def test_normalize_v3_wrap():
    v3_raw = {"spec": "chara_card_v3", "data": {"name": "Test", "description": "A wizard"}}
    norm = normalize_card(v3_raw)
    assert norm["name"] == "Test"
    assert norm["description"] == "A wizard"
    assert norm["source_format"] == "chara_card_v3"


def test_card_to_character_merge():
    n = normalize_card({"name": "X", "description": "big", "personality": "", "scenario": "", "tags": [], "spec": "V2"})
    c = card_to_character(n)
    assert c["name"] == "X"
    assert "big" in c["background"]
    assert c["source"].startswith("Imported from SillyTavern")


def test_extract_png_rejects_random_bytes():
    assert extract_chara_from_png(b"not a png") is None


def test_extract_png_reads_minimal_placeholder(monkeypatch):
    """
    Monkeypatch PNG reader — real card tests need a fixture file; structural check only.
    """
    monkeypatch.setattr(
        "engine.studio.studio_character_import.read_character_card_png",
        lambda b: {"name": "Patched", "description": "", "personality": ""},
    )
    png_header = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
    d = extract_chara_from_png(png_header)
    assert d is not None
    assert d.get("name") == "Patched"


def _patch_worlds_dir(monkeypatch, worlds_root):
    for mod in (
        "engine.authoring",
        "engine.card_ingestor",
        "engine.studio.world_authoring",
    ):
        monkeypatch.setattr(f"{mod}.WORLDS_DIR", worlds_root)


def test_import_world_scaffold_creates_imported(tmp_path, monkeypatch):
    """Welcome-flow imports target worlds/imported/ — scaffold on first use."""
    worlds = tmp_path / "worlds"
    _patch_worlds_dir(monkeypatch, worlds)
    from engine.card_ingestor import _ensure_world_scaffold

    _ensure_world_scaffold("imported")
    assert (worlds / "imported" / "config.json").is_file()
    assert (worlds / "imported" / "characters.json").is_file()


def test_import_resolve_world_id_scaffolds_missing_world(tmp_path, monkeypatch):
    from engine.studio.world_authoring import world_exists

    worlds = tmp_path / "worlds"
    _patch_worlds_dir(monkeypatch, worlds)

    from api import _import_resolve_world_id

    wid = _import_resolve_world_id("imported")
    assert wid == "imported"
    assert world_exists("imported")


@pytest.mark.skip(reason="requires real SillyTavern PNG fixture on disk")
def test_png_smoke_fixture():
    with open("test_card.png", "rb") as f:
        png_bytes = f.read()
    raw = extract_chara_from_png(png_bytes)
    assert raw is not None
    assert "name" in raw or "data" in raw
