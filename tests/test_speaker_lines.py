"""Legacy [[Name]] lines still parse; live wire shape is <Name>words</>."""

from engine.narration_panels.speaker_lines import (
    format_segments_as_speaker_lines,
    parse_speaker_lines,
    speaker_lines_to_tagged_prose,
)

_ROSTER = [{"name": "Ren Carver"}, {"name": "Jordan Reed", "is_player": True}]


def test_speaker_line_becomes_dialogue_and_joins_the_next_sentence():
    raw = (
        "The truck slowed.\n"
        "[[Ren Carver]] Yeah. He's got an ex.\n"
        "[[Ren Carver]] Just park.\n"
        "She pointed at the door."
    )
    segments, diag = parse_speaker_lines(raw, _ROSTER)
    assert diag["warnings"] == []
    assert [s["type"] for s in segments] == ["narration", "dialogue", "narration"]
    assert segments[1]["speaker"] == "Ren Carver"
    assert segments[1]["text"] == "Yeah. He's got an ex. Just park."
    canon = format_segments_as_speaker_lines(segments)
    assert "[[Ren Carver]] Yeah." in canon
    assert "</Ren Carver>" not in canon
    assert "&lt;" not in canon


def test_bracket_lines_become_tagged_prose():
    tagged = speaker_lines_to_tagged_prose(
        "The truck slowed.\n[[Ren Carver]] Yeah. He's got an ex.\nShe pointed at the door.",
        _ROSTER,
    )
    assert "<Ren Carver>Yeah. He's got an ex.</>" in tagged
    assert "[[Ren Carver]]" not in tagged


def test_unknown_bracket_stays_narration():
    segments, diag = parse_speaker_lines("[[Nobody]] Hello.", _ROSTER)
    assert segments[0]["type"] == "narration"
    assert diag["warnings"]
