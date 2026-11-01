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


ROSTER = [{"name": "Julie Powers"}, {"name": "Kim Pine"}, {"name": "Jack Doyle"}]

SAMPLE_DOC = {
    "narration": (
        "Julie Powers stands in the doorway, clipboard clutched in both hands. "
        "[[D1:Julie Powers]] Kim Pine rolls her eyes from the couch behind Jack. [[D2:Kim Pine]]"
    ),
    "dialogue": [
        {
            "id": "D1",
            "speaker": "Julie Powers",
            "text": "You think you're so special, don't you, Jack?",
        },
        {
            "id": "D2",
            "speaker": "Kim Pine",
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
    assert "Julie Powers" in speaker_enum
    assert "Narrator" in speaker_enum


def test_splice_interleaves_markers_and_dialogue():
    segments = splice_narration_and_dialogue(SAMPLE_DOC["narration"], SAMPLE_DOC["dialogue"])
    assert len(segments) == 4
    assert segments[0]["type"] == "narration"
    assert segments[1]["type"] == "dialogue"
    assert segments[1]["speaker"] == "Julie Powers"
    assert segments[2]["type"] == "narration"
    assert segments[3]["speaker"] == "Kim Pine"


def test_merge_consecutive_narration():
    merged = merge_consecutive_narration(
        [
            {"type": "narration", "text": "Part one."},
            {"type": "narration", "text": "Part two."},
            {"type": "dialogue", "speaker": "Kim Pine", "text": "Hi."},
        ]
    )
    assert len(merged) == 2
    assert "Part one." in merged[0]["text"]
    assert "Part two." in merged[0]["text"]


def test_orphan_dialogue_appended_at_end():
    narration = "Julie glares. [[D1:Julie Powers]]"
    dialogue = [
        {"id": "D1", "speaker": "Julie Powers", "text": "Leave."},
        {"id": "D2", "speaker": "Kim Pine", "text": "Whatever."},
    ]
    segments = splice_narration_and_dialogue(narration, dialogue)
    assert segments[-1]["speaker"] == "Kim Pine"


def test_format_narration_document_as_legacy_text():
    legacy = format_narration_document_as_legacy_text(SAMPLE_DOC)
    assert '"You think you\'re so special' in legacy
    assert "Julie Powers stands" in legacy
    assert "\n\n" in legacy


def test_segments_to_panels_dialogue_only_gets_speaker():
    panels = segments_to_panels(
        [
            {"type": "narration", "text": "Tense room."},
            {"type": "dialogue", "speaker": "Julie Powers", "text": "Hi."},
        ]
    )
    assert panels[0]["type"] == "narration"
    assert "speaker" not in panels[0]
    assert panels[1]["type"] == "dialogue"
    assert panels[1]["speaker"] == "Julie Powers"


def test_parse_narration_with_repair_accepts_legacy_beats():
    raw = json.dumps(
        {
            "beats": [
                {"type": "narration", "text": "Julie glares."},
                {"type": "dialogue", "speaker": "Julie Powers", "text": "Leave."},
            ]
        }
    )
    doc = parse_narration_with_repair(raw, active_roster=ROSTER)
    assert doc is not None
    assert "[[D1:Julie Powers]]" in doc["narration"]
    assert doc["dialogue"][0]["text"] == "Leave."


def test_narration_to_panels_from_document():
    panels = narration_to_panels("", narration_document=SAMPLE_DOC, characters=ROSTER)
    assert any(p["type"] == "dialogue" for p in panels)
    assert all(p["type"] != "action" for p in panels)


def test_check_narration_chunk_brevity_detects_fragmentation():
    choppy = "Short. [[D1:Julie Powers]] Tiny. [[D2:Kim Pine]] Also tiny."
    assert check_narration_chunk_brevity(choppy, min_avg_chunk_len=150) is True
    long = "A" * 200 + " [[D1:Julie Powers]] " + "B" * 200
    assert check_narration_chunk_brevity(long, min_avg_chunk_len=150) is False


def test_beats_to_segments_folds_action_into_narration():
    segments = beats_to_segments(
        [
            {"type": "narration", "text": "Scene."},
            {"type": "action", "speaker": "Kim Pine", "text": "Kim crosses her arms."},
            {"type": "dialogue", "speaker": "Kim Pine", "text": "Hi."},
        ]
    )
    assert all(s["type"] in ("narration", "dialogue") for s in segments)
    assert segments[0]["type"] == "narration"
    assert "Kim crosses" in segments[0]["text"]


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


def test_narration_few_shot_skips_without_example_or_fallback():
    from engine.narration_panels.few_shot import narration_few_shot_from_world

    assert narration_few_shot_from_world(None) is None
    assert narration_few_shot_from_world({}) is None
    assert narration_few_shot_from_world({"input": "", "output": ""}) is None


def test_narration_few_shot_generic_fallback_on_reprime():
    from engine.narration_panels.few_shot import narration_few_shot_from_world

    shot = narration_few_shot_from_world(None, allow_generic_fallback=True)
    assert shot is not None
    assert shot.pop("_source") == "generic"
    doc = json.loads(shot["output"])
    assert "Dana" in doc["dialogue"][0]["speaker"]
    assert "stillness" not in shot["output"].lower()
    assert "Julie" not in shot["output"]
    assert "Kim Pine" not in shot["output"]


def test_narration_few_shot_prefer_generic_ignores_world_vignette():
    from engine.narration_panels.few_shot import narration_few_shot_from_world

    example = {
        "input": "Where's Scott?",
        "output": (
            "<narration>\nKim keeps tuning without looking up.\n\n"
            'Kim Pine: "Late. Again."\n\n'
            'Stephen Stills: "If he ghosts the gig I\'m replacing him with a chair."\n'
            "</narration>"
        ),
    }
    shot = narration_few_shot_from_world(
        example,
        roster=[{"name": "Kim Pine"}, {"name": "Stephen Stills"}],
        allow_generic_fallback=True,
        prefer_generic=True,
    )
    assert shot is not None
    assert shot.pop("_source") == "generic"
    assert "Where's Scott?" not in shot["input"]
    assert "Late. Again." not in shot["output"]


def test_narration_few_shot_rejects_wheres_scott_when_scott_on_roster():
    from engine.narration_panels.few_shot import narration_few_shot_from_world

    example = {
        "input": "Where's Scott?",
        "output": (
            "<narration>\nKim keeps tuning without looking up.\n\n"
            'Kim Pine: "Late. Again."\n\n'
            'Stephen Stills: "If he ghosts the gig I\'m replacing him with a chair."\n'
            "</narration>"
        ),
    }
    shot = narration_few_shot_from_world(
        example,
        roster=[
            {"name": "Scott Pilgrim"},
            {"name": "Kim Pine"},
            {"name": "Stephen Stills"},
            {"name": "Jack Doyle", "is_player": True},
        ],
        allow_generic_fallback=True,
    )
    assert shot is not None
    assert shot.pop("_source") == "generic"
    assert "Where's Scott?" not in shot["input"]


def test_narration_few_shot_rejects_off_roster_speakers():
    from engine.narration_panels.few_shot import narration_few_shot_from_world

    example = {
        "input": "Where's Scott?",
        "output": (
            "<narration>\nKim keeps tuning without looking up.\n\n"
            'Kim Pine: "Late. Again."\n\n'
            'Stephen Stills: "If he ghosts the gig I\'m replacing him with a chair."\n'
            "</narration>"
        ),
    }
    # Custom cast: Kim + Jack — Stephen must not ride in via world example.
    rejected = narration_few_shot_from_world(
        example,
        roster=[{"name": "Kim Pine"}, {"name": "Jack Doyle"}],
        fallback_generic_on_reject=False,
    )
    assert rejected is None
    fallback = narration_few_shot_from_world(
        example,
        roster=[{"name": "Kim Pine"}, {"name": "Jack Doyle"}],
        fallback_generic_on_reject=True,
    )
    assert fallback is not None
    assert fallback.pop("_source") == "generic"


def test_narration_few_shot_converts_world_prose_example():
    from engine.narration_panels.few_shot import narration_few_shot_from_world

    example = {
        "input": "Player greets the room.",
        "output": (
            "<narration>Reed nods slowly.\n"
            '"Welcome back," he says quietly.</narration>'
        ),
    }
    shot = narration_few_shot_from_world(example, roster=[{"name": "Reed"}])
    assert shot is not None
    assert shot.pop("_source") == "world"
    doc = json.loads(shot["output"])
    assert "[[D1:" in doc["narration"]


def test_resolve_narrator_few_shot_rejects_world_raw_wheres_scott():
    from engine.narration_panels.few_shot import resolve_narrator_few_shot

    example = {
        "input": "Where's Scott?",
        "output": (
            "<narration>\nKim keeps tuning.\n\n"
            'Kim Pine: "Late."\n\n'
            'Stephen Stills: "Again."\n'
            "</narration>"
        ),
    }
    roster = [
        {"name": "Scott Pilgrim"},
        {"name": "Kim Pine"},
        {"name": "Ramona Flowers"},
    ]
    assert resolve_narrator_few_shot(example, roster=roster, structured_json=True) is None


def test_resolve_narrator_few_shot_custom_opening_uses_generic_only():
    from engine.narration_panels.few_shot import resolve_narrator_few_shot

    example = {
        "input": "Player sits in awkward silence at the table.",
        "output": (
            "<narration>\nSteam rises.\n\n"
            'Kim Pine: "This is fine."\n'
            "</narration>"
        ),
    }
    assert (
        resolve_narrator_few_shot(
            example,
            roster=[{"name": "Kim Pine"}, {"name": "Ramona Flowers"}],
            custom_starting_scenario=True,
            structured_json=True,
        )
        is None
    )


def test_resolve_narrator_few_shot_never_injects_world_vignette():
    from engine.narration_panels.few_shot import resolve_narrator_few_shot

    example = {
        "input": "Player greets the room.",
        "output": (
            "<narration>Reed nods slowly.\n"
            '"Welcome back," he says quietly.</narration>'
        ),
    }
    assert (
        resolve_narrator_few_shot(example, roster=[{"name": "Reed"}], structured_json=True)
        is None
    )
