"""Roster-element tagged narrator prose parser."""

from __future__ import annotations

from engine.narration_panels.tagged_prose import (
    compose_tagged_prose_output_contract,
    tagged_prose_to_segments,
)

ROSTER = [{"name": "Lane Ash"}, {"name": "Ren Carver"}, {"name": "Jordan Reed", "is_player": True}]


def test_panels_from_tagged_prose_hides_wire_tags():
    from engine.narration_panels import panels_from_tagged_prose

    raw = (
        "Ren watched the sign go by.\n"
        "<Ren Carver>Park around back.</>\n"
        "She pulled her mitts off the vent.\n"
        "<Ren Carver>And listen. If Mira asks, you're just some guy.&</>"
    )
    panels = panels_from_tagged_prose(raw, characters=ROSTER)
    assert panels is not None
    assert [p["type"] for p in panels] == ["narration", "dialogue", "narration", "dialogue"]
    assert panels[1]["speaker"] == "Ren Carver"
    assert panels[1]["text"] == "Park around back."
    assert panels[3]["text"].startswith("And listen.")
    blob = " ".join(p["text"] for p in panels)
    assert "<Ren Carver>" not in blob
    assert "</>" not in blob
    assert "&</>" not in blob


def test_basic_inline_tags():
    prose = (
        "Ren stays on the futon.\n"
        "<Ren Carver>You smell like disinfectant and radiator dust, man.</Ren Carver>\n"
        "She nudges the mail away.\n"
        "<Ren Carver>No milk. It went off two days ago.</Ren Carver>"
    )
    segments, diag = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert not diag.get("error")
    assert [s["type"] for s in segments] == ["narration", "dialogue", "narration", "dialogue"]
    assert segments[1]["speaker"] == "Ren Carver"
    assert "disinfectant" in segments[1]["text"]


def test_multiline_tag_body():
    prose = (
        "<Ren Carver>Line one.\nStill talking.</Ren Carver>"
    )
    segments, _ = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert len(segments) == 1
    assert segments[0]["type"] == "dialogue"
    assert "Still talking" in segments[0]["text"]


def test_adjacent_tags():
    prose = (
        "<Lane Ash>First.</Lane Ash><Ren Carver>Second.</Ren Carver>"
    )
    segments, _ = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert [s["type"] for s in segments] == ["dialogue", "dialogue"]
    assert segments[0]["speaker"] == "Lane Ash"
    assert segments[1]["speaker"] == "Ren Carver"


def test_unknown_bare_close_is_dropped_and_scene_update_is_not_shown():
    prose = (
        "The street is empty. <Guild Officer Kesh>The table's fine.</> "
        "He stands up.\n<scene_update>Bloor Street</scene_update>"
    )
    segments, diag = tagged_prose_to_segments(prose, active_roster=ROSTER)
    blob = " ".join(str(s.get("text") or "") for s in segments)
    assert "<" not in blob
    assert "Kesh" not in blob
    assert "table" not in blob
    assert "Bloor Street" not in blob
    assert "street is empty" in blob
    assert "stands up" in blob
    assert any(str(w).startswith("unknown_speaker:Guild Officer Kesh") for w in (diag.get("warnings") or []))


def test_unknown_tag_is_dropped():
    prose = "Ren stays. <Mystery Person>Hi.</Mystery Person> The mail sits there."
    segments, diag = tagged_prose_to_segments(prose, active_roster=ROSTER)
    blob = " ".join(str(s.get("text") or "") for s in segments)
    assert "Hi" not in blob
    assert "Mystery" not in blob
    assert "mail" in blob
    assert any(str(w).startswith("unknown_speaker:") for w in (diag.get("warnings") or []))


def test_untagged_name_stays_in_narration():
    prose = "Mira waves from the door."
    segments, diag = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert segments[0]["type"] == "narration"
    assert "Mira" in segments[0]["text"]
    assert not diag.get("warnings")


def test_fuzzy_tag_name():
    prose = "<Ren>We need milk.</Ren>"
    segments, _ = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert segments[0]["type"] == "dialogue"
    assert segments[0]["speaker"] == "Ren Carver"


def test_narration_wrapper_stripped():
    prose = "<narration>\nPlain beat.\n<Ren Carver>Hey.</Ren Carver>\n</narration>"
    segments, _ = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert segments[-1]["speaker"] == "Ren Carver"


def test_escaped_history_angle_brackets_stay_in_narration():
    prose = "He reads &lt;scene_update&gt; off the wall. <Ren Carver>Ignore that.</Ren Carver>"
    segments, _ = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert segments[0]["type"] == "narration"
    assert "&lt;scene_update&gt;" in segments[0]["text"]
    assert segments[1]["type"] == "dialogue"


