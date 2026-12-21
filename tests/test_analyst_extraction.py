from engine.analyst import (
    _attribute_is_restated,
    _is_player_owned_mood,
    _location_extract_is_interior,
    _physical_validator_bypass,
    _player_location_ungrounded,
    _skip_validator_llm,
    parse_analyst_extraction,
)
import json


def test_cut_extraction_is_detected_from_finish_or_token_cap():
    from engine.analyst.extract import _extraction_was_cut

    assert _extraction_was_cut("length", 100, 8192) is True
    assert _extraction_was_cut('{"finish_reason": "length"}', 10, 8192) is True
    assert _extraction_was_cut("", 8192, 8192) is True
    assert _extraction_was_cut("", 200, 8192) is False


def test_run_extractor_retries_when_near_cap_json_is_invalid(monkeypatch):
    from engine.analyst import extract as extract_mod
    from engine.analyst.extract import run_extractor
    from engine.llm_router import ANALYST_COMPLETION_WHEN_UNCAPPED

    calls = []
    prompts = []

    def ask_fn(prompt, system, temperature=0.2, **kwargs):
        calls.append(int(kwargs.get("max_tokens") or 0))
        prompts.append(str(prompt or ""))
        if len(calls) == 1:
            # Truncated mid-object at the default cap.
            return (
                '{"changes": [{"type": "attribute", "entity": "Jordan',
                12,
                ANALYST_COMPLETION_WHEN_UNCAPPED,
                "ok",
            )
        return '{"changes": []}', 12, 40, "ok"

    monkeypatch.setattr(
        extract_mod,
        "analyst_structured_kwargs",
        lambda **_kwargs: {},
    )
    debug = {}
    parsed = run_extractor(
        "msg",
        "{}",
        ask_fn,
        roster=["Jordan Reed"],
        extract_debug=debug,
    )
    assert parsed == []
    assert debug.get("parse") == "empty"
    assert len(calls) == 2
    assert calls[1] == 0
    assert "JSON object only" in prompts[1]


def test_run_extractor_retries_invalid_json_below_cap(monkeypatch):
    from engine.analyst import extract as extract_mod
    from engine.analyst.extract import run_extractor

    calls = []
    prompts = []

    def ask_fn(prompt, system, temperature=0.2, **kwargs):
        calls.append(dict(kwargs))
        prompts.append(str(prompt or ""))
        if len(calls) == 1:
            return ("Ren took the parka and left.", 12, 40, "ok")
        return '{"changes": []}', 12, 40, "ok"

    monkeypatch.setattr(
        extract_mod,
        "analyst_structured_kwargs",
        lambda **_kwargs: {"json_schema": {"type": "object"}},
    )
    debug = {}
    parsed = run_extractor(
        "msg",
        "{}",
        ask_fn,
        roster=["Jordan Reed"],
        extract_debug=debug,
    )
    assert parsed == []
    assert debug.get("parse") == "empty"
    assert len(calls) == 2
    assert "json_schema" in calls[0]
    assert "json_schema" not in calls[1]
    assert "JSON object only" in prompts[1]


def test_parse_salvages_json_object_after_prose():
    parsed = parse_analyst_extraction(
        'Here is the extract:\n{"changes": []}\nThanks.'
    )
    assert parsed == []
    from engine.analyst.extract import _analyst_raw_claimed_changes

    assert _analyst_raw_claimed_changes(
        'Here is the extract:\n{"changes": []}\nThanks.'
    ) == 0


def test_normalizes_state_change_alias_to_attribute():
    raw = """{
      "changes": [
        {
          "type": "state change",
          "entity": "Guild Officer Kesh",
          "attribute": "status.emotional_state",
          "new_value": "enraged",
          "confidence": 1.0
        }
      ]
    }"""
    parsed = parse_analyst_extraction(raw)
    assert parsed == []


def test_bond_attribute_between_roster_names_becomes_a_relation():
    raw = """{
      "changes": [
        {
          "type": "attribute",
          "entity": "Jordan Reed",
          "attribute": "trusts",
          "new_value": "Ren Carver",
          "confidence": 0.9
        }
      ]
    }"""
    parsed = parse_analyst_extraction(
        raw, known_entities=["Jordan Reed", "Ren Carver"]
    )
    assert len(parsed) == 1
    assert parsed[0]["type"] == "relation"
    assert parsed[0]["subject"] == "Jordan Reed"
    assert parsed[0]["object"] == "Ren Carver"
    assert parsed[0]["predicate"] == "trusts"


