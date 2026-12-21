"""Current episodic window fills first; recent prose only fills gaps."""

from engine.memory.retrieval_fuse import merge_retrieval_windows


def test_current_window_outranks_recent_and_duplicate_turn_is_once():
    current = [{
        "session_id": 1,
        "turn_number": 4,
        "content": "Ren loads the van tonight.",
    }]
    recent = [
        {
            "session_id": 1,
            "turn_number": 4,
            "content": "Ren loads the van tonight.",
        },
        {
            "session_id": 1,
            "turn_number": 2,
            "content": "They argued about the diner.",
        },
    ]
    merged = merge_retrieval_windows(current, recent, total_limit=1)
    assert [row["turn_number"] for row in merged] == [4]
    assert merged[0]["retrieval_window"] == "current"

    both = merge_retrieval_windows(current, recent, total_limit=3)
    assert [row["turn_number"] for row in both] == [4, 2]


def test_recent_filler_drops_when_it_restates_a_kept_beat():
    current = [{
        "session_id": 1,
        "turn_number": 8,
        "content": "Ren hides the rent money in the crate.",
    }]
    recent = [{
        "session_id": 1,
        "turn_number": 3,
        "content": "Ren hides the rent money in the crate.",
    }]
    merged = merge_retrieval_windows(current, recent, total_limit=2)
    assert [row["turn_number"] for row in merged] == [8]
