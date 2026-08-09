"""Timeline rewind / branch helpers."""

from engine.timeline_ops import (
    truncate_turn_log,
    validate_rewind_target,
    rebuild_history_from_turn_log,
)


def _panels_to_text(panels):
    if not panels:
        return ""
    return str(panels[0].get("text") or "")


def test_truncate_turn_log():
    log = [{"turn": 1}, {"turn": 2}, {"turn": 3}]
    out = truncate_turn_log(log, 2)
    assert len(out) == 2
    assert out[-1]["turn"] == 2


def test_validate_rewind_target():
    log = [{"turn": 1}, {"turn": 2}]
    ok, _ = validate_rewind_target(log, 2)
    assert ok
    ok2, err = validate_rewind_target(log, 5)
    assert not ok2
    assert "does not exist" in err
    ok0, _ = validate_rewind_target(log, 0)
    assert ok0
    ok_empty, err_empty = validate_rewind_target([], 0)
    assert not ok_empty
    assert err_empty


def test_rebuild_history():
    log = [
        {"turn": 1, "user_input": "hi", "panels": [{"type": "narration", "text": "Hello"}]},
    ]
    hist = rebuild_history_from_turn_log(log, panels_to_text=_panels_to_text)
    assert hist == [
        {"role": "player", "content": "hi"},
        {"role": "narrator", "content": "Hello"},
    ]
