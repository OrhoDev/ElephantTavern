"""Live history stays append-only until one epoch compact."""

from engine.context.session_lifecycle import add_to_history
from engine.turn_history import (
    compact_live_history,
    format_role_tagged_history,
    history_epoch_keep_rows,
    ingest_narrator_turn,
    ingest_player_turn,
)


def _ctx(cap: int, beats: int) -> dict:
    hist = []
    for i in range(beats):
        hist.append(ingest_player_turn(f"p{i}"))
        hist.append(ingest_narrator_turn(f"n{i}"))
    return {"history": hist, "max_his_size": cap}


def test_keep_rows_is_even_half_cap():
    assert history_epoch_keep_rows(20, 22) == 10
    assert history_epoch_keep_rows(24, 40) == 12
    assert history_epoch_keep_rows(10, 12) == 4
    assert history_epoch_keep_rows(20, 20) == 20


def test_compact_is_noop_when_under_cap():
    ctx = _ctx(20, 8)
    out = compact_live_history(ctx)
    assert out["compacted"] is False
    assert len(ctx["history"]) == 16
    assert ctx["history"][0]["content"] == "p0"


def test_compact_drops_a_chunk_not_one_row():
    ctx = _ctx(10, 8)
    out = compact_live_history(ctx)
    assert out["compacted"] is True
    assert out["dropped_rows"] == 12
    assert len(ctx["history"]) == 4
    assert ctx["history"][0]["content"] == "p6"
    assert ctx["history"][-1]["content"] == "n7"


def test_compact_clears_starting_scenario_oil():
    ctx = _ctx(10, 8)
    ctx["starting_scenario"] = "Ash at the gate. Toll lines restless."
    ctx["starting_scenario_active"] = True
    out = compact_live_history(ctx)
    assert out["compacted"] is True
    assert ctx["starting_scenario"] == ""
    assert ctx["starting_scenario_active"] is False


def test_compact_noop_keeps_starting_scenario_oil():
    ctx = _ctx(20, 8)
    ctx["starting_scenario"] = "Ash at the gate. Toll lines restless."
    ctx["starting_scenario_active"] = True
    out = compact_live_history(ctx)
    assert out["compacted"] is False
    assert "Ash at the gate" in ctx["starting_scenario"]
    assert ctx["starting_scenario_active"] is True


def test_add_to_history_appends_until_a_full_pair_overflows():
    ctx = {"history": [], "max_his_size": 4}
    for i in range(2):
        add_to_history(ctx, ingest_player_turn(f"p{i}"))
        add_to_history(ctx, ingest_narrator_turn(f"n{i}"))
    assert [row["content"] for row in ctx["history"]] == ["p0", "n0", "p1", "n1"]

    add_to_history(ctx, ingest_player_turn("p2"))
    assert ctx["history"][0]["content"] == "p0"
    add_to_history(ctx, ingest_narrator_turn("n2"))
    assert ctx["history"][0]["content"] == "p2"
    assert [row["content"] for row in ctx["history"]] == ["p2", "n2"]


def test_after_compact_the_new_head_stays_while_we_fill_again():
    ctx = _ctx(8, 5)
    compact_live_history(ctx)
    head = ctx["history"][0]["content"]
    add_to_history(ctx, ingest_player_turn("later"))
    add_to_history(ctx, ingest_narrator_turn("still"))
    assert ctx["history"][0]["content"] == head
    assert ctx["history"][-1]["content"] == "still"


def test_narrator_render_uses_the_live_list_as_is():
    ctx = _ctx(4, 3)
    compact_live_history(ctx)
    text = format_role_tagged_history(ctx["history"], player_label="Jordan")
    assert "p2" in text
    assert "p0" not in text
    assert "p1" not in text


def test_compact_keeps_a_reply_with_its_player_line_after_an_opening():
    ctx = _ctx(10, 5)
    ctx["history"].insert(0, ingest_narrator_turn("opening"))
    add_to_history(ctx, ingest_player_turn("p5"))
    assert [r["content"] for r in ctx["history"]] == ["p3", "n3", "p4", "n4", "p5"]
