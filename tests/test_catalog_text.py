"""Plain technique descriptions and catalog prompt/index formatting."""

from engine.catalog_text import (
    compile_technique_description,
    ensure_root_description,
    format_technique_index_text,
    format_technique_prompt_block,
    strip_technique_markup,
    technique_needs_enrichment,
    technique_prompt_map,
)


def test_strip_technique_markup_removes_legacy_labels():
    raw = (
        "ROOT. Short-range strike. MECHANISM: Channels salt. "
        "OUTPUT: Heat line. LIMITATION: 15 Stamina."
    )
    out = strip_technique_markup(raw)
    assert "ROOT" not in out.upper()
    assert "MECHANISM" not in out.upper()
    assert "Channels salt" in out
    assert "15 Stamina" in out


def test_compile_prefers_plain_description():
    out = compile_technique_description({
        "name": "Ember Lance",
        "description": "A short-range ash-rite strike.",
        "root_concept": "ignored when description exists",
    })
    assert out == "A short-range ash-rite strike."
    assert "ROOT" not in out


def test_compile_joins_structured_fields_without_labels():
    out = compile_technique_description({
        "name": "Ember Lance",
        "root_concept": "Short-range ash-rite strike",
        "mechanism": "Channels ember-salt along a blade",
        "output": "Piercing heat in a 2m line",
        "limitation": "Fails without ember-salt",
        "cost": "15 Stamina",
    })
    assert "ROOT" not in out
    assert "MECHANISM:" not in out
    assert "ash-rite strike" in out
    assert "ember-salt" in out
    assert "2m line" in out


def test_compile_strips_labels_from_existing_description():
    out = compile_technique_description({
        "description": "ROOT. Fire burst. MECHANISM: ignites air.",
    })
    assert "ROOT" not in out.upper()
    assert "Fire burst" in out
    assert "ignites air" in out


def test_ensure_root_description_keeps_plain_prose():
    out = ensure_root_description("Smoke Step", "Short-range reposition.")
    assert out == "Short-range reposition."
    assert not out.startswith("ROOT.")


def test_technique_needs_enrichment_false_when_plain_description():
    assert technique_needs_enrichment({"description": "A simple punch."}) is False
    assert technique_needs_enrichment({"root_concept": "A punch."}) is False
    assert technique_needs_enrichment({"name": "Punch"}) is True


def test_prompt_block_uses_display_name_and_cost():
    line = format_technique_prompt_block({
        "id": "ember-lance",
        "name": "Ember Lance",
        "description": "Short-range ash-rite strike.",
        "cost": "15 Stamina",
        "requirements": "Ember-salt",
    })
    assert line.startswith("**Ember Lance**:")
    assert "15 Stamina" in line
    assert "Ember-salt" in line
    assert "ROOT" not in line


def test_index_text_includes_name_tags_and_mechanics():
    body = format_technique_index_text({
        "id": "ember-lance",
        "name": "Ember Lance",
        "description": "Short-range ash-rite strike.",
        "tags": ["offensive", "ash-rite"],
        "mechanics": {"energy_cost": 15, "applies_status": "burning"},
    })
    assert "Ember Lance" in body
    assert "ash-rite" in body
    assert "burning" in body
    assert "energy 15" in body


def test_prompt_map_keys_are_ids():
    mapped = technique_prompt_map({
        "ember-lance": {
            "name": "Ember Lance",
            "description": "ROOT. Strike. MECHANISM: heat.",
            "cost": "15 Stamina",
        }
    })
    assert "ember-lance" in mapped
    assert "ROOT" not in mapped["ember-lance"]
    assert "Ember Lance" in mapped["ember-lance"]
