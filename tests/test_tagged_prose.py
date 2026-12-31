"""Roster-element tagged narrator prose parser."""

from __future__ import annotations

import pytest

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
        "Ren stays on the cot.\n"
        "<Ren Carver>You smell like wet ash and lamp smoke, man.</Ren Carver>\n"
        "She nudges the ledger away.\n"
        "<Ren Carver>No salt. The last vial cracked two days ago.</Ren Carver>"
    )
    segments, diag = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert not diag.get("error")
    assert [s["type"] for s in segments] == ["narration", "dialogue", "narration", "dialogue"]
    assert segments[1]["speaker"] == "Ren Carver"
    assert "wet ash" in segments[1]["text"]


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
        "He stands up.\n<scene_update>Crossing Road</scene_update>"
    )
    segments, diag = tagged_prose_to_segments(prose, active_roster=ROSTER)
    blob = " ".join(str(s.get("text") or "") for s in segments)
    assert "<" not in blob
    assert "Kesh" not in blob
    assert "table" not in blob
    assert "Crossing Road" not in blob
    assert "street is empty" in blob
    assert "stands up" not in blob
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
    prose = "Ren stays on the cot.\n<Ren Carver>You smell like wet ash.</>\nShe nods."
    segments, diag = tagged_prose_to_segments(prose, active_roster=ROSTER)
    assert not diag.get("warnings")
    assert segments[1]["type"] == "dialogue"
    assert segments[1]["speaker"] == "Ren Carver"
    assert segments[1]["text"] == "You smell like wet ash."


def test_output_contract_lists_roster_tags():
    block = compose_tagged_prose_output_contract(ROSTER, player_name="Jordan Reed")
    assert "<Lane Ash>Spoken line here.</Lane Ash>" in block
    assert "<Name>Spoken line here.</>" not in block
    assert "close with </> only" not in block.lower()
    assert "Jordan Reed" in block
    assert "exact display name" in block.lower()
    assert "whole reply" not in block
    assert 'item Lane Ash "silver compass" take' in block
    assert 'item Jordan Reed "silver compass" drop' in block
    assert "<ledger>\nnone\n</ledger>" in block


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
    assert "Place: <now> names the place where this beat opened." in block
    assert "<scene_update>Exact site name</scene_update>" in block
    assert "another named establishment" in block.lower()
    assert "street right outside" not in block.lower()
    assert "moves the story by this tag alone" in block.lower()
    assert "python" not in block.lower()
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
    assert "may be met there: list them in <present> too when this beat shows them" in block
    assert "<present>none</present> only when nobody does and this beat shows nobody" in block
    assert "for everybody who is in the scene from then on" in block
    assert "stays behind, or has left, has no line and does not speak" in block
    # Ids of secrets and goals are never shown to the narrator, so no line may ask for them.
    assert "secret and agenda" not in block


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


def test_unclosed_speech_for_someone_off_the_roster_drops_that_paragraph():
    from engine.narration_panels.tagged_prose import narration_for_final_roster

    prose = (
        "Ren sets the scale on the crate.\n"
        "<Ren Carver>It's in sight.</>\n"
        "<Guild Officer Kesh>Market opens on the bell.\n"
        "\n"
        "The fog stays in the lane."
    )
    text, _segments, warnings = narration_for_final_roster(
        prose,
        [{"name": "Ren Carver", "character_id": "ren_carver"}],
    )
    assert any(w.startswith("unknown_speaker:Guild Officer Kesh") for w in warnings)
    assert "Market opens on the bell" not in text
    assert "<Guild Officer Kesh>" not in text
    assert "It's in sight" in text
    assert "The fog stays in the lane." in text


def test_unclosed_off_roster_speech_stops_at_the_next_speaker():
    from engine.narration_panels.tagged_prose import narration_for_final_roster

    prose = (
        "Ren sets the scale.\n"
        "<Ren Carver>It is in sight.</>\n"
        "<Guild Officer Kesh>Market opens on the bell.\n"
        "<Ren Carver>Then we wait.</>"
    )
    text, _segments, warnings = narration_for_final_roster(
        prose,
        [{"name": "Ren Carver", "character_id": "ren_carver"}],
    )
    assert any(w.startswith("unknown_speaker:Guild Officer Kesh") for w in warnings)
    assert "Market opens on the bell" not in text
    assert "<Guild Officer Kesh>" not in text
    assert "It is in sight" in text
    assert "Then we wait" in text


