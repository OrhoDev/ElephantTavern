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
    assert "absent from this turn" in block.lower()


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
    assert "_scene_beat" not in ctx


def test_time_cut_directive_does_not_invent_a_skip():
    from engine.continuation import time_cut_directive_block

    block = time_cut_directive_block()
    assert "TIME CUTS" in block
    assert "Python owns the clock" in block
    assert "do not linger" in block.lower()
    assert "skip language" in block
    assert "Morning/Dream" not in block

