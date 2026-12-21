"""Home catalog personas and portrait resolution."""

from engine.home_catalog import build_home_catalog, _library_key_already_listed
from engine.studio import media_manager
from engine.studio.media_manager import find_portrait_path, _portrait_stem_candidates


def test_portrait_stem_candidates_clone_suffix():
    stems = _portrait_stem_candidates("jordan_reed_2")
    assert "jordan_reed_2" in stems
    assert "jordan_reed" in stems


def test_portrait_stem_candidates_standalone_slug():
    stems = _portrait_stem_candidates("guild_officer_kesh_standalone")
    assert "guild_officer_kesh_standalone" in stems
    assert "guild_officer_kesh" in stems


def test_find_portrait_path_missing_returns_none():
    assert find_portrait_path("imported", "jordan_reed_2") is None


def test_list_studio_characters_omits_missing_portrait_url():
    from engine.studio.library_manager import list_studio_characters

    rows = list_studio_characters()
    kesh = next((r for r in rows if str(r.get("char_id") or "") == "guild_officer_kesh"), None)
    if kesh is None:
        return
    assert not str(kesh.get("portrait_url") or "").strip()


def test_find_portrait_path_rejects_world_escape(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    library_portraits = tmp_path / "library" / "portraits"
    library_portraits.mkdir(parents=True)
    (library_portraits / "hero.png").write_bytes(b"png")
    secrets = tmp_path / "secrets" / "portraits"
    secrets.mkdir(parents=True)
    (secrets / "hero.png").write_bytes(b"png")
    monkeypatch.setattr(media_manager, "WORLDS_DIR", worlds)

    assert find_portrait_path("../library", "hero") is None
    assert find_portrait_path("../secrets", "hero") is None
    assert not (worlds / "library").exists()


def test_find_portrait_path_reads_hyphenated_world(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    shot = worlds / "ash-fall" / "portraits" / "hero.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"png")
    monkeypatch.setattr(media_manager, "WORLDS_DIR", worlds)

    assert find_portrait_path("ash-fall", "hero") == shot


def test_library_key_already_listed_prefix():
  listed = {"jordan_reed_standalone", "mira_ashford"}
  assert _library_key_already_listed("jordan_reed", listed)
  assert not _library_key_already_listed("ren_carver", listed)


def test_build_home_catalog_includes_library_characters():
    cat = build_home_catalog()
    personas = cat.get("personas") or []
    library_rows = [
        p for p in personas
        if p.get("char_key") == "mira_ashford" and p.get("world_id") == "standalone"
    ]
    assert library_rows
    assert "ashfall_crossing" in (library_rows[0].get("linked_worlds") or [])


def test_build_home_catalog_library_row_when_character_in_world_and_library():
    cat = build_home_catalog()
    personas = cat.get("personas") or []
    rows = [p for p in personas if str(p.get("char_key") or "") == "mira_ashford"]
    world_rows = [p for p in rows if str(p.get("world_id") or "") == "ashfall_crossing"]
    library_rows = [p for p in rows if str(p.get("world_id") or "") == "standalone"]
    assert library_rows
    assert world_rows
