"""Enriched episodic retrieval plan (narration + turn anchors)."""

from engine.context.prompt_assemble import _build_turn_retrieval_plan
from engine.context.prompt_blocks import history_window_turn_numbers
from engine.session_itinerary import set_session_itinerary
from engine.turn_history import ingest_narrator_turn, ingest_player_turn


def test_memory_query_anchors_on_last_narration_not_stale_scene():
    ctx = {
        "scene": "Hardware store",
        "history": [
            ingest_player_turn("Where are we going?"),
            ingest_narrator_turn("Ren mentions the second-hand stall at Ember Market."),
        ],
    }
    plan = _build_turn_retrieval_plan(
        ctx,
        "Where are we going again?",
        "",
        [{"name": "Ren Carver"}, {"name": "Jordan Reed"}],
    )
    mq = plan["memory_query"].lower()
    assert "market street" in mq or "second-hand" in mq
    assert not mq.startswith("hardware store")
    assert plan["recall_query"] != plan["memory_query"]
    assert "ren carver" in plan["recall_query"].lower()


def test_memory_query_does_not_inject_itinerary_stops():
    ctx = {
        "scene": "Truck",
        "history": [],
    }
    set_session_itinerary(ctx, [{"label": "Hardware store"}, {"label": "Diner"}])
    plan = _build_turn_retrieval_plan(
        ctx,
        "Where are we going to the place we agreed on next?",
        "",
        [{"name": "Ren Carver"}],
    )
    mq = plan["memory_query"].lower()
    assert "hardware store" not in mq
    assert "diner" not in mq.split("place we agreed")[-1] if "diner" in mq else True


def test_history_window_turn_20_five_beats():
    hist = []
    for _ in range(5):
        hist.append(ingest_player_turn("x"))
        hist.append(ingest_narrator_turn("y"))
    ctx = {"turn_count": 20, "max_his_size": 10, "history": hist}
    assert history_window_turn_numbers(ctx) == [16, 17, 18, 19, 20]


def test_continuation_plan_keeps_memory_query_when_primary_empty():
    """Sentinel must not blank the recent-prose window used on continue."""
    from engine.continuation import CONTINUATION_SENTINEL

    ctx = {
        "scene": "Ember Market",
        "history": [
            ingest_player_turn("This it?"),
            ingest_narrator_turn("Ren watches the opening band miss the crash."),
        ],
        "_pending_turn": {
            "narration": "Ren leans on the booth and keeps talking about the third song.",
        },
    }
    plan = _build_turn_retrieval_plan(
        ctx,
        CONTINUATION_SENTINEL,
        "",
        [{"name": "Ren Carver"}, {"name": "Jordan Reed"}],
    )
    assert plan["primary_query"] == ""
    assert "third song" in plan["memory_query"].lower() or "ren" in plan["memory_query"].lower()
    assert "ren carver" in plan["recall_query"].lower()
    assert "ember" in plan["recall_query"].lower()
