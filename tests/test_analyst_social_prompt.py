"""Social extractor prompt uses the library mood/inventory rules."""

from engine.analyst.extract import build_extractor_prompt


def test_social_extractor_prompt_uses_library_mood_rules():
    _system, prompt, _fit = build_extractor_prompt(
        "Jordan speaks to Ren.",
        "{}",
        roster=["Jordan Reed", "Ren Carver"],
        extraction_mode="social",
    )
    low = prompt.lower()
    assert "inventory." in low
    assert "milestone" in low
    assert "rather than arrivals" in low
    assert "tone stays in the prose" in low
    assert "do not emit status.mood or emotional_state" in low
    assert "hostile_toward" not in low
    assert "vitals_delta" not in low
    assert "story_time_advanced" not in low
    assert "location.current" in low
    assert "never minutes_passed" in low
    assert "0.1" in low
    assert "relations:" in low


def test_trivial_party_arrival_is_not_a_milestone():
    from engine.analyst.validate import milestone_is_trivial_scene_beat

    assert milestone_is_trivial_scene_beat(
        "Young Courier confronts Mira Ashford and Sera Voss at the party as Guild Officer Kesh arrives."
    )
    assert milestone_is_trivial_scene_beat(
        "Guild Officer Kesh arrives at the party as Young Courier begins confronting Sera Voss."
    )
    assert not milestone_is_trivial_scene_beat(
        "NPC accepted a named gift from the PC."
    )
    assert not milestone_is_trivial_scene_beat(
        "Sera confessed she still loves Mira."
    )


def test_social_prompt_lists_active_relations(monkeypatch):
    monkeypatch.setattr(
        "engine.memory_store.get_active_relations",
        lambda session_id=None, context=None: [
            {
                "subject": "Ren Carver",
                "predicate": "trusts",
                "object": "Jordan Reed",
                "strength": 0.75,
                "valence": "positive",
            }
        ],
    )
    _system, prompt, _fit = build_extractor_prompt(
        "Jordan speaks to Ren.",
        "{}",
        extraction_mode="social",
        extract_context={"memory_session_id": "prose", "scene": "Crossing Gate", "turn_count": 2},
    )
    assert "ACTIVE RELATIONS" in prompt
    assert "Ren Carver trusts Jordan Reed" in prompt
    assert "0.75" in prompt
    assert "omit unchanged" in prompt.lower()


def test_ledger_miss_hint_is_after_the_message():
    _system, prompt, _fit = build_extractor_prompt(
        "Jordan says he trusts Ren.",
        "{}",
        roster=["Jordan Reed", "Ren Carver"],
        extraction_mode="social",
        extract_context={"_ledger_callback": "rejected"},
    )
    assert prompt.find("Message:") < prompt.find("NARRATOR LEDGER missed")
    assert "durable facts" in prompt
    assert "job or home" in prompt
    assert "spoken promise" in prompt
    assert "single-word predicate" in prompt
    assert "off the roster" in prompt
    assert "apartment" not in prompt


def test_material_turn_asks_for_facts_and_still_allows_none():
    _system, prompt, _fit = build_extractor_prompt(
        "Ren snaps.",
        "{}",
        extraction_mode="social",
        extract_context={"_analyst_material": {"hit": True, "reason": "material_cue"}},
    )
    assert "Emit up to 3 changes the text supports" in prompt
    assert '{"changes":[]} if it did not' in prompt


def test_travel_hint_when_scene_already_committed():
    _system, prompt, _fit = build_extractor_prompt(
        "I linger at the gate.",
        "{}",
        extraction_mode="social",
        extract_context={
            "scene": "Ember Market",
            "turn_count": 4,
            "_explicit_location_move_turn": 4,
        },
    )
    assert "already applied this turn" in prompt.lower()
    assert prompt.find("Message:") < prompt.lower().find("already applied this turn")


def test_extractor_prefix_stable_across_messages():
    _system, a, _fit = build_extractor_prompt(
        "Ren listens to the rain.",
        '{"Ren Carver": {"location.current": "Apartment"}}',
        roster=["Ren Carver"],
        extraction_mode="social",
    )
    _system, b, _fit = build_extractor_prompt(
        "We get in the truck.",
        '{"Ren Carver": {"location.current": "Apartment"}}',
        roster=["Ren Carver"],
        extraction_mode="social",
    )
    head_a, _, tail_a = a.partition("Message:")
    head_b, _, tail_b = b.partition("Message:")
    assert head_a == head_b
    assert tail_a != tail_b


def test_validator_prompt_omits_stale_mood_scoring_rules():
    """Validator must not score mood severity/jumps since mood is not emitted."""
    from engine.analyst.validate import run_bulk_validator_detailed

    captured = {}

    def _ask(prompt, system, **kw):
        captured["prompt"] = prompt
        captured["system"] = system
        return '{"validations": [{"id": 0, "status": "clean", "reason": "ok"}]}', 0, 0, None

    run_bulk_validator_detailed(
        [(0, {"type": "attribute", "entity": "Ren", "attribute": "inventory.tape", "new_value": True})],
        {"Ren": {}},
        _ask,
    )
    low_prompt = captured["prompt"].lower()
    low_system = captured["system"].lower()
    assert "mood labels must match" not in low_prompt
    assert "mood jumps" not in low_prompt
    assert "ignore emotional tone" in low_system

