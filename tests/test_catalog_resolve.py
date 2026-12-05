"""Tests for library + world override merge."""

from engine.catalog_resolve import merge_catalog_entry, resolve_items_catalog, resolve_techniques_catalog


def test_merge_catalog_entry_override_wins():
    global_e = {"id": "sword", "name": "Iron Sword", "description": "Global desc", "cost": "low"}
    override = {"description": "World-specific blade", "cost": ""}
    merged = merge_catalog_entry(global_e, override)
    assert merged["description"] == "World-specific blade"
    assert merged["name"] == "Iron Sword"


def test_resolve_techniques_legacy_dict(tmp_path, monkeypatch):
    from engine import catalog_resolve as cr
    from engine import authoring

    world = "testworld"
    worlds_root = tmp_path / "worlds"
    monkeypatch.setattr(authoring, "WORLDS_DIR", worlds_root)
    monkeypatch.setattr(cr, "WORLDS_DIR", worlds_root)
    wdir = worlds_root / world
    wdir.mkdir(parents=True, exist_ok=True)
    (wdir / "config.json").write_text("{}", encoding="utf-8")
    (wdir / "techniques.json").write_text(
        '{"local-tech": {"name": "Local Tech", "description": "Only here"}}',
        encoding="utf-8",
    )
    out = resolve_techniques_catalog(world)
    assert "local-tech" in out
    assert out["local-tech"]["description"] == "Only here"
