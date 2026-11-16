"""Scene continuation turns."""

from engine.continuation import (
    CONTINUATION_SENTINEL,
    begin_continuation_turn,
    capture_pending_narration,
    format_continuation_user_action,
    is_continuation_turn,
)
from engine.context.runtime import commit_pending_turn_to_history
from engine.turn_history import ingest_narrator_turn, ingest_player_turn


def test_is_continuation_turn():
    assert is_continuation_turn(CONTINUATION_SENTINEL)
    assert is_continuation_turn({"_continuation_turn": True})
    assert not is_continuation_turn("Hello")


def test_format_continuation_user_action_includes_anchor():
    block = format_continuation_user_action("Kim waits. [[D1:Julie]]")
    assert "<continuation>" in block
    assert "<anchor_narration>" in block
    assert "Kim waits" in block
    assert "took no new turn" in block.lower()
    assert "next moment after the anchor" in block.lower()


def test_commit_pending_skips_player_line_for_continuation():
    ctx = {
        "history": [],
        "max_his_size": 20,
        "_pending_turn": {
            "user_input": "",
            "narration": "Julie glares.",
            "turn_number": 1,
        },
    }
    commit_pending_turn_to_history(ctx)
    assert len(ctx["history"]) == 1
    assert ctx["history"][0]["role"] == "narrator"


def test_commit_pending_keeps_player_line_for_normal_turn():
    ctx = {
        "history": [],
        "max_his_size": 20,
        "_pending_turn": {
            "user_input": "I wait.",
            "narration": "Julie glares.",
            "turn_number": 1,
        },
    }
    commit_pending_turn_to_history(ctx)
    assert len(ctx["history"]) == 2
    assert ctx["history"][0]["role"] == "player"
    assert ctx["history"][1]["role"] == "narrator"


def test_capture_pending_narration_prefers_pending_turn():
    ctx = {
        "_pending_turn": {"narration": "Anchor prose."},
        "history": [ingest_narrator_turn("Older line.")],
    }
    assert capture_pending_narration(ctx) == "Anchor prose."


def test_begin_continuation_turn_sets_context_flag():
    ctx = {}
    sentinel = begin_continuation_turn(ctx, "Anchor prose.")
    assert sentinel == CONTINUATION_SENTINEL
    assert ctx["_continuation_turn"] is True
    assert ctx["_continuation_anchor"] == "Anchor prose."


def test_prepare_regenerate_accepts_continuation_turn_without_user_input():
    from api.routers.play import TurnRegenerateRequest, _prepare_regenerate
    from api.state import GAME_SESSION

    class _FakeSM:
        world_name = "test"
        config = {}

    pre = {
        "turn_count": 4,
        "scene": "Bar",
        "history": [ingest_narrator_turn("Stephen tunes his guitar.")],
        "state_manager": _FakeSM(),
        "_rehydrate_world": "test",
    }
    runtime = {
        "turn": 5,
        "user_input": "",
        "pre_context": pre,
        "draft_contexts": [pre],
    }
    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    GAME_SESSION["context"] = dict(pre)
    GAME_SESSION["turn_log"] = [
        {
            "turn": 5,
            "user_input": "",
            "continuation": True,
            "continuation_anchor": "Stephen tunes his guitar.",
            "drafts": [{"panels": [], "narration_text": "Kim sighs."}],
            "_runtime": runtime,
        }
    ]
    GAME_SESSION["latest_turn_runtime"] = runtime

    user_input, base_ctx, _sampling, _runtime, _entry, _attempt = _prepare_regenerate(
        TurnRegenerateRequest()
    )
    assert user_input == CONTINUATION_SENTINEL
    assert base_ctx.get("_continuation_turn") is True
    assert "Stephen tunes" in str(base_ctx.get("_continuation_anchor") or "")

    GAME_SESSION.clear()
    GAME_SESSION.update(saved)


def test_build_prompt_continuation_includes_engagement_and_time_cut():
    from engine.context import build_prompt, create_context
    from engine.state_manager import StateManager

    sm = StateManager(world_name="standalone")
    ctx = create_context(
        state_manager=sm,
        characters=[
            {
                "name": "Kim Pine",
                "character_id": "kim",
                "is_player": False,
                "state": {"stats": {}, "inventory": []},
            },
            {
                "name": "Jack Doyle",
                "character_id": "jack",
                "type": "persona",
                "is_player": True,
                "state": {"stats": {}, "inventory": []},
            },
        ],
        user_character="jack",
        scene="Apartment",
        mode="api",
    )
    begin_continuation_turn(ctx, "Kim pulls the duvet up.")
    prompt = build_prompt(ctx, CONTINUATION_SENTINEL)
    blob = prompt.lower()
    assert "continuation" in blob
    assert "time cuts" in blob
    assert "do not force banter" in blob or "did not speak aloud" in blob
    assert "listening" in blob or "no new action" in blob


def test_time_cut_directive_does_not_invent_a_skip():
    from engine.continuation import time_cut_directive_block

    block = time_cut_directive_block()
    assert "TIME CUTS" in block
    assert "Python owns the clock" in block
    assert "do not linger" in block.lower()
    assert "skip language" in block
    assert "Morning/Dream" not in block


def test_continuation_turn_still_builds_dialogue_panels():
    from types import SimpleNamespace

    from engine.pipeline.turn_post_sync import build_turn_panels_from_narration

    ctx = {
        "_continuation_turn": True,
        "characters": [
            {"name": "Mira Ashford"},
            {"name": "Jordan Reed", "is_player": True},
        ],
        "user_character": "Jordan Reed",
        "user_character_label": "Jordan Reed",
    }
    tc = SimpleNamespace(
        context=ctx,
        narration_segments=[
            {"type": "narration", "text": "Mira folds the receipt once."},
            {"type": "dialogue", "speaker": "Mira Ashford", "text": "You're late again."},
        ],
        narration_document=None,
        final_output=(
            "Mira folds the receipt once.\n"
            "<Mira Ashford>You're late again.</>"
        ),
        user_input=CONTINUATION_SENTINEL,
    )
    panels = build_turn_panels_from_narration(tc)
    assert panels
    dialogue = [p for p in panels if p.get("type") == "dialogue"]
    assert len(dialogue) == 1
    assert dialogue[0]["speaker"] == "Mira Ashford"
    assert dialogue[0]["text"] == "You're late again."
    blob = " ".join(str(p.get("text") or "") for p in panels)
    assert "<Mira Ashford>" not in blob
    assert "</>" not in blob

