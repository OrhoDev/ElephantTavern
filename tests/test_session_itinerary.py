"""Session itinerary queue (durable travel plans)."""

from __future__ import annotations

from engine.context.session_persist import _context_for_persistence
from engine.location import commit_scene_move
from engine.session_itinerary import (
    apply_itinerary_change,
    itinerary_prompt_block,
    set_session_itinerary,
)


def test_set_and_prompt_block():
    ctx = {}
    set_session_itinerary(
        ctx,
        [
            {"label": "Hardware store"},
            {"label": "Diner"},
        ],
    )
    block = itinerary_prompt_block(ctx)
    assert "Hardware store" in block
    assert "session_itinerary" in block
    assert "Current/Next" in block


def test_apply_set_stops_via_ese_shape():
    ctx = {}
    change = {
        "type": "itinerary",
        "action": "set_stops",
        "stops": [{"label": "Hardware store"}, {"label": "Diner"}],
        "confidence": 0.9,
    }
    assert apply_itinerary_change(ctx, change)
    rows = ctx.get("session_itinerary") or []
    assert len(rows) == 2
    assert rows[0]["status"] == "current"


def test_complete_stop():
    ctx = {}
    set_session_itinerary(ctx, [{"id": "hardware_store", "label": "Hardware store"}])
    change = {
        "type": "itinerary",
        "action": "complete_stop",
        "stop_id": "hardware_store",
        "confidence": 0.85,
    }
    assert apply_itinerary_change(ctx, change)
    assert ctx["session_itinerary"][0]["status"] == "done"


def test_scene_move_does_not_auto_complete_itinerary():
    ctx = {"scene": "Second-hand shop", "session_locations": []}
    set_session_itinerary(
        ctx,
        [
            {"label": "Second-hand shop"},
            {"label": "Hardware store"},
        ],
    )
    commit_scene_move(ctx, "Hardware store")
    by_id = {r["id"]: r["status"] for r in ctx["session_itinerary"]}
    assert by_id.get("hardware_store") != "done"


def test_persistence_roundtrip():
    ctx = {
        "scene": "Street",
        "turn_count": 3,
        "session_itinerary": [{"id": "diner", "label": "Diner", "status": "pending"}],
    }
    saved = _context_for_persistence(ctx)
    assert "session_itinerary" in saved
    assert saved["session_itinerary"][0]["label"] == "Diner"
