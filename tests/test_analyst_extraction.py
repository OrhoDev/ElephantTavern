from engine.analyst import _physical_validator_bypass, _skip_validator_llm, parse_analyst_extraction


def test_normalizes_state_change_alias_to_attribute():
    raw = """{
      "changes": [
        {
          "type": "state change",
          "entity": "Hajime Kashimo",
          "attribute": "status.emotional_state",
          "new_value": "enraged",
          "confidence": 1.0
        }
      ]
    }"""
    parsed = parse_analyst_extraction(raw)
    assert len(parsed) == 1
    assert parsed[0]["type"] == "attribute"
    assert parsed[0]["entity"] == "Hajime Kashimo"
    assert parsed[0]["attribute"] == "status.emotional_state"


def test_normalizes_relationship_change_alias_to_relation():
    raw = """{
      "changes": [
        {
          "type": "relationship change",
          "subject": "Joh Persona",
          "predicate": "rivalry_with",
          "object": "Hajime Kashimo",
          "confidence": 1.0
        }
      ]
    }"""
    parsed = parse_analyst_extraction(raw)
    assert len(parsed) == 1
    assert parsed[0]["type"] == "relation"
    assert parsed[0]["predicate"] == "rivalry_with"


def test_normalizes_hard_milestone_alias_to_milestone():
    raw = """{
      "changes": [
        {
          "type": "hard milestone",
          "content": "First direct clash between the fighters",
          "confidence": 1.0
        }
      ]
    }"""
    parsed = parse_analyst_extraction(raw)
    assert len(parsed) == 1
    assert parsed[0]["type"] == "milestone"
    assert "clash" in parsed[0]["content"]


def test_keeps_valid_items_and_drops_invalid_ones():
    raw = """{
      "changes": [
        {
          "type": "attribute",
          "entity": "Maki",
          "attribute": "inventory.sword",
          "new_value": true,
          "confidence": 0.9
        },
        {
          "type": "state change",
          "confidence": 1.0
        }
      ]
    }"""
    parsed = parse_analyst_extraction(raw)
    assert len(parsed) == 1
    assert parsed[0]["entity"] == "Maki"


def test_skip_validator_llm_character_dm():
    assert _skip_validator_llm({"confidence": 0.5}, {"player"}) is True


def test_skip_validator_llm_high_confidence_world():
    assert _skip_validator_llm({"type": "attribute", "attribute": "status.mood", "confidence": 0.9}, None) is True
    assert _skip_validator_llm({"type": "attribute", "attribute": "status.mood", "confidence": 0.7}, None) is False
    assert _physical_validator_bypass(
        {"type": "attribute", "attribute": "location.current", "confidence": 0.99}
    ) is True
    assert _skip_validator_llm(
        {"type": "attribute", "attribute": "location.current", "confidence": 0.99}, None
    ) is True


def test_rejects_template_placeholder_entities():
    raw = """{
      "changes": [
        {
          "type": "relation",
          "subject": "TargetNPC",
          "predicate": "hostile_toward",
          "object": "Player",
          "confidence": 0.9
        },
        {
          "type": "milestone",
          "content": "TargetNPC swore an oath to Player",
          "confidence": 0.9
        }
      ]
    }"""
    assert parse_analyst_extraction(raw) == []


def test_entity_named_in_text_tolerates_articles_and_modifiers():
    from engine.analyst import _entity_named_in_text

    assert _entity_named_in_text("The Vault", "elara seals the heavy vault door")
    assert _entity_named_in_text("Vault", "she stepped into the vault.")
    assert not _entity_named_in_text("The Vault", "she stepped into the vaulted hall.")
    assert not _entity_named_in_text("The Vault", "nothing relevant here")
    # Too short to match safely.
    assert not _entity_named_in_text("An Ox", "the box sat there")


def test_blocklisted_name_kept_when_it_is_a_real_entity():
    """A character genuinely named "Player" must not be filtered as boilerplate."""
    raw = """{
      "changes": [
        {
          "type": "attribute",
          "entity": "Player",
          "attribute": "inventory.iron_key",
          "old_value": false,
          "new_value": true,
          "confidence": 0.95
        }
      ]
    }"""
    assert parse_analyst_extraction(raw) == []
    parsed = parse_analyst_extraction(raw, known_entities=["Player"])
    assert len(parsed) == 1
    assert parsed[0]["attribute"] == "inventory.iron_key"


def test_intentional_empty_changes_is_success():
    from engine.analyst import _analyst_raw_claimed_changes

    raw = '{"changes": []}'
    assert parse_analyst_extraction(raw) == []
    assert _analyst_raw_claimed_changes(raw) == 0
    assert _analyst_raw_claimed_changes("not json") is None
    assert _analyst_raw_claimed_changes('{"changes": [{"type": "attribute"}]}') == 1