def test_invented_inventory_phrase_stays_dropped():
    raw = """{
      "changes": [
        {
          "type": "attribute",
          "entity": "Ren Carver",
          "attribute": "inventory.apartment key",
          "new_value": true,
          "confidence": 0.9
        }
      ]
    }"""
    drops = []
    parsed = parse_analyst_extraction(
        raw,
        known_entities=["Jordan Reed", "Ren Carver"],
        drop_reasons_out=drops,
    )
    assert parsed == []
    assert any(d.get("reason") == "disallowed_attribute" for d in drops)


def test_relation_numeric_valence_becomes_a_label():
    raw = """{
      "changes": [
        {
          "type": "relation",
          "subject": "Jordan Reed",
          "predicate": "trusts",
          "object": "Ren Carver",
          "strength": 0.6,
          "valence": 0.7,
          "visibility": "acknowledged",
          "confidence": 1.0
        }
      ]
    }"""
    parsed = parse_analyst_extraction(raw, known_entities=["Jordan Reed", "Ren Carver"])
    assert len(parsed) == 1
    assert parsed[0]["predicate"] == "trusts"
    assert parsed[0]["strength"] == 0.6
    assert parsed[0]["valence"] == "friendly"
    assert parsed[0]["visibility"] == "acknowledged"


def test_relation_with_word_strength_survives():
    raw = """{
      "changes": [
        {
          "type": "relation",
          "subject": "Jordan Reed",
          "predicate": "trusts",
          "object": "Ren Carver",
          "strength": "high",
          "confidence": 0.9
        }
      ]
    }"""
    parsed = parse_analyst_extraction(raw, known_entities=["Jordan Reed", "Ren Carver"])
    assert len(parsed) == 1
    assert parsed[0]["type"] == "relation"
    assert parsed[0]["predicate"] == "trusts"
    assert parsed[0]["strength"] == 0.5


