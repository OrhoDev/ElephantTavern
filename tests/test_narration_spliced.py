"""Marker-spliced narration — schema, splice, streaming, dispatch."""

from __future__ import annotations

import json

import pytest

from engine.narration_panels import (
    build_narration_schema,
    format_narration_document_as_legacy_text,
    narration_to_panels,
    segments_to_panels,
    splice_narration_and_dialogue,
    try_parse_narration_json,
)
from engine.narration_panels.narration_stream import NarrationDialogueStreamParser
from engine.narration_panels.repair import parse_narration_with_repair
from engine.narration_panels.schemas import validate_narration_document
from engine.narration_panels.splice import (
    beats_to_segments,
    check_narration_chunk_brevity,
    merge_consecutive_narration,
)


ROSTER = [{"name": "Lane Ash"}, {"name": "Ren Carver"}, {"name": "Jordan Reed"}]

SAMPLE_DOC = {
    "narration": (
        "Lane Ash stands in the doorway, clipboard clutched in both hands. "
        "[[D1:Lane Ash]] Ren Carver rolls her eyes from the couch behind Jordan. [[D2:Ren Carver]]"
    ),
    "dialogue": [
        {
            "id": "D1",
            "speaker": "Lane Ash",
            "text": "You think you're so special, don't you, Jordan?",
        },
        {
            "id": "D2",
            "speaker": "Ren Carver",
            "text": "Oh, great. Here we go again.",
        },
    ],
}


def test_build_narration_schema_requires_scene_update_when_unlocked():
    schema = build_narration_schema(ROSTER, context={"scene": "Hot Dog Cart"})
    assert "scene_update" in schema["required"]
    assert schema["properties"]["scene_update"]["type"] == "string"
    locked = build_narration_schema(ROSTER)
    assert "scene_update" not in locked["required"]


def test_build_narration_schema_constrains_speakers():
    schema = build_narration_schema(ROSTER)
    speaker_enum = schema["properties"]["dialogue"]["items"]["properties"]["speaker"]["enum"]
    assert "Lane Ash" in speaker_enum
    assert "Narrator" in speaker_enum


def test_splice_interleaves_markers_and_dialogue():
    segments = splice_narration_and_dialogue(SAMPLE_DOC["narration"], SAMPLE_DOC["dialogue"])
    assert len(segments) == 4
    assert segments[0]["type"] == "narration"
    assert segments[1]["type"] == "dialogue"
    assert segments[1]["speaker"] == "Lane Ash"
    assert segments[2]["type"] == "narration"
    assert segments[3]["speaker"] == "Ren Carver"


def test_merge_consecutive_narration():
    merged = merge_consecutive_narration(
        [
            {"type": "narration", "text": "Part one."},
            {"type": "narration", "text": "Part two."},
            {"type": "dialogue", "speaker": "Ren Carver", "text": "Hi."},
        ]
    )
    assert len(merged) == 2
    assert "Part one." in merged[0]["text"]
    assert "Part two." in merged[0]["text"]


def test_orphan_dialogue_appended_at_end():
    narration = "Lane glares. [[D1:Lane Ash]]"
    dialogue = [
        {"id": "D1", "speaker": "Lane Ash", "text": "Leave."},
        {"id": "D2", "speaker": "Ren Carver", "text": "Whatever."},
    ]
    segments = splice_narration_and_dialogue(narration, dialogue)
    assert segments[-1]["speaker"] == "Ren Carver"


def test_format_narration_document_as_legacy_text():
    legacy = format_narration_document_as_legacy_text(SAMPLE_DOC)
    assert '"You think you\'re so special' in legacy
    assert "Lane Ash stands" in legacy
    assert "\n\n" in legacy


def test_segments_to_panels_dialogue_only_gets_speaker():
    panels = segments_to_panels(
        [
            {"type": "narration", "text": "Tense room."},
            {"type": "dialogue", "speaker": "Lane Ash", "text": "Hi."},
        ]
    )
    assert panels[0]["type"] == "narration"
    assert "speaker" not in panels[0]
    assert panels[1]["type"] == "dialogue"
    assert panels[1]["speaker"] == "Lane Ash"


def test_parse_narration_with_repair_accepts_legacy_beats():
    raw = json.dumps(
        {
            "beats": [
                {"type": "narration", "text": "Lane glares."},
                {"type": "dialogue", "speaker": "Lane Ash", "text": "Leave."},
            ]
        }
    )
    doc = parse_narration_with_repair(raw, active_roster=ROSTER)
    assert doc is not None
    assert "[[D1:Lane Ash]]" in doc["narration"]
    assert doc["dialogue"][0]["text"] == "Leave."


def test_narration_to_panels_from_document():
    panels = narration_to_panels("", narration_document=SAMPLE_DOC, characters=ROSTER)
    assert any(p["type"] == "dialogue" for p in panels)
    assert all(p["type"] != "action" for p in panels)


def test_check_narration_chunk_brevity_detects_fragmentation():
    choppy = "Short. [[D1:Lane Ash]] Tiny. [[D2:Ren Carver]] Also tiny."
    assert check_narration_chunk_brevity(choppy, min_avg_chunk_len=150) is True
    long = "A" * 200 + " [[D1:Lane Ash]] " + "B" * 200
    assert check_narration_chunk_brevity(long, min_avg_chunk_len=150) is False


def test_beats_to_segments_folds_action_into_narration():
    segments = beats_to_segments(
        [
            {"type": "narration", "text": "Scene."},
            {"type": "action", "speaker": "Ren Carver", "text": "Ren crosses her arms."},
            {"type": "dialogue", "speaker": "Ren Carver", "text": "Hi."},
        ]
    )
    assert all(s["type"] in ("narration", "dialogue") for s in segments)
    assert segments[0]["type"] == "narration"
    assert "Ren crosses" in segments[0]["text"]


def test_narration_stream_parser_incremental():
    raw = json.dumps(SAMPLE_DOC)
    parser = NarrationDialogueStreamParser(active_roster=ROSTER)
    events = []
    for ch in raw:
        events.extend(list(parser.feed(ch)))
    kinds = {type(e).__name__ for e in events}
    assert "NarrationTextEvent" in kinds or "MarkerEvent" in kinds
    doc = parser.finalize_document()
    assert doc is not None
    validated, err = validate_narration_document(doc, active_roster=ROSTER)
    assert err is None


def test_narration_stream_emits_dialogue_phase_when_narration_closes():
    from engine.narration_panels.narration_stream import StreamPhaseEvent

    parser = NarrationDialogueStreamParser(active_roster=ROSTER)
    prefix = '{"narration":"Hello world.","dialogue":['
    events = list(parser.feed(prefix))
    phase_events = [e for e in events if isinstance(e, StreamPhaseEvent)]
    assert len(phase_events) == 1
    assert phase_events[0].phase == "dialogue"


def test_try_parse_rejects_off_roster_speaker():
    raw = json.dumps(
        {
            "narration": "[[D1:Mystery Person]]",
            "dialogue": [{"id": "D1", "speaker": "Mystery Person", "text": "Hi."}],
        }
    )
    assert try_parse_narration_json(raw, characters=ROSTER) is None
