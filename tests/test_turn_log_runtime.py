"""Live turn_log keeps rewind snapshots only on the recent tail."""

from api.play_runtime import prune_live_turn_log_runtime
from engine.memory.replay import DENSE_RETENTION_TURNS


def test_prune_live_turn_log_runtime_keeps_tail_only():
    keep = 50
    assert DENSE_RETENTION_TURNS == keep
    log = [{"turn": i, "_runtime": {"turn": i}} for i in range(keep + 10)]
    prune_live_turn_log_runtime(log)
    for i, entry in enumerate(log):
        if i < 10:
            assert "_runtime" not in entry
        else:
            assert entry["_runtime"]["turn"] == i


def test_prune_live_turn_log_runtime_respects_keep_last():
    log = [{"_runtime": {"i": i}} for i in range(5)]
    prune_live_turn_log_runtime(log, keep_last=2)
    assert "_runtime" not in log[0]
    assert "_runtime" not in log[1]
    assert "_runtime" not in log[2]
    assert log[3]["_runtime"]["i"] == 3
    assert log[4]["_runtime"]["i"] == 4
