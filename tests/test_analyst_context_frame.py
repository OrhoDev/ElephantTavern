"""Analyst ingest bundle: canonical frame, history caps, packing."""

from engine.analyst.context import (
    assemble_analyst_turn_message,
    build_analyst_canonical_frame,
    build_analyst_recent_history,
)


def _minimal_context(**overrides):
    ctx = {
        "scene": "Ren's Apartment",
        "turn_count": 4,
        "chrono": {"day": 2, "minutes": 540, "start_weekday": 0},
        "characters": [
            {
                "name": "Alex",
                "state": {"attributes": {"location.current": "Ren's Apartment"}},
            }
        ],
        "history": [
            {"role": "user", "content": "We talk in the kitchen."},
            {"role": "assistant", "content": "Ren pours coffee."},
            {"role": "user", "content": "I head out."},
            {"role": "assistant", "content": "Cold air hits the stoop."},
        ],
    }
    ctx.update(overrides)
    return ctx


def test_canonical_frame_includes_scene_chrono_and_roster():
    frame = build_analyst_canonical_frame(_minimal_context())
    assert "Scene: Ren's Apartment" in frame
    assert "Chrono:" in frame
    assert "Alex:" in frame
    assert "LocationLocked:" not in frame
    assert "TimeLocked:" not in frame


def test_canonical_frame_omits_location_when_pinned():
    ctx = _minimal_context(session_prefs={"lock_location": True})
    frame = build_analyst_canonical_frame(ctx)
    assert "Scene:" not in frame
    assert "RosterLocation:" not in frame
    assert "Chrono:" in frame
    assert "Turn:" in frame


def test_canonical_frame_omits_chrono_when_time_pinned():
    ctx = _minimal_context(session_prefs={"lock_time": True})
    frame = build_analyst_canonical_frame(ctx)
    assert "Chrono:" not in frame
    assert "Scene:" in frame


def test_recent_history_respects_char_cap():
    ctx = _minimal_context()
    block = build_analyst_recent_history(ctx, max_turns=3, max_chars=400)
    assert block.startswith("<recent_history>")
    assert len(block) <= 400


def test_assemble_always_keeps_canonical_frame_and_turn_lines():
    ctx = _minimal_context()
    long_hist = list(ctx["history"])
    for i in range(20):
        long_hist.extend(
            [
                {"role": "user", "content": f"beat {i} " + ("x" * 200)},
                {"role": "assistant", "content": f"reply {i} " + ("y" * 200)},
            ]
        )
    ctx["history"] = long_hist
    msg = assemble_analyst_turn_message(
        "Alex",
        "I step outside.",
        "Gray air on the sidewalk.",
        context=ctx,
        diagnostics={"recall": [{"turn": 3, "text": "Sunday morning"}]},
    )
    assert "<canonical_frame>" in msg
    assert "Scene: Ren's Apartment" in msg
    assert "Alex:" in msg or "Player:" in msg or "I step outside" in msg
    assert "<current_turn>" in msg
    assert "Gray air on the sidewalk." in msg
    assert len(msg) <= 7300


def test_canonical_frame_includes_session_weather():
    ctx = _minimal_context(session_prefs={"weather": "light rain", "temp": "cool"})
    frame = build_analyst_canonical_frame(ctx)
    assert "Weather: light rain" in frame
    assert "Temperature: cool" in frame
