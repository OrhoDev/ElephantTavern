from engine.chapter_prefs import (
    apply_init_chapter_names,
    chapter_names_from_prefs,
    normalize_chapter_names,
    set_chapter_name,
)


def test_normalize_chapter_names():
    assert normalize_chapter_names({"1": "  Opening  ", "x": "bad", "2": ""}) == {"1": "Opening"}


def test_set_and_clear_chapter_name():
    sp = {"chapter_names": {"1": "Old"}}
    set_chapter_name(sp, 2, "Middle")
    assert sp["chapter_names"] == {"1": "Old", "2": "Middle"}
    set_chapter_name(sp, 1, "")
    assert sp["chapter_names"] == {"2": "Middle"}


def test_apply_init_chapter_names():
    sp = {}
    apply_init_chapter_names(sp, start_chapter_name="Prologue", chapter_names={"2": "Act II"})
    assert sp["chapter_names"] == {"1": "Prologue", "2": "Act II"}


def test_chapter_names_from_prefs():
    assert chapter_names_from_prefs({"chapter_names": {"3": "Finale"}}) == {"3": "Finale"}
    assert chapter_names_from_prefs(None) == {}