def test_bare_close_uses_the_opening_name():
    prose = "Ren stays on the futon.\n<Ren Carver>You smell like disinfectant.</>\nShe nods."
    segments, diag = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert not diag.get("warnings")
    assert segments[1]["type"] == "dialogue"
    assert segments[1]["speaker"] == "Ren Carver"
    assert segments[1]["text"] == "You smell like disinfectant."


def test_output_contract_lists_roster_tags():
    block = compose_tagged_prose_output_contract(ROSTER, player_name="Jordan Reed")
    assert "<Lane Ash>Spoken line here.</Lane Ash>" in block
    assert "<Name>Spoken line here.</>" not in block
    assert "close with </> only" not in block.lower()
    assert "Jordan Reed" in block
    assert "exact display name" in block.lower()
    assert "whole reply" not in block


def test_output_contract_sample_survives_light_compile():
    block = compose_tagged_prose_output_contract(ROSTER, light=True, player_name="Jordan Reed")
    assert "<Lane Ash>Spoken line here.</Lane Ash>" in block


PLACES = [
    {"name": "Crossing Gate"},
    {"name": "Ember Market"},
    {"name": "North Corner (Ember Market)", "parent": "Ember Market"},
    {"name": "Caldera Rim"},
    {"name": "Cinder Chapel"},
]


def test_output_contract_requires_scene_update_when_unlocked():
    block = compose_tagged_prose_output_contract(
        ROSTER, allow_scene_update=True, player_name="Jordan Reed"
    )
    assert "Site changes:" in block
    assert "<scene_update>Exact site name</scene_update>" in block
    assert "sentence count is the prose" in block.lower()
    assert "different named establishment" in block.lower()
    assert "street right outside" not in block.lower()
    assert "updates location from that tag alone" in block.lower()
    locked = compose_tagged_prose_output_contract(ROSTER, player_name="Jordan Reed")
    assert "<scene_update>Exact site name</scene_update>" not in locked


def test_place_tag_examples_use_other_authored_sites():
    block = compose_tagged_prose_output_contract(
        ROSTER,
        allow_scene_update=True,
        player_name="Jordan Reed",
        places=PLACES,
        current_scene="Crossing Gate",
    )
    assert "<scene_update>Ember Market</scene_update>\n<Lane Ash>Spoken line here.</Lane Ash>" in block
    assert "<scene_update>Caldera Rim</scene_update>\n<Lane Ash>Spoken line here.</Lane Ash>" in block
    assert "<scene_update>Crossing Gate</scene_update>" not in block
    assert "<scene_update>North Corner (Ember Market)</scene_update>" not in block
    assert "<scene_update>Exact site name</scene_update>" not in block
    assert "place this beat reached" in block.lower()


def test_stray_close_tag_is_not_stored_as_narration():
    raw = (
        "Ren Carver turns the key over.\n"
        "<Ren Carver>You know I'm gonna use this to steal your good headphones, right.</>\n"
        "</>"
    )
    segments, _diag = tagged_prose_to_segments(raw, active_roster=ROSTER)
    texts = [str(seg.get("text") or "") for seg in segments]
    assert "</>" not in texts
    assert any(seg.get("speaker") == "Ren Carver" for seg in segments)
    from engine.narration_panels.tagged_prose import format_segments_as_tagged_text

    stored = format_segments_as_tagged_text(segments)
    assert stored.strip().endswith("</>")
    assert "\n</>" not in stored
    assert stored.count("</>") == 1


def test_output_contract_requires_present_with_offscene_speech_tags():
    block = compose_tagged_prose_output_contract(
        ROSTER, allow_scene_update=True, player_name="Jordan Reed"
    )
    assert "<present>" in block
    assert "dialogue alone does not" in block.lower()
    assert "asked to meet at the new site" in block.lower()
    assert "sidewalk" in block.lower()
    assert "stayed behind" in block.lower()
    assert "excluding anyone who left" in block.lower()


def test_final_roster_drops_a_removed_speakers_line_and_keeps_the_sentence():
    from engine.narration_panels.tagged_prose import narration_for_final_roster

    prose = (
        "Kesh taps the ledger.\n"
        "<Guild Officer Kesh>Stall permit.</>\n"
        "<Ren Carver>It's in the tin.</>"
    )
    text, segments, warnings = narration_for_final_roster(
        prose,
        [{"name": "Ren Carver", "character_id": "ren_carver"}],
    )
    assert any(w.startswith("unknown_speaker:Guild Officer Kesh") for w in warnings)
    assert "Stall permit" not in text
    assert "Kesh taps the ledger" in text
    assert "It's in the tin" in text
    assert any(seg.get("speaker") == "Ren Carver" for seg in segments)
