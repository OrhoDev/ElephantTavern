"""Home catalog personas and portrait resolution."""

from engine.home_catalog import build_home_catalog, _library_key_already_listed
from engine.studio.media_manager import find_portrait_path, _portrait_stem_candidates


def test_portrait_stem_candidates_clone_suffix():
    stems = _portrait_stem_candidates("jack_doyle_2")
    assert "jack_doyle_2" in stems
    assert "jack_doyle" in stems


def test_portrait_stem_candidates_standalone_slug():
    stems = _portrait_stem_candidates("geto_jjk_standalone")
    assert "geto_jjk_standalone" in stems
    assert "geto" in stems


def test_find_portrait_path_alias_matches_library_file():
  p = find_portrait_path("imported", "jack_doyle_2")
  assert p is not None
  assert p.stem.lower() == "jack_doyle"


def test_library_key_already_listed_prefix():
  listed = {"choso_standalone", "geto"}
  assert _library_key_already_listed("choso", listed)
  assert not _library_key_already_listed("megumi", listed)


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
