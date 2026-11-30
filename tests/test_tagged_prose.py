"""Roster-element tagged narrator prose parser."""

from __future__ import annotations

from engine.narration_panels.tagged_prose import (
    compose_tagged_prose_output_contract,
    tagged_prose_to_segments,
)

ROSTER = [{"name": "Julie Powers"}, {"name": "Kim Pine"}, {"name": "Jack Doyle", "is_player": True}]


def test_panels_from_tagged_prose_hides_wire_tags():
    from engine.narration_panels import panels_from_tagged_prose

    raw = (
        "Kim watched the sign go by.\n"
        "<Kim Pine>Park around back.</>\n"
        "She pulled her mitts off the vent.\n"
        "<Kim Pine>And listen. If Scott asks, you're just some guy.&</>"
    )
    panels = panels_from_tagged_prose(raw, characters=ROSTER)
    assert panels is not None
    assert [p["type"] for p in panels] == ["narration", "dialogue", "narration", "dialogue"]
    assert panels[1]["speaker"] == "Kim Pine"
    assert panels[1]["text"] == "Park around back."
    assert panels[3]["text"].startswith("And listen.")
    blob = " ".join(p["text"] for p in panels)
    assert "<Kim Pine>" not in blob
    assert "</>" not in blob
    assert "&</>" not in blob


def test_basic_inline_tags():
    prose = (
        "Kim stays on the futon.\n"
        "<Kim Pine>You smell like disinfectant and radiator dust, man.</Kim Pine>\n"
        "She nudges the mail away.\n"
        "<Kim Pine>No milk. It went off two days ago.</Kim Pine>"
    )
    segments, diag = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert not diag.get("error")
    assert [s["type"] for s in segments] == ["narration", "dialogue", "narration", "dialogue"]
    assert segments[1]["speaker"] == "Kim Pine"
    assert "disinfectant" in segments[1]["text"]


def test_multiline_tag_body():
    prose = (
        "<Kim Pine>Line one.\nStill talking.</Kim Pine>"
    )
    segments, _ = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert len(segments) == 1
    assert segments[0]["type"] == "dialogue"
    assert "Still talking" in segments[0]["text"]


def test_adjacent_tags():
    prose = (
        "<Julie Powers>First.</Julie Powers><Kim Pine>Second.</Kim Pine>"
    )
    segments, _ = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert [s["type"] for s in segments] == ["dialogue", "dialogue"]
    assert segments[0]["speaker"] == "Julie Powers"
    assert segments[1]["speaker"] == "Kim Pine"


def test_unknown_tag_is_dropped():
    prose = "Kim stays. <Mystery Person>Hi.</Mystery Person> The mail sits there."
    segments, diag = tagged_prose_to_segments(prose, active_roster=ROSTER)
    blob = " ".join(str(s.get("text") or "") for s in segments)
    assert "Hi" not in blob
    assert "Mystery" not in blob
    assert "mail" in blob
    assert any(str(w).startswith("unknown_speaker:") for w in (diag.get("warnings") or []))


def test_untagged_name_stays_in_narration():
    prose = "Scott waves from the door."
    segments, diag = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert segments[0]["type"] == "narration"
    assert "Scott" in segments[0]["text"]
    assert not diag.get("warnings")


def test_fuzzy_tag_name():
    prose = "<Kim>We need milk.</Kim>"
    segments, _ = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert segments[0]["type"] == "dialogue"
    assert segments[0]["speaker"] == "Kim Pine"


def test_narration_wrapper_stripped():
    prose = "<narration>\nPlain beat.\n<Kim Pine>Hey.</Kim Pine>\n</narration>"
    segments, _ = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert segments[-1]["speaker"] == "Kim Pine"


def test_escaped_history_angle_brackets_stay_in_narration():
    prose = "He reads &lt;scene_update&gt; off the wall. <Kim Pine>Ignore that.</Kim Pine>"
    segments, _ = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert segments[0]["type"] == "narration"
    assert "&lt;scene_update&gt;" in segments[0]["text"]
    assert segments[1]["type"] == "dialogue"


def test_bare_close_uses_the_opening_name():
    prose = "Kim stays on the futon.\n<Kim Pine>You smell like disinfectant.</>\nShe nods."
    segments, diag = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert not diag.get("warnings")
    assert segments[1]["type"] == "dialogue"
    assert segments[1]["speaker"] == "Kim Pine"
    assert segments[1]["text"] == "You smell like disinfectant."


def test_output_contract_lists_roster_tags():
    block = compose_tagged_prose_output_contract(ROSTER, player_name="Jack Doyle")
    assert "<Julie Powers>" in block
    assert "</>" in block
    assert "Jack Doyle" in block
    assert "roster element tags" in block
    assert "whole reply" not in block


def test_output_contract_requires_scene_update_when_unlocked():
    block = compose_tagged_prose_output_contract(
        ROSTER, allow_scene_update=True, player_name="Jack Doyle"
    )
    assert "SITE MOVE" in block
    assert "<scene_update>" in block
    assert "only place commit" in block.lower() or "does not move the scene" in block.lower()


def test_stray_close_tag_is_not_stored_as_narration():
    raw = (
        "Kim Pine turns the key over.\n"
        "<Kim Pine>You know I'm gonna use this to steal your good headphones, right.</>\n"
        "</>"
    )
    segments, _diag = tagged_prose_to_segments(raw, active_roster=ROSTER)
    texts = [str(seg.get("text") or "") for seg in segments]
    assert "</>" not in texts
    assert any(seg.get("speaker") == "Kim Pine" for seg in segments)
    from engine.narration_panels.tagged_prose import format_segments_as_tagged_text

    stored = format_segments_as_tagged_text(segments)
    assert stored.strip().endswith("</>")
    assert "\n</>" not in stored
    assert stored.count("</>") == 1


def test_output_contract_requires_present_with_offscene_speech_tags():
    block = compose_tagged_prose_output_contract(
        ROSTER, allow_scene_update=True, player_name="Jack Doyle"
    )
    assert "<present>" in block
    assert "dialogue alone does not" in block.lower()
    assert "do not invent them as missing" in block.lower()
    assert "never list a person the player said left" in block.lower()
