"""Early stream delivery: panel build helper and content_ready payload shape."""

from __future__ import annotations

from types import SimpleNamespace

from engine.pipeline.turn_post_sync import build_turn_panels_from_narration

ROSTER = [{"name": "Julie Powers"}, {"name": "Kim Pine"}]

SAMPLE_DOC = {
    "narration": "Julie glares. [[D1:Julie Powers]]",
    "dialogue": [
        {"id": "D1", "speaker": "Julie Powers", "text": "Leave."},
    ],
}


def test_build_turn_panels_from_narration_document():
    tc = SimpleNamespace(
        context={"characters": ROSTER},
        narration_segments=None,
        narration_document=SAMPLE_DOC,
        final_output="legacy fallback",
    )
    panels = build_turn_panels_from_narration(tc)
    assert isinstance(panels, list)
    assert len(panels) > 0
    assert any(p.get("type") == "dialogue" for p in panels)


def test_content_ready_ndjson_shape_from_panels():
    tc = SimpleNamespace(
        context={"characters": ROSTER},
        narration_segments=None,
        narration_document=SAMPLE_DOC,
        final_output="Julie glares.",
    )
    panels = build_turn_panels_from_narration(tc)
    payload = {
        "type": "content_ready",
        "narration_text": str(tc.final_output),
        "panels": list(panels),
    }
    assert payload["type"] == "content_ready"
    assert payload["narration_text"]
    assert payload["panels"]


def test_build_turn_panels_continuation_builds_panels():
    """Continue uses the same panel path — empty panels left wire tags on screen."""
    tc = SimpleNamespace(
        context={"_continuation_turn": True, "characters": ROSTER},
        narration_segments=[{"type": "narration", "text": "More."}],
        narration_document=None,
        final_output="More.",
    )
    panels = build_turn_panels_from_narration(tc)
    assert panels
    assert any(p.get("type") == "narration" and "More." in str(p.get("text") or "") for p in panels)
