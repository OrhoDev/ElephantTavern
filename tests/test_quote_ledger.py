"""Quote versus ledger: clock, fallback index, retrieved-quote scrub."""

from __future__ import annotations

from engine.context.prompts.blocks import build_now_read
from engine.context.session_lifecycle import (
    commit_episodic_for_pending_turn,
    set_pending_turn,
)
from engine.memory.quote_scrub import scrub_retrieved_quote


def test_now_read_states_the_clock_without_a_ban():
    still = build_now_read(
        {"chrono": {"enabled": False, "day": 1, "minutes": 9 * 60, "start_weekday": 0, "minutes_per_turn": 0}},
        place_text="Place: Home",
    )
    moving = build_now_read(
        {
            "chrono": {
                "enabled": True,
                "day": 2,
                "minutes": 90,
                "start_weekday": 0,
                "minutes_per_turn": 15,
            }
        }
    )
    for text in (still, moving):
        assert "Time:" in text
        assert "do not name" not in text.lower()
        assert "no in-world clock" not in text
        assert "in-world calendar" not in text
    assert "Time: Morning." in still
    assert "It stays that time through this beat, unless the player's own line lets time pass" in still
    assert "Time: Late Night." in moving
    assert "Day 1" not in still
    assert "Day 2" not in moving
    assert "Monday" not in moving
    assert "09:00" not in still
    assert "01:30" not in moving
    assert "where this beat opened" in still
    assert "did not move the place" not in still


def test_now_read_omits_a_name_with_no_bag_or_status():
    text = build_now_read(
        {"chrono": {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0}},
        place_text="# WHERE THIS BEAT OPENED\nCrossing Gate",
        characters=[{"name": "Ren Carver", "state": {}}],
    )
    assert "Ren Carver" not in text
    assert "Here:" not in text
    assert "Crossing Gate" in text


def test_now_read_names_an_uncommitted_place():
    held = build_now_read(
        {
            "scene": "Crossing Gate",
            "_narrator_place_committed_last_beat": False,
            "chrono": {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0},
        },
        place_text="# WHERE THIS BEAT OPENED\nCrossing Gate",
    )
    moved = build_now_read(
        {
            "scene": "Cinder Chapel",
            "_narrator_place_committed_last_beat": True,
            "chrono": {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0},
        },
        place_text="# WHERE THIS BEAT OPENED\nCinder Chapel",
    )
    # The block below already says where they are, and the output rules say how to move.
    assert held.count("Crossing Gate") == 1 and moved.count("Cinder Chapel") == 1
    assert "did not move" not in held + moved


def test_now_read_names_the_place_in_the_line_when_the_last_beat_did_not_move():
    held = build_now_read(
        {
            "scene": "Crossing Gate",
            "_narrator_place_committed_last_beat": False,
            "_turn_user_input": "Still at Ember Market. Ren, who is working the stall?",
            "locations": [
                {"id": "crossing_gate", "name": "Crossing Gate"},
                {"id": "ember_market", "name": "Ember Market"},
            ],
            "chrono": {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0},
        },
        place_text="# WHERE THIS BEAT OPENED\nCrossing Gate",
    )
    assert "The previous beat did not move the place, and the line's own words do not either" in held
    assert "it is still Crossing Gate." in held
    assert "The line names Ember Market." in held
    assert "Open with the place tag for Ember Market" in held


def test_now_read_asks_for_the_place_tag_when_the_line_names_another_site():
    class _SM:
        def __init__(self):
            self.characters = {
                "mira_ashford": {
                    "name": "Mira Ashford",
                    "work_location": "Ember Market",
                }
            }
            self.locations = [
                {"id": "crossing_gate", "name": "Crossing Gate"},
                {"id": "ember_market", "name": "Ember Market"},
            ]

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    held = build_now_read(
        {
            "scene": "Crossing Gate",
            "_turn_user_input": "We have reached Ember Market.",
            "chrono": {"enabled": True, "day": 1, "minutes": 9 * 60, "start_weekday": 0},
            "systems": {"encounters": True},
            "state_manager": _SM(),
            "characters": [{"name": "Ren Carver", "character_id": "ren_carver"}],
        },
        place_text="# WHERE THIS BEAT OPENED\nCrossing Gate",
    )
    assert "The place is still Crossing Gate." in held
    assert "The line names Ember Market, which does not move the place by itself." in held
    assert "Open with the place tag for Ember Market" in held
    assert "The previous beat did not move the place." not in held
    assert "Found at Ember Market as a rule, or last seen there: Mira Ashford." in held
    assert "you decide whether they are in" in held
    assert "here only if this beat opens with the place tag" not in held


