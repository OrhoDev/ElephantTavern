"""Story turn numbering matches turn_log beats, not regen or slash commands."""

from engine.turn_numbering import (
    apply_turn_count_after_narration,
    count_story_turns,
    is_story_turn_entry,
    next_story_turn_number,
    sync_turn_count_from_turn_log,
)


def test_count_story_turns_ignores_command_rows():
    log = [
        {"turn": 1, "drafts": [{}], "user_input": "hi"},
        {"turn": 1, "diagnostics": {"command_mode": True}, "panels": []},
        {"turn": 2, "drafts": [{}], "continuation": True},
    ]
    assert count_story_turns(log) == 2
    assert next_story_turn_number(log) == 3


def test_regen_replays_turn_number():
    ctx = {"turn_count": 2}
    n = apply_turn_count_after_narration(
        ctx,
        sampling={"regenerate": True, "replay_turn_no": 5},
        turn_log=[{"turn": 5, "drafts": [{}]}],
    )
    assert n == 5
    assert ctx["turn_count"] == 5


def test_new_beat_uses_turn_log_plus_one():
    ctx = {"turn_count": 99}
    log = [{"turn": 1, "drafts": [{}]}, {"turn": 2, "drafts": [{}]}]
    n = apply_turn_count_after_narration(ctx, turn_log=log)
    assert n == 3
    assert ctx["turn_count"] == 3


def test_sync_turn_count_from_log():
    ctx = {"turn_count": 99}
    log = [{"turn": 7, "drafts": [{}]}]
    assert sync_turn_count_from_turn_log(ctx, log) == 7
    assert ctx["turn_count"] == 7


def test_is_story_turn_entry():
    assert is_story_turn_entry({"drafts": []}) is True
    assert is_story_turn_entry({"diagnostics": {"command_mode": True}}) is False
