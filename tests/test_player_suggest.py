"""Player composer suggestion: snapshot/sanitize only; never simulation truth."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from engine.player_suggest import (
    SuggestReplyError,
    build_suggest_prompt,
    build_suggest_system,
    generate_suggested_reply,
    is_mechanical_slash,
    opening_from_turn_log,
    player_perceivable_narration,
    routing_for_suggest,
    sanitize_suggested_reply,
    snapshot_suggest_context,
    suggest_error_http_status,
)


def test_sanitize_strips_fences_and_name_prefix():
    out = sanitize_suggested_reply(
        '```\nAiko: *"stay quiet"* "I hear them."\n```',
        player_name="Aiko",
    )
    assert "Aiko:" not in out
    assert '"I hear them."' in out
    assert out.startswith("*") or "*" in out


def test_sanitize_unwraps_suggestion_json():
    raw = '{"suggestion": "*steps closer* \\"Hey.\\"", "narration": "the room waits"}'
    out = sanitize_suggested_reply(raw, player_name="Ren")
    assert "the room waits" not in out
    assert "Hey" in out


def test_sanitize_drops_narrator_json():
    raw = '{"narration": "The alley goes quiet.", "dialogue": [{"speaker": "Nyx", "line": "Run."}]}'
    assert sanitize_suggested_reply(raw) == ""


def test_sanitize_rejects_slash_commands():
    assert is_mechanical_slash("/damage Nyx 5")
    assert not is_mechanical_slash("/ooc skip the rain")
    assert sanitize_suggested_reply("/damage Nyx 5") == ""
    assert sanitize_suggested_reply("[All providers failed for task 'narrator']") == ""


REN_THOUGHT_NARRATION = (
    "Ren watches his back as he retreats into the small, cramped office. The doorway "
    "swallows him whole, leaving only the dull glow of his desk lamp to seep out. "
    "'Yeah, won't be long,' she thought, her internal monologue heavy with cynicism, "
    "'Just until he passes out from exhaustion, man.'"
)


def test_player_perceivable_narration_strips_npc_thoughts():
    out = player_perceivable_narration(REN_THOUGHT_NARRATION)
    assert "Ren watches" in out
    assert "desk lamp" in out
    assert "won't be long" not in out
    assert "passes out from exhaustion" not in out
    assert "internal monologue" not in out.lower()
    assert "she thought" not in out.lower()


def test_snapshot_drops_pending_npc_thoughts():
    snap = snapshot_suggest_context({
        "user_character_label": "Jordan Reed",
        "history": [{"role": "narrator", "content": REN_THOUGHT_NARRATION}],
        "_pending_turn": {"narration": REN_THOUGHT_NARRATION},
        "characters": [{"name": "Jordan Reed", "is_player": True}, {"name": "Ren", "present": True}],
    })
    blob = snap["history"] + "\n" + snap["pending_narration"]
    assert "won't be long" not in blob
    assert "passes out from exhaustion" not in blob
    assert "Ren watches" in blob


def test_reroll_avoid_is_not_a_draft():
    snap = snapshot_suggest_context({
        "user_character_label": "Jordan Reed",
        "history": [{"role": "narrator", "content": "Ren stays on the couch."}],
        "characters": [{"name": "Jordan Reed", "is_player": True}],
    })
    prior = "'She's probably right, man.' *I sigh.*"
    prompt = build_suggest_prompt(snap, draft=prior, avoid=prior, seed=3)
    assert "<draft>" not in prompt
    assert "<avoid>" in prompt
    assert "She's probably right" in prompt
    assert "different from every line" in prompt
    assert "<angle>" in prompt
    assert "physical action" in prompt or "spoken dialogue" in prompt or "internal thought" in prompt or "tactic" in prompt


def test_opening_guidance_is_instruction_not_draft():
    snap = snapshot_suggest_context({
        "user_character_label": "Jordan Reed",
        "scene": "Crossing Gate",
        "characters": [{"name": "Jordan Reed", "is_player": True}],
    })
    prompt = build_suggest_prompt(snap, draft="", opening=True, seed=1)
    assert "<draft>" not in prompt
    assert "I am already in this place" not in prompt
    assert "First line in this scene" in prompt
    assert "<angle>" not in prompt

    continue_prompt = build_suggest_prompt(snap, draft="", opening=False, seed=1)
    assert "next thing they do" in continue_prompt
    assert "React only" not in continue_prompt
    assert "<angle>" not in continue_prompt
    assert "First line in this scene" not in continue_prompt

    drafted = build_suggest_prompt(snap, draft='*checks the chit*', opening=True, seed=1)
    assert "<draft>" in drafted
    assert "*checks the chit*" in drafted
    assert "First line in this scene" not in drafted


def test_opening_panel_appears_once():
    snap = snapshot_suggest_context({
        "user_character_label": "Jordan Reed",
        "scene": "Crossing Gate",
        "characters": [{"name": "Jordan Reed", "is_player": True}],
    })
    snap["opening"] = "The club is dark."
    prompt = build_suggest_prompt(snap, "")
    assert prompt.count("The club is dark.") == 1
    assert "<opening>" in prompt
    shown = opening_from_turn_log([
        {
            "bootstrap": True,
            "panels": [
                {"type": "system", "text": "The club is dark."},
                {"type": "dialogue", "speaker": "Ren", "text": "You're late."},
            ],
        },
        {"bootstrap": False, "panels": [{"type": "narration", "text": "Later."}]},
    ])
    assert shown == "The club is dark.\n\nRen: You're late."
    assert opening_from_turn_log([]) == ""


def test_snapshot_is_strings_only_and_skips_absent_npcs():
    ctx = {
        "user_character": "ren",
        "user_character_label": "Ren",
        "scene": "rooftop",
        "atmosphere": "wet wind",
        "time_of_day": "night",
        "history": [
            {"role": "player", "content": '*leans on the rail* "Talk."'},
            {"role": "narrator", "content": "Nyx lights a cigarette."},
        ],
        "_pending_turn": {
            "user_input": '*leans on the rail* "Talk."',
            "narration": "Nyx watches the street.",
        },
        "characters": [
            {"name": "Ren", "is_player": True, "speech_style": "short, dry", "personality": "wary"},
            {"name": "Nyx", "present": True},
            {"name": "Ghost", "present": False},
        ],
    }
    snap = snapshot_suggest_context(ctx)
    assert snap["player_name"] == "Ren"
    assert snap["scene"] == "rooftop"
    assert "Nyx" in snap["present"]
    assert "Ghost" not in snap["present"]
    assert "Ren" not in snap["present"]
    assert "short, dry" in snap["voice"]
    assert "Nyx lights a cigarette" in snap["history"]
    assert snap["pending_narration"] == "Nyx watches the street."
    assert "<" not in str(snap["present"])


def test_snapshot_player_style_from_history_only():
    ctx = {
        "user_character_label": "Ren",
        "history": [
            {"role": "player", "content": '*leans* "Hey."'},
            {"role": "narrator", "content": "Nyx smirks."},
            {"role": "player", "content": "*shrugs*"},
        ],
        "characters": [{"name": "Ren", "is_player": True}],
    }
    snap = snapshot_suggest_context(ctx)
    assert "Nyx smirks" not in snap["player_style"]
    assert "Hey" in snap["player_style"]
    assert "shrugs" in snap["player_style"]


def test_suggest_prompt_includes_player_style_block():
    snap = snapshot_suggest_context({
        "user_character": "ren",
        "user_character_label": "Ren",
        "history": [{"role": "player", "content": '*nods* "Ready."'}],
        "characters": [
            {"name": "Ren", "character_id": "ren", "is_player": True, "speech_style": "clipped"},
        ],
    })
    prompt = build_suggest_prompt(snap, "")
    assert "<player_style>" in prompt
    assert "Ready" in prompt
    assert "<voice>" in prompt
    assert "clipped" in prompt


def test_suggest_system_blends_voice_and_player_style():
    snap = snapshot_suggest_context({
        "user_character_label": "Ren",
        "history": [{"role": "player", "content": "Hi."}],
        "characters": [{"name": "Ren", "is_player": True}],
    })
    system = build_suggest_system(snap)
    assert "player_style" in system.lower()
    assert "voice" in system.lower()
    assert "natural next move or reply" in system
    assert "<example>" in system


def test_prompt_writes_as_player_not_storyteller():
    snap = snapshot_suggest_context({
        "user_character_label": "Ren",
        "scene": "rooftop",
        "history": [{"role": "narrator", "content": "Nyx waits."}],
        "characters": [{"name": "Ren", "is_player": True}],
    })
    system = build_suggest_system(snap)
    prompt = build_suggest_prompt(snap, draft='*taps the rail*')
    assert "STORYTELLER" not in system
    assert "composer" in system.lower()
    assert "natural next move or reply" in system
    assert "<player>Ren</player>" in prompt
    assert "<draft>" in prompt
    assert "*taps the rail*" in prompt


def test_generate_suggested_reply_uses_sanitized_ask_output():
    snap = snapshot_suggest_context({
        "user_character_label": "Ren",
        "history": [{"role": "narrator", "content": "Nyx waits."}],
        "characters": [{"name": "Ren", "is_player": True}],
    })

    async def _run():
        with patch(
            "engine.llm_router.ask",
            new=AsyncMock(return_value=('```\nRen: "Later."\n```', 10, 4, "ok")),
        ) as mock_ask:
            text = await generate_suggested_reply(snap, "")
            assert text == '"Later."'
            assert mock_ask.await_count == 1
            kwargs = mock_ask.await_args.kwargs
            assert kwargs.get("max_tokens") == 320
            assert kwargs.get("temperature") == 0.95
            assert isinstance(kwargs.get("seed"), int)
            assert kwargs.get("seed") > 0
            assert "presence_penalty" not in kwargs
            assert kwargs.get("routing_config") is not None

    asyncio.run(_run())


def test_reroll_uses_new_seed_and_hotter_sampling():
    snap = snapshot_suggest_context({
        "user_character_label": "Ren",
        "history": [{"role": "narrator", "content": "Nyx waits."}],
        "characters": [{"name": "Ren", "is_player": True}],
    })

    async def _run():
        with patch(
            "engine.llm_router.ask",
            new=AsyncMock(return_value=('*waves* "Hey."', 8, 4, "ok")),
        ) as mock_ask:
            await generate_suggested_reply(snap, "", avoid=["*nods*"])
            kwargs = mock_ask.await_args.kwargs
            assert kwargs.get("temperature") == 1.2
            assert kwargs.get("presence_penalty") == 0.45
            assert isinstance(kwargs.get("seed"), int)
            prompt = mock_ask.await_args.args[1]
            assert "<avoid>" in prompt
            assert "<angle>" in prompt

    asyncio.run(_run())


def test_generate_suggested_reply_raises_on_empty():
    snap = snapshot_suggest_context({"user_character_label": "Ren"})

    async def _run():
        with patch(
            "engine.llm_router.ask",
            new=AsyncMock(return_value=("/damage Nyx 9", 1, 1, "ok")),
        ):
            try:
                await generate_suggested_reply(snap, "")
            except SuggestReplyError:
                return
            raise AssertionError("expected SuggestReplyError")

    asyncio.run(_run())


def test_suggest_endpoint_400_without_session():
    import api as api_mod
    from api.state import GAME_SESSION

    prev = GAME_SESSION.pop("context", None)
    try:
        client = TestClient(api_mod.app)
        res = client.post("/api/turn/suggest", json={"draft": ""})
        assert res.status_code == 400
    finally:
        if prev is not None:
            GAME_SESSION["context"] = prev


def test_suggest_endpoint_409_when_busy():
    import api as api_mod
    from api.state import GAME_SESSION, acquire_session_mutation, release_session_mutation

    prev = GAME_SESSION.get("context")
    GAME_SESSION["context"] = {"user_character_label": "Ren", "history": []}
    acquire_session_mutation("a turn")
    try:
        client = TestClient(api_mod.app)
        res = client.post("/api/turn/suggest", json={"draft": ""})
        assert res.status_code == 409
        assert "busy" in (res.json().get("detail") or "").lower()
    finally:
        release_session_mutation()
        if prev is None:
            GAME_SESSION.pop("context", None)
        else:
            GAME_SESSION["context"] = prev


def test_suggest_endpoint_fills_text_without_mutating_context():
    import api as api_mod
    from api.state import GAME_SESSION

    ctx = {
        "user_character_label": "Ren",
        "scene": "rooftop",
        "history": [{"role": "narrator", "content": "Nyx waits."}],
        "characters": [{"name": "Ren", "is_player": True}, {"name": "Nyx", "present": True}],
        "_pending_turn": {"narration": "Nyx waits."},
    }
    prev = GAME_SESSION.get("context")
    GAME_SESSION["context"] = ctx
    try:
        with patch(
            "engine.llm_router.ask",
            new=AsyncMock(return_value=('*nods* "Your move."', 8, 6, "ok")),
        ):
            client = TestClient(api_mod.app)
            res = client.post("/api/turn/suggest", json={"draft": ""})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["status"] == "ok"
        assert body["suggestion"] == '*nods* "Your move."'
        assert GAME_SESSION["context"] is ctx
        assert GAME_SESSION["context"]["history"] == [
            {"role": "narrator", "content": "Nyx waits."},
        ]
        assert "_suggested" not in GAME_SESSION["context"]
    finally:
        if prev is None:
            GAME_SESSION.pop("context", None)
        else:
            GAME_SESSION["context"] = prev


def test_suggest_error_http_status_maps_quota():
    quota = (
        "[All providers failed for task 'narrator']\n"
        "Failed: gemini/gemini-2.5-flash: API Error: 429 RESOURCE_EXHAUSTED quota"
    )
    assert suggest_error_http_status(quota) == 429
    assert suggest_error_http_status("[All providers failed for task 'narrator']") == 503
    assert suggest_error_http_status("weird empty") == 502


def test_routing_for_suggest_appends_groq_without_mutating_live():
    from engine.model_config import get_routing_config

    live = get_routing_config()
    before = [a.provider for a in live["narrator"].assignments]
    copied = routing_for_suggest()
    after_live = [a.provider for a in get_routing_config()["narrator"].assignments]
    assert after_live == before
    suggest_providers = [a.provider for a in copied["narrator"].assignments]
    assert "groq" in suggest_providers
    if "groq" not in before:
        assert suggest_providers[-1] == "groq"


def test_generate_surfaces_rate_limit_instead_of_empty_line():
    snap = snapshot_suggest_context({
        "user_character_label": "Ren",
        "history": [{"role": "narrator", "content": "Nyx waits."}],
        "characters": [{"name": "Ren", "is_player": True}],
    })
    exhausted = (
        "[All providers failed for task 'narrator']\n"
        "Failed: gemini/gemini-2.5-flash: API Error: 429 RESOURCE_EXHAUSTED"
    )

    async def _run():
        with patch(
            "engine.llm_router.ask",
            new=AsyncMock(return_value=(exhausted, 0, 0, "")),
        ):
            try:
                await generate_suggested_reply(snap, "")
            except SuggestReplyError as exc:
                assert exc.status_code == 429
                assert "rate limit" in str(exc).lower()
                return
            raise AssertionError("expected SuggestReplyError")

    asyncio.run(_run())
