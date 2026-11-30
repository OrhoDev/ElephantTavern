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
    assert "not arrivals" in low or "not arrivals, parties" in low
    assert "tone stays in the turn text" in low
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
        "Knives Chau confronts Scott Pilgrim and Ramona Flowers at the party as Wallace Wells arrives."
    )
    assert milestone_is_trivial_scene_beat(
        "Wallace Wells arrives at the party as Knives Chau begins confronting Ramona Flowers."
    )
    assert not milestone_is_trivial_scene_beat(
        "NPC accepted a named gift from the PC."
    )
    assert not milestone_is_trivial_scene_beat(
        "Ramona confessed she still loves Scott."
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
        "Jack says he trusts Kim.",
        "{}",
        roster=["Jack Doyle", "Kim Pine"],
        extraction_mode="social",
        extract_context={"_ledger_callback": "rejected"},
    )
    assert prompt.find("Message:") < prompt.find("NARRATOR LEDGER missed")
    assert "one predicate word" in prompt
    assert "not on the roster" in prompt
    assert "apartment" not in prompt


def test_material_turn_forbids_empty_extract():
    _system, prompt, _fit = build_extractor_prompt(
        "Ren snaps.",
        "{}",
        extraction_mode="social",
        extract_context={"_analyst_material": {"hit": True, "reason": "material_cue"}},
    )
    assert "do not return empty" in prompt.lower()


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
        "Kim listens to the rain.",
        '{"Kim Pine": {"location.current": "Apartment"}}',
        roster=["Kim Pine"],
        extraction_mode="social",
    )
    _system, b, _fit = build_extractor_prompt(
        "We get in the truck.",
        '{"Kim Pine": {"location.current": "Apartment"}}',
        roster=["Kim Pine"],
        extraction_mode="social",
    )
    head_a, _, tail_a = a.partition("Message:")
    head_b, _, tail_b = b.partition("Message:")
    assert head_a == head_b
    assert tail_a != tail_b