def test_a_sentence_that_names_another_band_is_dropped():
    from engine.narration_panels.tagged_prose import narration_for_final_roster

    prose = (
        "The awning sags in the afternoon light.\n\n"
        "Lanterns burn against the fog.\n\n"
        "Ren squints up the trail after dusk.\n\n"
        "<Ren Carver>I'm not standing here after dusk.</>\n\n"
        "<Ren Carver>The scale stays where we can see it.</>"
    )
    text, _segments, warnings = narration_for_final_roster(
        prose,
        [{"name": "Ren Carver", "character_id": "ren_carver"}],
        context={"chrono": {"enabled": True, "minutes": 900}},
    )
    assert "afternoon light" in text
    assert "Lanterns burn against the fog." in text
    assert "after dusk" not in text.lower()
    assert "The scale stays where we can see it." in text
    assert any(w == "other_band:Dusk" for w in warnings)


def test_a_plan_or_noun_that_mentions_another_band_stays():
    from engine.narration_panels.tagged_prose import narration_for_final_roster

    prose = (
        "Jordan slides Mira the cipher for the night's Free Company run.\n\n"
        "<Mira Ashford>The gate won't stay open past dusk.</>\n\n"
        "<Mira Ashford>We'll move at dawn, or we don't move.</>"
    )
    text, _segments, warnings = narration_for_final_roster(
        prose,
        [{"name": "Mira Ashford", "character_id": "mira_ashford"}],
        context={"chrono": {"enabled": True, "minutes": 900}},
    )
    assert "night's Free Company run" in text
    assert "past dusk" in text
    assert "We'll move at dawn" in text
    assert not any(str(w).startswith("other_band:") for w in warnings)


def test_a_greeting_that_only_names_a_band_stays():
    from engine.narration_panels.tagged_prose import narration_for_final_roster

    prose = "<Ren Carver>Good morning.</>"
    text, _segments, warnings = narration_for_final_roster(
        prose,
        [{"name": "Ren Carver", "character_id": "ren_carver"}],
        context={"chrono": {"enabled": True, "minutes": 900}},
    )
    assert "<Ren Carver>" in text
    assert "Good morning." in text
    assert not any(str(w).startswith("other_band:") for w in warnings)


def test_a_sentence_that_says_the_clock_already_moved_is_dropped():
    from engine.narration_panels.tagged_prose import narration_for_final_roster

    roster = [{"name": "Ren Carver", "character_id": "ren_carver"}]
    prose = (
        "The awning sags in the afternoon light.\n\n"
        "Lanterns burn against the fog.\n\n"
        "The walk takes two hours if they leave now.\n\n"
        "<Ren Carver>It's been two hours.</>\n\n"
        "<Ren Carver>The clock's running.</>\n\n"
        "<Ren Carver>The scale stays where we can see it.</>"
    )
    context = {"chrono": {"enabled": True, "minutes": 900}, "turn_count": 3}
    text, _segments, warnings = narration_for_final_roster(prose, roster, context=context)
    assert "afternoon light" in text
    assert "Lanterns burn against the fog." in text
    assert "takes two hours" in text
    assert "been two hours" not in text.lower()
    assert "clock" not in text.lower()
    assert "The scale stays where we can see it." in text
    assert "elapsed_time" in warnings
    skipped = narration_for_final_roster(
        "<Ren Carver>It's been two hours.</>",
        roster,
        context={
            "chrono": {"enabled": True, "minutes": 900},
            "turn_count": 4,
            "_explicit_time_skip_applied": {"turn": 4},
        },
    )[0]
    assert "been two hours" in skipped.lower()


def test_untagged_sentence_that_stages_an_absent_person_is_dropped():
    from types import SimpleNamespace

    from engine.narration_panels.tagged_prose import narration_for_final_roster

    kesh = {
        "name": "Guild Officer Kesh",
        "character_id": "guild_officer_kesh",
        "appearance": "Gray Guild sash, ledger board, ash-filter mask pushed up on forehead.",
    }
    mira = {
        "name": "Mira Ashford",
        "character_id": "mira_ashford",
        "appearance": "Lean build, ash-stained coat, Guild-gray scarf at the throat. Ash-filter mask hanging at chest.",
    }
    ren = {"name": "Ren Carver", "character_id": "ren_carver", "appearance": "Brass scale, salt-stained apron."}
    context = {
        "characters": [ren],
        "state_manager": SimpleNamespace(characters={
            "guild_officer_kesh": kesh,
            "mira_ashford": mira,
            "ren_carver": ren,
        }),
    }
    prose = (
        "Ren sets the brass scale down on the sacking.\n\n"
        "She glances toward the gate road, where a gray sash has been working the queue since dawn.\n\n"
        "The gray-sash officer at the far end of the lane had noticed them anyway.\n\n"
        "<Ren Carver>Kesh walked the whole line twice already.</>\n\n"
        "The awning sags."
    )
    text, _segments, warnings = narration_for_final_roster(
        prose,
        [ren],
        context=context,
    )
    assert "Ren sets the brass scale down on the sacking." in text
    assert "gray sash" not in text.lower()
    assert "gray-sash" not in text.lower()
    assert "Kesh walked the whole line twice already." in text
    quoted, _segments, quoted_warnings = narration_for_final_roster(
        'Ren says, "Kesh doesn\'t mark chits for sport." The awning sags.',
        [ren],
        context=context,
    )
    assert "Kesh doesn't mark chits for sport." in quoted
    assert not any(str(item).startswith("absent_staging:") for item in quoted_warnings)
    assert "The awning sags." in text
    assert any(w == "absent_staging:Guild Officer Kesh" for w in warnings)
    # A look shared with someone else is not a private mark.
    shared, _segments, shared_warnings = narration_for_final_roster(
        "An ash-filter mask hangs on the peg.",
        [ren],
        context=context,
    )
    assert "ash-filter mask" in shared
    assert shared_warnings == []


