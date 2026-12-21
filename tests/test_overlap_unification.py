"""Single-owner contracts: relations, history-window memory, chrono, hop fit, schema drop."""

from unittest.mock import patch

from engine.context import _build_active_relations_block, _build_scene_social_map
from engine.context.prompt_blocks import history_window_turn_numbers
from engine.memory_store import (
    create_entity,
    get_world_time,
    normalize_memory_event_id,
    set_relation,
)
from engine.model_config import FallbackChain, ModelAssignment


def _ctx(session_id, characters):
    return {
        "user_character": "jordan",
        "memory_session_id": session_id,
        "characters": characters,
        "scene": "Kitchen",
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }


def test_live_predicate_without_memo_reaches_social_map_and_not_relations_block():
    sid = normalize_memory_event_id("overlap-pred-only")
    ren = create_entity("Ren Carver", "character", world_id="test")
    jordan = create_entity("Jordan Reed", "character", world_id="test")
    set_relation(ren, "distrusts", jordan, strength=0.8, valence="negative", session_id=sid)
    chars = [
        {"name": "Jordan Reed", "character_id": "jordan", "state": {}},
        {"name": "Ren Carver", "character_id": "ren", "state": {}},
    ]
    ctx = _ctx(sid, chars)
    assert "distrusts" in _build_scene_social_map(ctx)
    assert "distrusts" not in _build_active_relations_block(ctx)


def test_off_scene_edge_stays_in_relations_block():
    sid = normalize_memory_event_id("overlap-off-scene")
    ren = create_entity("Ren Carver", "character", world_id="test")
    sable = create_entity("Sable Quinn", "character", world_id="test")
    set_relation(ren, "resents", sable, strength=0.9, valence="negative", session_id=sid)
    ctx = _ctx(sid, [{"name": "Ren Carver", "character_id": "ren", "state": {}}])
    assert "resents" in _build_active_relations_block(ctx)


def test_history_window_turn_numbers_matches_visible_history():
    from engine.turn_history import ingest_narrator_turn, ingest_player_turn

    hist = []
    for _ in range(5):
        hist.append(ingest_player_turn("beat"))
        hist.append(ingest_narrator_turn("reply"))
    ctx = {"turn_count": 12, "max_his_size": 10, "history": hist}
    assert history_window_turn_numbers(ctx) == [8, 9, 10, 11, 12]
    assert history_window_turn_numbers({"turn_count": 0, "history": []}) == []


def test_history_window_does_not_over_exclude_mid_session():
    from engine.turn_history import ingest_narrator_turn, ingest_player_turn

    hist = []
    for _ in range(5):
        hist.append(ingest_player_turn("beat"))
        hist.append(ingest_narrator_turn("reply"))
    ctx = {"turn_count": 20, "max_his_size": 10, "history": hist}
    assert history_window_turn_numbers(ctx) == [16, 17, 18, 19, 20]


def test_retrieve_memory_context_excludes_history_window():
    from engine.memory.retrieval import retrieve_memory_context
    from engine.memory_store import log_event

    sid = normalize_memory_event_id("overlap-lane-b")
    log_event(sid, 2, "turn", "Ren buys a spare mask at Ember Market.", witnesses=None)
    log_event(sid, 9, "turn", "Ren buys a spare mask near the rink.", witnesses=None)
    hits = retrieve_memory_context(
        query="Ren mask",
        session_id=sid,
        include_graph=False,
        current_turn=10,
        exclude_turn_nos=[8, 9, 10],
    )
    turns = {int(h.get("turn_number") or 0) for h in hits}
    assert 9 not in turns
    assert 2 in turns


def test_slash_day_mirrors_world_clock_from_chrono():
    from engine.chat_commands import handle_command

    ctx = {
        "chrono": {"enabled": True, "day": 2, "minutes": 60},
        "turn_count": 3,
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }
    events: list = []
    handle_command("/day 5", ctx, turn_events=events)
    assert ctx["chrono"]["day"] == 5
    assert ctx["chrono"]["minutes"] == 60
    ticks, _ = get_world_time()
    assert ticks == 4 * 1440 + 60


def test_slash_time_goes_through_clock_writer_and_mirrors_world_clock():
    from engine.chat_commands import handle_command

    ctx = {
        "chrono": {"enabled": True, "day": 2, "minutes": 60},
        "turn_count": 3,
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }
    events: list = []
    handle_command("/time 14:30", ctx, turn_events=events)
    assert ctx["chrono"]["minutes"] == 14 * 60 + 30
    ticks, _ = get_world_time()
    assert ticks == 1440 + 14 * 60 + 30
    assert "_explicit_time_skip_applied" not in ctx