def test_normalizes_relationship_change_alias_to_relation():
    raw = """{
      "changes": [
        {
          "type": "relationship change",
          "subject": "Jordan Reed Persona",
          "predicate": "rivalry_with",
          "object": "Guild Officer Kesh",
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
          "entity": "Kesh",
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
    drops = []
    parsed = parse_analyst_extraction(raw, drop_reasons_out=drops)
    assert len(parsed) == 1
    assert parsed[0]["entity"] == "Kesh"
    assert any(d.get("reason") in ("normalize_failed", "validate_failed") for d in drops)


def test_itinerary_survives_parse_validation():
    raw = """{
      "changes": [
        {
          "type": "itinerary",
          "action": "set_stops",
          "stops": [{"id": "stop-a", "label": "Ember Market"}],
          "confidence": 0.9
        }
      ]
    }"""
    parsed = parse_analyst_extraction(raw)
    assert len(parsed) == 1
    assert parsed[0]["type"] == "itinerary"
    assert parsed[0]["action"] == "set_stops"


def test_skip_validator_llm_dynamic_schema_social_mood():
    high = {"type": "attribute", "attribute": "status.mood", "confidence": 0.8}
    assert _skip_validator_llm(high, None, social_mode=True, schema_dynamic=True) is True
    semantic = {"type": "attribute", "attribute": "knowledge.rumor", "confidence": 0.5}
    assert _skip_validator_llm(semantic, None, social_mode=True, schema_dynamic=True) is False
    assert _skip_validator_llm({**semantic, "confidence": 0.9}, None, social_mode=True, schema_dynamic=True) is True


def test_skip_validator_llm_character_dm_uses_world_thresholds():
    # Character DM is not a prose-only skip; same confidence rule as world Play.
    assert _skip_validator_llm({"confidence": 0.5}, {"player"}) is False
    assert _skip_validator_llm({"confidence": 0.95}, {"player"}) is True


def test_skip_validator_llm_high_confidence_world():
    # Mood bypasses the bulk validator (tier clamp in Python); high confidence skips like location.
    assert _skip_validator_llm(
        {"type": "attribute", "attribute": "status.mood", "confidence": 0.9}, None
    ) is True
    assert _skip_validator_llm(
        {"type": "attribute", "attribute": "status.mood", "confidence": 0.7}, None
    ) is True
    assert _physical_validator_bypass(
        {"type": "attribute", "attribute": "location.current", "confidence": 0.99}
    ) is True
    assert _skip_validator_llm(
        {"type": "attribute", "attribute": "location.current", "confidence": 0.99}, None
    ) is True


def test_player_owned_mood_skips_inner_state_keeps_inventory():
    ctx = {
        "characters": [
            {"name": "Jordan", "is_player": True, "character_id": "jordan"},
            {"name": "Ren Carver"},
        ],
        "user_character": "Jordan",
    }
    assert _is_player_owned_mood(
        {"type": "attribute", "entity": "Jordan", "attribute": "status.mood"}, ctx
    )
    assert _is_player_owned_mood(
        {"type": "attribute", "entity": "Jordan", "attribute": "status.emotional_state"}, ctx
    )
    assert not _is_player_owned_mood(
        {"type": "attribute", "entity": "Jordan", "attribute": "inventory.wallet"}, ctx
    )
    assert not _is_player_owned_mood(
        {"type": "attribute", "entity": "Jordan", "attribute": "location.current"}, ctx
    )
    assert not _is_player_owned_mood(
        {"type": "attribute", "entity": "Ren Carver", "attribute": "status.mood"}, ctx
    )


def test_restated_and_ungrounded_player_location_are_dropped():
    ctx = {
        "scene": "Burger joint",
        "characters": [
            {"name": "Jordan", "is_player": True, "character_id": "jordan"},
        ],
        "user_character": "Jordan",
    }
    loc = {
        "type": "attribute",
        "entity": "Jordan",
        "attribute": "location.current",
        "new_value": "Door",
    }
    assert _player_location_ungrounded(loc, ctx, "Noted. Dig in.")
    # A restaurant door is a fixture, not a site — even with travel language.
    assert _player_location_ungrounded(loc, ctx, "*Jordan goes to the door.*")
    assert _location_extract_is_interior(loc, ctx)
    bathroom = dict(loc, new_value="Bathroom")
    assert _location_extract_is_interior(bathroom, ctx)
    diner = dict(loc, new_value="The alley")
    assert not _location_extract_is_interior(diner, ctx)
    assert _attribute_is_restated(
        {"type": "attribute", "attribute": "location.current", "new_value": "Door"},
        {"location.current": "door"},
    )
    assert not _attribute_is_restated(
        {"type": "attribute", "attribute": "status.mood", "new_value": "happy"},
        {"status.mood": "annoyed"},
    )
    assert _attribute_is_restated(
        {"type": "attribute", "attribute": "status.mood", "new_value": "Annoyed"},
        {"status.mood": "annoyed"},
    )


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


def test_legacy_minute_only_time_skip_is_dropped():
    raw = """{
      "changes": [
        {
          "type": "time_skip",
          "hours": 168,
          "confidence": 0.9
        }
      ]
    }"""
    parsed = parse_analyst_extraction(raw)
    assert parsed == []


def test_estimate_explicit_time_skip_spend_the_week():
    from engine.analyst import estimate_explicit_time_skip_minutes

    msg = (
        '"Alright, alright. No salads, got it."\n'
        "With that, Jordan and Ren spend the week as usual, preparing themselves for Saturday."
    )
    ctx = {"chrono": {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0}}
    # Sunday → Saturday is 6 days; named weekday wins over a flat +7.
    assert estimate_explicit_time_skip_minutes(msg, ctx) == 6 * 24 * 60


def test_invitation_does_not_skip_clock():
    from engine.analyst import (
        apply_explicit_time_skip_to_context,
        estimate_explicit_time_skip_minutes,
    )

    msg = (
        "Ren, would you like to go to a restaurant next week? Maybe...Thursday? "
        "I should be free on Thursday."
    )
    ctx = {
        "turn_count": 1,
        "chrono": {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0},
    }
    assert estimate_explicit_time_skip_minutes(msg, ctx) is None
    assert apply_explicit_time_skip_to_context(ctx, user_input=msg, narration="") is None
    assert ctx["chrono"]["day"] == 1
    assert ctx["chrono"]["minutes"] == 9 * 60


def test_until_past_1am_lands_clock_from_evening():
    from engine.analyst.time_skip import resolve_and_apply_time_skip

    ctx = {
        "turn_count": 53,
        "chrono": {"enabled": True, "day": 1, "minutes": 19 * 60, "start_weekday": 0},
    }
    info = resolve_and_apply_time_skip(
        ctx,
        user_input=(
            "*I work for quite a while. Until past 1 AM, actually. "
            "Once I'm finished, I get up and head to the kitchen.*"
        ),
        narration="",
        apply_commit=True,
        analyst_affirmed=True,
    )
    assert info is not None and info.get("committed")
    assert info["target_clock_minutes"] == 60
    assert ctx["chrono"]["minutes"] == 60
    assert ctx["chrono"]["day"] == 2


def test_until_1am_question_does_not_skip_clock():
    from engine.analyst import (
        apply_explicit_time_skip_to_context,
        estimate_explicit_time_skip_minutes,
    )

    msg = "Want to stay up until 1 AM?"
    ctx = {
        "turn_count": 2,
        "chrono": {"enabled": True, "day": 1, "minutes": 19 * 60, "start_weekday": 0},
    }
    assert estimate_explicit_time_skip_minutes(msg, ctx) is None
    assert apply_explicit_time_skip_to_context(ctx, user_input=msg, narration="") is None
    assert ctx["chrono"]["minutes"] == 19 * 60


def test_elapsed_skip_lands_on_named_weekday_and_clock():
    from engine.analyst.time_skip import resolve_and_apply_time_skip

    ctx = {
        "turn_count": 4,
        "chrono": {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0},
    }
    info = resolve_and_apply_time_skip(
        ctx,
        user_input=(
            "With that, Ren and Jordan spend the week in quiet anticipation "
            "for their so-called outing. Until it's finally Thursday."
        ),
        narration="Seven o'clock, Jordan. Don't make me wait.",
        apply_commit=True,
        analyst_affirmed=True,
    )
    assert info is not None and info.get("committed")
    assert info["weekday"] == "thursday"
    assert ctx["chrono"]["day"] == 5  # Sunday day 1 → Thursday
    assert ctx["chrono"]["minutes"] == 19 * 60
    echoed = resolve_and_apply_time_skip(
        ctx,
        user_input="spend the week until Thursday",
        narration="",
        apply_commit=False,
        analyst_affirmed=True,
    )
    assert echoed and echoed.get("weekday") == "thursday"


def test_elapsed_skip_reads_spoken_clock_and_evening():
    from engine.analyst.time_skip import resolve_and_apply_time_skip

    ctx = {
        "turn_count": 5,
        "chrono": {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0},
    }
    info = resolve_and_apply_time_skip(
        ctx,
        user_input="They spend the week, until it's finally Thursday.",
        narration=(
            "The Thursday evening air at Crossing Gate is sharp. "
            '"Seven-oh-two. You\'re losing your medical precision, Jordan."'
        ),
        apply_commit=True,
        analyst_affirmed=True,
    )
    assert info is not None and info.get("committed")
    assert info["weekday"] == "thursday"
    assert ctx["chrono"]["day"] == 5
    assert ctx["chrono"]["minutes"] == 19 * 60 + 2


def test_extract_clock_minutes_spoken_seven_oh_two():
    from engine.analyst import _extract_clock_minutes

    blob = (
        "The Thursday evening air at Crossing Gate is sharp. "
        '"Seven-oh-two. You\'re losing your medical precision, Jordan."'
    )
    assert _extract_clock_minutes(blob) == 19 * 60 + 2


def test_apply_explicit_time_skip_advances_live_chrono_once():
    from engine.analyst import (
        apply_explicit_time_skip_to_context,
        maybe_inject_explicit_time_skip,
    )
    from engine.analyst.time_skip import resolve_and_apply_time_skip

    ctx = {
        "turn_count": 7,
        "chrono": {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0},
    }
    assert apply_explicit_time_skip_to_context(
        ctx,
        user_input="With that, Jordan and Ren spend the week as usual, preparing themselves for Saturday.",
        narration="Saturday arrives.",
    ) is None
    ctx.pop("_time_skip_gate", None)
    info = resolve_and_apply_time_skip(
        ctx,
        user_input="With that, Jordan and Ren spend the week as usual, preparing themselves for Saturday.",
        narration="Saturday arrives.",
        apply_commit=True,
        analyst_affirmed=True,
    )
    assert info and info.get("committed")
    assert ctx["chrono"]["day"] == 7
    marker = ctx.get("_explicit_time_skip_applied") or {}
    assert str(marker.get("weekday") or "").lower() == "saturday"
    day_after_commit = ctx["chrono"]["day"]
    apply_explicit_time_skip_to_context(ctx, user_input="spend the week", narration="")
    assert ctx["chrono"]["day"] == day_after_commit == 7
    injected = maybe_inject_explicit_time_skip("spend the week preparing for Saturday.", [], ctx)
    assert injected == []


def test_python_injects_time_skip_when_extractor_empty():
    from engine.analyst import execute_analyst_pipeline

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return '{"changes":[]}', 0, 0, ""
        return '{"validations":[]}', 0, 0, ""

    ctx = {
        "scene": "Apartment",
        "characters": [{"name": "Ren Carver"}, {"name": "Jordan Reed"}],
        "turn_count": 6,
        "memory_session_id": "1",
        "chrono": {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0},
        "_dpr_mode": "social",
    }
    out = execute_analyst_pipeline(
        "With that, Jordan and Ren spend the week as usual, preparing themselves for Saturday.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert out.get("status") == "skipped"
    assert not any(e.get("type") == "time_skip" for e in (out.get("extractions") or []))
    assert ctx["chrono"]["day"] == 1


def test_python_injects_time_skip_when_extractor_raises():
    from engine.analyst import execute_analyst_pipeline

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            raise RuntimeError("503 UNAVAILABLE")
        return '{"validations":[]}', 0, 0, ""

    ctx = {
        "scene": "Apartment",
        "characters": [{"name": "Ren Carver"}],
        "turn_count": 6,
        "memory_session_id": "1",
        "chrono": {"enabled": True, "day": 1, "minutes": 9 * 60},
        "_dpr_mode": "social",
    }
    out = execute_analyst_pipeline(
        "They spend the week preparing for Saturday.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert out.get("status") == "error"
    assert not any(e.get("type") == "time_skip" for e in (out.get("extractions") or []))
    assert ctx["chrono"]["day"] == 1


def test_time_skip_bypasses_validator_and_commits():
    from engine.analyst import execute_analyst_pipeline

    calls = []

    def ask_fn(prompt, system="", **kw):
        calls.append("extract" if "Extract durable" in prompt else "validate")
        if "Extract durable" in prompt:
            return (
                '{"changes":[{"type":"time_skip","band":"morning","day_delta":7,"confidence":0.9}]}',
                0,
                0,
                "",
            )
        return '{"validations":[]}', 0, 0, ""

    ctx = {
        "scene": "Apartment",
        "characters": [{"name": "Ren Carver"}, {"name": "Jordan Reed"}],
        "turn_count": 5,
        "memory_session_id": "1",
        "chrono": {"enabled": True, "day": 1, "minutes": 9 * 60},
        "_dpr_mode": "social",
    }
    out = execute_analyst_pipeline(
        'Spend the week preparing for Saturday.',
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert out.get("status") == "success"
    assert calls == ["extract"]  # time_skip bypasses bulk validator
    committed = [e for e in out.get("extractions") or [] if e.get("committed")]
    assert len(committed) == 1
    assert committed[0]["type"] == "time_skip"
    assert committed[0]["band"] == "morning"
    assert committed[0]["day_delta"] == 7
    assert ctx["chrono"]["day"] > 1


def test_no_delta_analyst_prose_is_empty_skip():
    from engine.analyst import execute_analyst_pipeline

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return "No durable state changes…", 0, 0, ""
        return '{"validations":[]}', 0, 0, ""

    ctx = {
        "scene": "Crossing Gate",
        "characters": [{"name": "Ren Carver"}, {"name": "Jordan Reed"}],
        "turn_count": 20,
        "memory_session_id": "1",
        "_dpr_mode": "social",
    }
    out = execute_analyst_pipeline(
        "I show Ren the text.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert out.get("status") == "skipped"
    assert out.get("reason") == "Extractor returned no durable changes."


def test_analyst_prose_paragraph_stays_invalid_json():
    from engine.analyst import execute_analyst_pipeline

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return "No durable state changes. Ren took the parka and left for Crossing Gate.", 0, 0, ""
        return '{"validations":[]}', 0, 0, ""

    ctx = {
        "scene": "Crossing Gate",
        "characters": [{"name": "Ren Carver"}],
        "turn_count": 23,
        "memory_session_id": "1",
        "_dpr_mode": "social",
    }
    out = execute_analyst_pipeline(
        "I offer my parka.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert out.get("status") == "error"
    assert out.get("reason") == "invalid_json"


def test_malformed_extractor_json_is_error_not_empty_skip():
    from engine.analyst import execute_analyst_pipeline

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return "{not json", 0, 0, ""
        return '{"validations":[]}', 0, 0, ""

    ctx = {
        "scene": "Crossing Gate",
        "characters": [{"name": "Mira Ashford"}, {"name": "Jordan Reed"}],
        "turn_count": 4,
        "memory_session_id": "1",
        "_dpr_mode": "social",
    }
    out = execute_analyst_pipeline(
        "I watch Mira at the gate.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert out.get("status") == "error"
    assert out.get("reason") == "invalid_json"
    assert not (out.get("extractions") or [])


def _scene_entities_for_mira_jordan():
    from engine.memory_store import create_entity

    create_entity("Mira Ashford", "character", world_id="isolated")
    create_entity("Jordan Reed", "character", world_id="isolated")


def test_malformed_validator_json_does_not_commit_mood_or_relation():
    from engine.analyst import execute_analyst_pipeline

    _scene_entities_for_mira_jordan()
    extract_payload = json.dumps({
        "changes": [
            {
                "type": "attribute",
                "entity": "Mira Ashford",
                "attribute": "status.mood",
                "new_value": "angry",
                "confidence": 0.7,
            },
            {
                "type": "relation",
                "subject": "Mira Ashford",
                "predicate": "trusts",
                "object": "Jordan Reed",
                "new_value": 0.2,
                "confidence": 0.7,
            },
        ]
    })

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return extract_payload, 0, 0, ""
        return "{not json", 0, 0, ""

    ctx = {
        "scene": "Crossing Gate",
        "characters": [{"name": "Mira Ashford"}, {"name": "Jordan Reed"}],
        "turn_count": 4,
        "memory_session_id": "1",
        "_dpr_mode": "social",
    }
    out = execute_analyst_pipeline(
        "Mira snaps at Jordan.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    committed = [e for e in out.get("extractions") or [] if e.get("committed")]
    rel = next((e for e in out.get("extractions") or [] if e.get("type") == "relation"), None)
    assert rel is not None
    assert rel.get("committed") is False
    mood = next((e for e in out.get("extractions") or [] if e.get("attribute") == "status.mood"), None)
    assert mood is None
    assert committed == []


def test_ambiguous_validator_status_does_not_commit_attribute():
    from engine.analyst import execute_analyst_pipeline

    _scene_entities_for_mira_jordan()
    extract_payload = json.dumps({
        "changes": [
            {
                "type": "relation",
                "subject": "Mira Ashford",
                "predicate": "trusts",
                "object": "Jordan Reed",
                "new_value": 0.2,
                "confidence": 0.7,
            }
        ]
    })

    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in prompt:
            return extract_payload, 0, 0, ""
        return json.dumps({"validations": [{"id": 0, "status": "ambiguous"}]}), 0, 0, ""

    ctx = {
        "scene": "Crossing Gate",
        "characters": [{"name": "Mira Ashford"}, {"name": "Jordan Reed"}],
        "turn_count": 4,
        "memory_session_id": "1",
        "_dpr_mode": "social",
    }
    out = execute_analyst_pipeline(
        "Mira hesitates toward Jordan.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    rows = out.get("extractions") or []
    rel = next((e for e in rows if e.get("type") == "relation"), None)
    assert rel is not None
    assert rel.get("committed") is False
    assert rel.get("flag") == "ambiguous"