def test_action_between_an_absent_speakers_tags_is_dropped():
    from types import SimpleNamespace

    from engine.narration_panels.tagged_prose import narration_for_final_roster

    kesh = {
        "name": "Guild Officer Kesh",
        "character_id": "guild_officer_kesh",
        "appearance": "Gray Guild sash, ledger board, ash-filter mask pushed up on forehead.",
    }
    ren = {"name": "Ren Carver", "character_id": "ren_carver"}
    context = {
        "characters": [ren],
        "state_manager": SimpleNamespace(characters={"guild_officer_kesh": kesh, "ren_carver": ren}),
    }
    prose = (
        "<scene_update>Ember Market</scene_update>\n"
        "<present>Ren Carver</present>\n"
        "Ren set the brass scale down on a crate.\n"
        "A gray sash hove into the fog, and Guild Officer Kesh walked the ring.\n\n"
        "<Guild Officer Kesh>Scales in the open.</>\n\n"
        "She stopped short of the crate and let her eyes go over the beam.\n\n"
        "<Guild Officer Kesh>Carver. You're on my sheet.</>\n\n"
        "Ren kept his hand on the beam.\n\n"
        "Behind the grille, a gray-sashed scribe lifts his head."
    )
    text, _segments, warnings = narration_for_final_roster(prose, [ren], context=context)
    assert "Ren set the brass scale down on a crate." in text
    assert "Ren kept his hand on the beam." in text
    assert "She stopped short" not in text
    assert "Scales in the open" not in text
    assert "Guild Officer Kesh" not in text
    assert "gray sash" not in text.lower()
    assert "gray-sashed" not in text.lower()
    assert any(w.startswith("unknown_speaker:") for w in warnings)
    kept = narration_for_final_roster(
        "<Guild Officer Kesh>Hold the lane.</>\n\nRen shrugged and stayed.\n\n"
        "<Guild Officer Kesh>Then we wait.</>",
        [ren],
        context=context,
    )[0]
    assert "Ren shrugged and stayed." in kept
    assert "Hold the lane" not in kept
    mira = {
        "name": "Mira Ashford",
        "character_id": "mira_ashford",
        "appearance": "Guild-gray scarf at the throat.",
    }
    chapel_context = {
        "characters": [ren],
        "state_manager": SimpleNamespace(
            characters={"mira_ashford": mira, "ren_carver": ren}
        ),
    }
    chapel = narration_for_final_roster(
        "Mira doesn't stop walking.\n"
        "<Mira Ashford>The ash sits in the lung.</>\n"
        "She passes the benches and stops short of the basin.\n"
        "Ren kept his hand on the beam.",
        [ren],
        context=chapel_context,
    )[0]
    assert "doesn't stop walking" not in chapel
    assert "ash sits" not in chapel
    assert "She passes the benches" not in chapel
    assert "Ren kept his hand on the beam." in chapel
    only_tag = narration_for_final_roster(
        "<Mira Ashford>The ash sits in the lung.</>\n"
        "She passes the benches and stops short of the basin.\n"
        "Ren kept his hand on the beam.",
        [ren],
        context=chapel_context,
    )[0]
    assert "She passes the benches" not in only_tag
    assert "Ren kept his hand on the beam." in only_tag
    stayed = narration_for_final_roster(
        "Ren sets the scale. She watches the lane.",
        [ren],
        context=chapel_context,
    )[0]
    assert "She watches the lane." in stayed
    after_tag = narration_for_final_roster(
        "Ren sets the scale. <Mira Ashford>I will go.</> She passes the benches. "
        "Ren kept his hand on the beam.",
        [ren],
        context=chapel_context,
    )[0]
    assert "Ren sets the scale." in after_tag
    assert "I will go" not in after_tag
    assert "She passes the benches" not in after_tag
    assert "Ren kept his hand on the beam." in after_tag