def test_time_skip_mirrors_world_clock_from_chrono():
    from engine.analyst import commit_time_skip

    ctx = {"chrono": {"enabled": True, "day": 1, "minutes": 23 * 60}, "turn_count": 4}
    commit_time_skip(ctx, 120, source="test")
    assert ctx["chrono"]["minutes"] == 0
    ticks, _ = get_world_time()
    assert ticks == (int(ctx["chrono"]["day"]) - 1) * 1440 + int(ctx["chrono"]["minutes"])


def test_fit_prompt_for_hop_noop_on_large_window_and_trims_small():
    from engine.model_context import fit_prompt_for_hop

    prompt = "[1] STATIC\n" + ("lore " * 20000) + "\n<turn_frame>\nturn=3\n</turn_frame>\n"
    same, dbg = fit_prompt_for_hop(prompt, "narrator", provider="anthropic", model="claude-sonnet-4-6")
    assert same == prompt and dbg["truncated"] is False
    small, dbg = fit_prompt_for_hop(prompt, "narrator", provider="ollama", model="phi3:mini")
    assert len(small) < len(prompt)
    assert "<turn_frame>" in small and "turn=3" in small


def test_schema_dropped_answer_retries_stronger_hop_then_falls_back_to_held():
    from engine.llm_router import ask_sync

    chain = {
        "analyst": FallbackChain(
            [
                ModelAssignment("groq", "llama-3.3-70b-versatile", max_tokens=50, temperature=0.0),
                ModelAssignment("openai", "gpt-4o-mini", max_tokens=50, temperature=0.0),
            ]
        )
    }
    calls: list[str] = []

    def fake_call(assignment, prompt, system, **kw):
        calls.append(assignment.provider)
        if assignment.provider == "groq":
            from engine.provider_json_schema import _schema_dropped

            _schema_dropped.set(True)
            return '{"changes": []}', 1, 1, ""
        return "API Error: 500 upstream", 0, 0, ""

    with patch("engine.llm_router._provider_skip_reason", return_value=None), patch(
        "engine.llm_router._call_provider_sync", side_effect=fake_call
    ):
        content, _, _, _ = ask_sync(
            "analyst", "x", routing_config=chain, json_schema={"type": "object"}
        )
    assert calls == ["groq", "openai"]
    assert content == '{"changes": []}'


def test_schema_dropped_answer_kept_when_no_stronger_hop():
    from engine.llm_router import ask_sync

    chain = {
        "analyst": FallbackChain(
            [
                ModelAssignment("groq", "llama-3.3-70b-versatile", max_tokens=50, temperature=0.0),
                ModelAssignment("cerebras", "gpt-oss-120b", max_tokens=50, temperature=0.0),
            ]
        )
    }
    calls: list[str] = []

    def fake_call(assignment, prompt, system, **kw):
        calls.append(assignment.provider)
        from engine.provider_json_schema import _schema_dropped

        _schema_dropped.set(True)
        return '{"changes": []}', 1, 1, ""

    with patch("engine.llm_router._provider_skip_reason", return_value=None), patch(
        "engine.llm_router._call_provider_sync", side_effect=fake_call
    ):
        content, _, _, _ = ask_sync(
            "analyst", "x", routing_config=chain, json_schema={"type": "object"}
        )
    assert calls == ["groq"]
    assert content == '{"changes": []}'


def test_openai_compat_providers_are_not_prompt_only():
    from engine.llm_router.capabilities import StructuredOutputTier, resolve_tier

    for prov in ("cerebras", "openrouter", "sambanova", "mistral", "deepseek", "qwen"):
        assert resolve_tier(prov, "any-model") == StructuredOutputTier.JSON_OBJECT


def test_studio_normalize_card_uses_shared_flatten_for_v1_and_v2():
    from engine.studio.studio_character_import import normalize_card

    v1 = normalize_card({"name": "Nyx", "first_mes": "Hi.", "description": "d"})
    v2 = normalize_card({"spec": "chara_card_v2", "data": {"name": "Nyx", "first_mes": "Hi."}})
    assert v1["name"] == v2["name"] == "Nyx"
    assert v1["first_message"] and v2["first_message"]
    assert v2["source_format"] == "chara_card_v2"