def test_fallback_take_is_not_indexed(monkeypatch):
    deleted = {}

    def fake_delete(session_id, turn_number):
        deleted["session_id"] = session_id
        deleted["turn_number"] = turn_number

    def fail_replace(*_args, **_kwargs):
        raise AssertionError("fallback take was indexed")

    monkeypatch.setattr("engine.memory.events.delete_turn_episodic_event", fake_delete)
    monkeypatch.setattr("engine.memory_store.replace_turn_episodic_event", fail_replace)
    monkeypatch.setattr("engine.memory_store.resolve_memory_event_id", lambda _ctx: 42)

    ctx = {
        "systems": {"memory": True},
        "user_character_label": "Jordan",
        "turn_count": 1,
        "characters": [],
        "_narration_fallback_used": True,
    }
    set_pending_turn(ctx, "Hey, Ren.", "Ren nods.", turn_number=1)
    assert ctx["_pending_turn"]["degraded"] is True
    assert ctx["_pending_turn"]["narration"] == "Ren nods."
    assert "_narration_fallback_used" not in ctx
    assert commit_episodic_for_pending_turn(ctx) is False
    assert deleted == {"session_id": 42, "turn_number": 1}


def test_provider_fallback_take_stays_searchable():
    from unittest.mock import MagicMock

    from engine.llm_router import _set_last_llm_route
    from engine.pipeline.turn import TurnContextState
    from engine.pipeline.turn_narration_stage import NarrationStages

    _set_last_llm_route(
        "cohere",
        "command-a",
        task="world_event",
        skipped=["gemini"],
        failed=["groq"],
    )
    tc = TurnContextState(
        user_input="Hey, Ren.",
        context={"characters": []},
        diagnostics={},
    )
    tc.response = "Ren nods at the gate."
    stage_host = MagicMock()
    stage_host.tc = tc
    stages = NarrationStages.__new__(NarrationStages)
    stages.__dict__.update(stage_host.__dict__)
    stages._note_narration_fallback()
    assert tc.context["_narration_fallback_used"] is False

    tc.response = "[All providers failed for narrator]"
    stages._note_narration_fallback()
    assert tc.context["_narration_fallback_used"] is True


def test_primary_take_after_fallback_is_indexed(monkeypatch):
    called = {}

    monkeypatch.setattr(
        "engine.memory_store.replace_turn_episodic_event",
        lambda *args, **kwargs: called.update({"content": args[2]}) or 9,
    )
    monkeypatch.setattr("engine.memory_store.resolve_memory_event_id", lambda _ctx: 42)
    monkeypatch.setattr(
        "engine.context.session_lifecycle.enqueue_event_embedding",
        lambda *_args, **_kwargs: None,
    )

    ctx = {
        "systems": {"memory": True},
        "memory_embeddings_enabled": False,
        "user_character_label": "Jordan",
        "turn_count": 1,
        "characters": [],
    }
    set_pending_turn(ctx, "Hey, Ren.", "Ren nods.", turn_number=1)
    assert ctx["_pending_turn"]["degraded"] is False
    assert commit_episodic_for_pending_turn(ctx) is True
    assert "Ren nods." in called["content"]


def test_retrieved_quote_drops_unheld_time_and_bond():
    raw = (
        "See you Thursday. The drums stayed in the corner. "
        "Ren said they were dating. She kept the sticks."
    )
    cleaned = scrub_retrieved_quote(raw, {"scene": "Cinder Cup", "chrono": {"enabled": False}})
    assert "Thursday" not in cleaned
    assert "dating" not in cleaned
    assert "drums stayed" in cleaned
    assert "sticks" in cleaned


def test_retrieved_quote_keeps_matching_weekday_and_ledger_bond(monkeypatch):
    monkeypatch.setattr(
        "engine.memory.attributes.get_active_relations",
        lambda *_args, **_kwargs: [{"predicate": "dating", "subject": "Jordan", "object": "Ren"}],
    )
    raw = "See you Thursday. Ren said they were dating."
    cleaned = scrub_retrieved_quote(
        raw,
        {
            "scene": "Cinder Cup",
            "memory_session_id": "s1",
            "chrono": {
                "enabled": True,
                "day": 5,
                "minutes": 18 * 60,
                "start_weekday": 0,
                "minutes_per_turn": 15,
            },
        },
    )
    assert "Thursday" in cleaned
    assert "dating" in cleaned


def test_retrieved_quote_keeps_a_place_sentence():
    raw = "They walk to the park. The park was loud. She kept talking."
    cleaned = scrub_retrieved_quote(raw, {"scene": "Cinder Cup", "chrono": {"enabled": False}})
    assert "walk to the park" in cleaned.lower()
    assert "park was loud" in cleaned.lower()
    assert "talking" in cleaned.lower()


def test_now_read_says_how_much_time_the_player_skipped():
    from engine.analyst import commit_time_skip

    def told(*spans):
        ctx = {"chrono": {"enabled": True, "day": 1, "minutes": 9 * 60}, "turn_count": 4}
        for span in spans:
            commit_time_skip(ctx, span, source="slash_pass")
        return build_now_read(ctx, place_text="Place: Home")

    assert "went by" not in told()
    assert "30 minutes went by" in told(30)
    assert "8 hours went by" in told(5 * 60, 3 * 60), "two skips before one reply add up"
    assert "7 days went by" in told(7 * 24 * 60)