def test_a_later_place_tag_for_a_different_site_drops_the_tail():
    from engine.narration_panels.tagged_prose import drop_later_conflicting_scene_tag

    prose = (
        "<scene_update>Ember Market</scene_update>\n"
        "<present>Ren Carver</present>\n"
        "<Ren Carver>Quieter, sure.</>\n"
        "<scene_update>Crossing Gate</scene_update>\n"
        "<present>Ren Carver</present>\n"
        "At the gate, Guild Officer Kesh came up the lane."
    )
    text, warnings = drop_later_conflicting_scene_tag(prose)
    assert warnings == ["later_scene_tag:Crossing Gate"]
    assert "Quieter, sure." in text
    assert "At the gate" not in text
    assert "Crossing Gate" not in text
    from engine.location.narrator_scene import scene_label_from_raw_response

    assert scene_label_from_raw_response(text) == "Ember Market"
    assert scene_label_from_raw_response(prose) == "Ember Market"


def test_a_later_place_tag_for_the_same_site_stays():
    from engine.narration_panels.tagged_prose import drop_later_conflicting_scene_tag

    prose = (
        "<scene_update>Ember Market</scene_update>\n"
        "The ring is quiet.\n"
        "<scene_update>Ember Market</scene_update>\n"
        "Ren checks the scale."
    )
    text, warnings = drop_later_conflicting_scene_tag(prose)
    assert warnings == []
    assert "Ren checks the scale." in text


def test_a_leading_the_is_the_same_catalog_site():
    from types import SimpleNamespace

    from engine.location.narrator_scene import scene_label_from_raw_response
    from engine.narration_panels.tagged_prose import drop_later_conflicting_scene_tag

    context = {
        "scene": "Ember Market",
        "state_manager": SimpleNamespace(locations=[
            {"id": "ember-market", "name": "Ember Market", "parent": ""},
            {"id": "crossing-gate", "name": "Crossing Gate", "parent": ""},
        ]),
    }
    same = (
        "<scene_update>Ember Market</scene_update>\n"
        "<scene_update>the Ember Market</scene_update>\n"
        "<Ren Carver>The scale stays.</>"
    )
    text, warnings = drop_later_conflicting_scene_tag(same, context=context)
    assert warnings == []
    assert "The scale stays." in text
    assert scene_label_from_raw_response(text) == "Ember Market"
    other = (
        "<scene_update>Ember Market</scene_update>\n"
        "<Ren Carver>The scale stays.</>\n"
        "<scene_update>Crossing Gate</scene_update>\n"
        "At the gate the bell rings."
    )
    dropped, later = drop_later_conflicting_scene_tag(other, context=context)
    assert later == ["later_scene_tag:Crossing Gate"]
    assert "The scale stays." in dropped
    assert "At the gate" not in dropped
    assert "Crossing Gate" not in dropped
    assert scene_label_from_raw_response(dropped) == "Ember Market"


@pytest.mark.parametrize("line, tagged", [
    ("Мира Орлова: «Пойдём.»", "<Мира Орлова>Пойдём.</>"),
    ('Туман. Мира: "Пойдём." Они идут.', "Туман. <Мира Орлова>Пойдём.</> Они идут."),
    ("田中 美咲：「行こう。」", "<田中 美咲>行こう。</>"),
    ("美咲: 「行こう。」", "<田中 美咲>行こう。</>"),
    ("Łukasz Żak: „Chodź.”", "<Łukasz Żak>Chodź.</>"),
    ('Łukasz Żak: "Chodź."', "<Łukasz Żak>Chodź.</>"),
    ("Élodie Brun : « Viens. »", "<Élodie Brun>Viens.</>"),
    ('Ren Carver: "Come on."', "<Ren Carver>Come on.</>"),
    ('Правила: "Не входить."', 'Правила: "Не входить."'),
    ("<Мира Орлова>Пойдём.</>", "<Мира Орлова>Пойдём.</>"),
])
def test_a_speaker_without_tags_is_recognised_in_any_alphabet(line, tagged):
    from engine.narration_panels.tagged_prose_repair import repair_tagged_narrator_raw

    roster = [{"name": n} for n in ("Ren Carver", "Мира Орлова", "田中 美咲", "Łukasz Żak", "Élodie Brun")]
    assert repair_tagged_narrator_raw(line, roster)[0] == tagged
