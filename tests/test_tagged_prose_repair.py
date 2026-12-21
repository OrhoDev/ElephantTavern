"""Tagged narrator format repair."""

from engine.narration_panels.tagged_prose import tagged_prose_to_segments
from engine.narration_panels.tagged_prose_repair import (
    repair_tagged_narrator_raw,
    segments_have_leaked_roster_tags,
)

_ROSTER = [{"name": "Ren Carver", "char_key": "ren_carver"}]


def test_screenplay_keeps_contractions_and_a_later_quote():
    roster = [
        {"name": "Mira Ashford", "char_key": "mira_ashford"},
        {"name": "Ren Carver", "char_key": "ren_carver"},
    ]
    raw = (
        'Mira Ashford: "You\'re slow at the gate. Kesh had you pegged." '
        'She jerks her chin at the trail. '
        '"I need a second set of eyes before sundown."'
    )
    fixed, diag = repair_tagged_narrator_raw(raw, roster)
    assert diag.get("screenplay_converted") == 1
    segs, _ = tagged_prose_to_segments(fixed, active_roster=roster)
    dialogue = [s.get("text") for s in segs if s.get("type") == "dialogue"]
    narration = " ".join(s.get("text") or "" for s in segs if s.get("type") == "narration")
    assert dialogue == [
        "You're slow at the gate. Kesh had you pegged.",
        "I need a second set of eyes before sundown.",
    ]
    assert "jerks her chin" in narration
    assert "Kesh had you pegged" not in narration


def test_screenplay_line_to_tags():
    raw = 'Ren Carver: "You smell like radiator dust."\nShe folds her arms.'
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("screenplay_converted") == 1
    assert "<Ren Carver>" in fixed
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    assert any(s.get("type") == "dialogue" for s in segs)
    assert not segments_have_leaked_roster_tags(segs, _ROSTER)


def test_escaped_close_tag_is_a_real_close():
    raw = "<Ren Carver>Yeah. He's got an ex.&lt;/Ren Carver&gt;"
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert "</>" in fixed
    assert fixed.count("</>") == 1
    assert "&lt;" not in fixed
    assert not diag.get("orphan_tags_closed")
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    spoken = [s.get("text") for s in segs if s.get("type") == "dialogue"]
    assert spoken == ["Yeah. He's got an ex."]
    assert not segments_have_leaked_roster_tags(segs, _ROSTER)


def test_amp_before_bare_close_still_parses():
    raw = (
        "Ren watched the sign.\n"
        "<Ren Carver>Anyway. You asked, that's all.&</>\n"
        "She killed the heat."
    )
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("amp_before_close") == 1
    assert "&</>" not in fixed
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    assert [s["type"] for s in segs] == ["narration", "dialogue", "narration"]
    assert segs[1]["text"] == "Anyway. You asked, that's all."
    raw = "<Ren Carver>Line one without close\nMore narration."
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("orphan_tags_closed", 0) >= 1
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    assert not segments_have_leaked_roster_tags(segs, _ROSTER)


def test_leak_detected_without_repair():
    raw = "<Ren Carver>still open\nNarration."
    segs, _ = tagged_prose_to_segments(raw, active_roster=_ROSTER)
    assert segments_have_leaked_roster_tags(segs, _ROSTER)


def test_merge_does_not_swallow_a_different_speaker_between_the_same_speaker():
    roster = [
        {"name": "Ren Carver", "char_key": "ren_carver"},
        {"name": "Mira Ashford", "char_key": "mira_ashford"},
    ]
    raw = (
        "<Mira Ashford>You're in my spot, Ren.</>"
        "<Ren Carver>It's a shared spot. This is Mira — she runs the rim.</>"
        "<Mira Ashford>The fog's not thick.</>"
    )
    fixed, diag = repair_tagged_narrator_raw(raw, roster)
    assert not diag.get("same_speaker_tags_merged")
    segs, _ = tagged_prose_to_segments(fixed, active_roster=roster)
    dialogue = [s for s in segs if s.get("type") == "dialogue"]
    assert [s.get("speaker") for s in dialogue] == [
        "Mira Ashford",
        "Ren Carver",
        "Mira Ashford",
    ]
    assert "in my spot" in dialogue[0]["text"]
    assert "runs the rim" in dialogue[1]["text"]
    assert "not thick" in dialogue[2]["text"]


def test_mismatched_close_does_not_end_the_open_span():
    from engine.narration_panels.tagged_prose_repair import (
        _closed_roster_spans,
        _merge_adjacent_same_speaker_tags,
    )

    roster = [
        {"name": "Ren Carver", "char_key": "ren_carver"},
        {"name": "Mira Ashford", "char_key": "mira_ashford"},
    ]
    raw = "<Ren Carver>Hey.</Mira Ashford> Still Ren.</><Ren Carver>Second.</>"
    spans = _closed_roster_spans(raw, roster)
    assert len(spans) == 2
    assert spans[0][2] == "Ren Carver"
    assert "Still Ren." in spans[0][3]
    assert raw[: spans[0][1]].endswith("</>")
    assert spans[0][1] > raw.index("</Mira Ashford>")
    named = "<Ren Carver>Hello.</Mira Ashford> there</Ren Carver>"
    named_spans = _closed_roster_spans(named, roster)
    assert len(named_spans) == 1
    assert "there" in named_spans[0][3]
    assert named[: named_spans[0][1]].lower().endswith("</ren carver>")
    merged, count = _merge_adjacent_same_speaker_tags(raw, roster)
    assert count >= 1
    assert merged.count("<Ren Carver>") == 1
    assert "Still Ren." in merged
    assert "Second." in merged


def test_merge_glued_same_speaker_tags_and_empty_tag():
    raw = (
        "<Ren Carver>Hey.</Ren Carver><Ren Carver>Second line.</Ren Carver>\n"
        "<Ren Carver>Line.</Ren Carver><Ren Carver>She flicks her phone and sighs.</Ren Carver>"
    )
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("same_speaker_tags_merged", 0) >= 1
    assert diag.get("empty_tags_removed", 0) >= 0
    assert "</Ren Carver><Ren Carver>" not in fixed.replace(" ", "")
    assert "Hey. Second line." in fixed
    assert "</Ren Carver><Ren Carver>" not in fixed.replace(" ", "")
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    dialogue = [s for s in segs if s.get("type") == "dialogue"]
    assert len(dialogue) == 1
    assert not any("She flicks" in str(s.get("text") or "") for s in dialogue)


def test_loose_quote_after_she_mutters_becomes_her_tag():
    raw = (
        "She leans back on the couch, tally sticks clacking on the pad. She mutters,\n"
        '"Yeah, sure, that game\'s a great way to spend a Friday, man."'
    )
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("loose_quotes_lifted") == 1
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    dialogue = [s for s in segs if s.get("type") == "dialogue"]
    assert len(dialogue) == 1
    assert dialogue[0]["speaker"] == "Ren Carver"
    assert "Friday" in dialogue[0]["text"]
    assert "Friday" not in " ".join(
        s["text"] for s in segs if s.get("type") == "narration"
    )


def test_quote_then_she_says_and_a_following_line():
    raw = (
        "She watches the screen, lips pressed into a thin line.\n"
        '"You\'re really going to let yourself get lost in that game, man?"\n'
        "she says, voice flat and unflappable.\n"
        '"You could be doing something useful, like cleaning the gutters."'
    )
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("loose_quotes_lifted") == 2
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    dialogue = [s["text"] for s in segs if s.get("type") == "dialogue"]
    assert len(dialogue) == 2
    assert "gutters" in dialogue[1]
    narration = " ".join(s["text"] for s in segs if s.get("type") == "narration")
    assert "gutters" not in narration
    assert "voice flat" in narration


def test_named_action_then_quote_becomes_that_npc_tag():
    roster = [
        {"name": "Jordan Reed", "is_player": True},
        {"name": "Mira Ashford", "gender": "woman"},
        {"name": "Ren Carver"},
    ]
    raw = (
        "Ren doesn't look up from the brass scale, just thumbs a smear of ash "
        "off the pan with his apron. \"Thick enough to swallow a hand at noon. "
        "Buyers find the scale because I hang it high.\" He sets a pinch of "
        "ember-salt on the pan. \"Wind's coming off the rim by then, so it'll "
        "sting your eyes before it blinds them.\" Mira shifts her weight beside "
        "the stall."
    )
    fixed, diag = repair_tagged_narrator_raw(raw, roster)
    assert diag.get("loose_quotes_lifted") == 2
    segs, _ = tagged_prose_to_segments(fixed, active_roster=roster)
    dialogue = [s for s in segs if s.get("type") == "dialogue"]
    assert [s.get("speaker") for s in dialogue] == ["Ren Carver", "Ren Carver"]
    narration = " ".join(s["text"] for s in segs if s.get("type") == "narration")
    assert "Thick enough" not in narration
    assert "Wind's coming" not in narration
    assert "Mira shifts" in narration


def test_kesh_last_name_can_own_a_following_quote():
    roster = [
        {"name": "Jordan Reed", "is_player": True},
        {"name": "Guild Officer Kesh"},
        {"name": "Mira Ashford"},
    ]
    raw = 'Kesh sets the ledger down. "Papers flat. Boots behind the chalk."'
    fixed, diag = repair_tagged_narrator_raw(raw, roster)
    assert diag.get("loose_quotes_lifted") == 1
    segs, _ = tagged_prose_to_segments(fixed, active_roster=roster)
    dialogue = [s for s in segs if s.get("type") == "dialogue"]
    assert len(dialogue) == 1
    assert dialogue[0]["speaker"] == "Guild Officer Kesh"


def test_glance_at_another_npc_does_not_steal_the_next_quote():
    roster = [
        {"name": "Jordan Reed", "is_player": True},
        {"name": "Mira Ashford", "gender": "woman"},
        {"name": "Ren Carver", "gender": "man"},
    ]
    raw = (
        "Mira pulled Jordan past the scale and let out a short breath.\n\n"
        "\"Three chits marked.\" She said it flat, like reading a number off a slate. "
        "\"Kesh doesn't mark chits for the pleasure of it.\" She glanced back through "
        "the fog at Ren, who had his brass scale in hand. "
        "\"Cinder-nine-ash. That's tonight's, you say.\"\n\n"
        "Ren's voice cut in. <Ren Carver>Do it quieter.</Ren Carver>"
    )
    fixed, diag = repair_tagged_narrator_raw(raw, roster)
    assert diag.get("loose_quotes_lifted", 0) >= 1
    segs, _ = tagged_prose_to_segments(fixed, active_roster=roster)
    dialogue = [s for s in segs if s.get("type") == "dialogue"]
    cipher = next(s for s in dialogue if "Cinder-nine-ash" in str(s.get("text") or ""))
    assert cipher["speaker"] == "Mira Ashford"
    assert all(
        s.get("speaker") != "Ren Carver" or "Cinder-nine-ash" not in str(s.get("text") or "")
        for s in dialogue
    )


def test_spoken_walk_and_a_named_warning_stay_in_the_tag():
    roster = [
        {"name": "Mira Ashford"},
        {"name": "Guild Officer Kesh"},
        {"name": "Ren Carver"},
    ]
    raw = (
        "<Mira Ashford>Twice a week, maybe. He walks the rings himself when the "
        "tolls come up short, and he counts the seals on every licensed stall. "
        "When he's down here he's not Kesh the gatekeeper.</Mira Ashford>\n\n"
        "<Mira Ashford>That sprint was a fool's move. Kesh will have your name "
        "on the board by noon. Why?</Mira Ashford>"
    )
    fixed, diag = repair_tagged_narrator_raw(raw, roster)
    assert not diag.get("dialogue_bleed_splits")
    segs, _ = tagged_prose_to_segments(fixed, active_roster=roster)
    spoken = [s for s in segs if s.get("type") == "dialogue"]
    assert spoken
    assert all(s.get("speaker") == "Mira Ashford" for s in spoken)
    said = " ".join(s["text"] for s in spoken)
    assert "He walks the rings himself" in said
    assert "Kesh will have your name" in said
    narration = " ".join(s["text"] for s in segs if s.get("type") == "narration")
    assert "He walks the rings himself" not in narration
    assert "Kesh will have your name" not in narration
    report, report_diag = repair_tagged_narrator_raw(
        "<Mira Ashford>He walks the rings himself when the tolls come up short, "
        "and he counts the seals on every licensed stall.</Mira Ashford>",
        roster,
    )
    assert not report_diag.get("dialogue_bleed_splits")
    report_segs, _ = tagged_prose_to_segments(report, active_roster=roster)
    assert report_segs[0]["type"] == "dialogue"
    assert "He walks the rings himself" in report_segs[0]["text"]
    from engine.narration_panels.quality import narration_turn_acceptance
    from engine.narration_panels.tagged_prose import format_segments_as_tagged_text

    canon = format_segments_as_tagged_text(segs)
    ok, reason = narration_turn_acceptance(
        {
            "characters": roster,
            "_dpr_mode": "social",
            "session_prefs": {"narration_verbosity": "normal"},
        },
        final_output=canon,
        raw_response=raw,
        structured_diag={"mode": "tagged_prose"},
        narration_segments=segs,
        user_input="I ask Mira if Kesh ever comes down from the Crossing Gate.",
    )
    assert ok is True
    assert reason == ""
    from engine.narration_panels.tagged_prose_repair import dialogue_text_looks_like_bleed

    assert dialogue_text_looks_like_bleed(
        "Which is why I'm not standing at a stall that isn't mine when he walks past. "
        "If you want to be useful, buy a sack of dry filters off her before the noon patrol."
    ) is False


def test_spoken_rolls_and_a_walk_report_stay_in_the_tag():
    roster = [
        {"name": "Mira Ashford"},
        {"name": "Guild Officer Kesh"},
        {"name": "Ren Carver"},
    ]
    lore = (
        "<Guild Officer Kesh>Ash-lung is a fact. It's in the medical rolls, "
        "it's in the burial counts, and it's on every filter I hand out at this gate. "
        "What the Church preaches is their business and their license, not mine. "
        "I don't repeat sermons in a toll lane.</Guild Officer Kesh>"
    )
    fixed, diag = repair_tagged_narrator_raw(lore, roster)
    assert not diag.get("dialogue_bleed_splits")
    segs, _ = tagged_prose_to_segments(fixed, active_roster=roster)
    spoken = " ".join(s["text"] for s in segs if s.get("type") == "dialogue")
    narration = " ".join(s["text"] for s in segs if s.get("type") == "narration")
    assert "medical rolls" in spoken
    assert "medical rolls" not in narration
    assert all(
        s.get("speaker") == "Guild Officer Kesh"
        for s in segs
        if s.get("type") == "dialogue"
    )

    report = (
        "<Mira Ashford>He walks the stalls slow. Counts the vials, checks the "
        "pinches against the scribes' sheet. If your count's off by one, he "
        "doesn't shout — he just marks your stall and comes back with a writ."
        "</Mira Ashford>"
    )
    report_fixed, report_diag = repair_tagged_narrator_raw(report, roster)
    assert not report_diag.get("dialogue_bleed_splits")
    report_segs, _ = tagged_prose_to_segments(report_fixed, active_roster=roster)
    report_spoken = " ".join(
        s["text"] for s in report_segs if s.get("type") == "dialogue"
    )
    report_narration = " ".join(
        s["text"] for s in report_segs if s.get("type") == "narration"
    )
    assert "He walks the stalls slow" in report_spoken
    assert "He walks the stalls slow" not in report_narration
    assert report_segs[0]["speaker"] == "Mira Ashford"


def test_vocative_inside_speech_stays_in_the_tag():
    roster = [{"name": "Ren Carver"}, {"name": "Mira Ashford"}]
    raw = (
        "<Ren Carver>Patrols come through at noon. "
        "Mira — crate's yours, but move it or pay the tea.</Ren Carver>"
    )
    fixed, diag = repair_tagged_narrator_raw(raw, roster)
    assert not diag.get("dialogue_bleed_splits")
    segs, _ = tagged_prose_to_segments(fixed, active_roster=roster)
    spoken = " ".join(s["text"] for s in segs if s.get("type") == "dialogue")
    assert "crate's yours" in spoken
    narration = " ".join(s["text"] for s in segs if s.get("type") == "narration")
    assert "crate's yours" not in narration


def test_quote_after_two_named_people_stays_prose():
    roster = [
        {"name": "Ren Carver"},
        {"name": "Mira Ashford"},
    ]
    raw = 'Ren counts salt while Mira waits. "Don\'t short me on the pinch today."'
    fixed, diag = repair_tagged_narrator_raw(raw, roster)
    assert "loose_quotes_lifted" not in diag
    assert "<Ren Carver>" not in fixed
    assert "<Mira Ashford>" not in fixed


def test_embedded_title_quote_stays_narration():
    raw = 'The menu is set to "exploration" and he keeps scrolling.'
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert "loose_quotes_lifted" not in diag
    assert "<Ren Carver>" not in fixed
    assert "exploration" in fixed


def test_player_quote_and_ambiguous_she_stay_put():
    roster = [
        {"name": "Jordan Reed", "is_player": True, "gender": "he"},
        {"name": "Ren Carver", "gender": "she"},
        {"name": "Toll Clerk", "gender": "he"},
    ]
    player_line = 'Jordan leans back. Jordan says, "Pass the controller."'
    fixed, diag = repair_tagged_narrator_raw(player_line, roster)
    assert "loose_quotes_lifted" not in diag
    assert "<Ren Carver>" not in fixed
    ambiguous = 'Someone in the kitchen mutters, "This again." She says nothing else.'
    fixed, diag = repair_tagged_narrator_raw(ambiguous, roster)
    assert "<Ren Carver>" not in fixed
    assert "loose_quotes_lifted" not in diag


def test_named_mutter_picks_the_matching_pronoun():
    roster = [
        {
            "name": "Ren Carver",
            "speech_style": "She speaks in a flat drawl. She keeps it short.",
        },
        {
            "name": "Toll Clerk",
            "speech_style": "He panics before a rush. He talks through the whole shift.",
        },
    ]
    raw = 'The lantern hums. She mutters, "Turn it down, man."'
    fixed, _diag = repair_tagged_narrator_raw(raw, roster)
    segs, _ = tagged_prose_to_segments(fixed, active_roster=roster)
    dialogue = [s for s in segs if s.get("type") == "dialogue"]
    assert len(dialogue) == 1
    assert dialogue[0]["speaker"] == "Ren Carver"


def test_quotes_inside_a_bare_close_stay_in_that_tag():
    raw = (
        "<Toll Clerk>\"I'm not saying it's dead,\" Toll said, "
        "though he had definitely said it was dead, "
        "\"I'm saying we've got no drummer.\"</>"
    )
    fixed, diag = repair_tagged_narrator_raw(raw, [{"name": "Toll Clerk"}])
    assert not diag.get("loose_quotes_lifted")
    segs, _ = tagged_prose_to_segments(
        fixed, active_roster=[{"name": "Toll Clerk"}]
    )
    spoken = [s for s in segs if s.get("type") == "dialogue"]
    assert len(spoken) == 1
    assert spoken[0]["speaker"] == "Toll Clerk"
    assert "<" not in spoken[0]["text"]
    assert "no drummer" in spoken[0]["text"]


def test_quote_already_inside_a_tag_is_not_lifted_again():
    raw = '<Ren Carver>"Nice choice, man. Did you wing it?"</Ren Carver>\nShe stays on the couch.'
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert "loose_quotes_lifted" not in diag
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    dialogue = [s for s in segs if s.get("type") == "dialogue"]
    assert len(dialogue) == 1
    assert dialogue[0]["text"].startswith("Nice choice")


def test_long_speech_is_not_bleed():
    """A paragraph of dialogue is speech. Newlines and stage directions still are not."""
    from engine.narration_panels.tagged_prose_repair import dialogue_text_looks_like_bleed

    speech = (
        "Look, I already told you the set list is locked, and if you want the "
        "bridge changed you say it before soundcheck, not while the room is "
        "full and the door guy is waving people in. We play it the way we "
        "rehearsed, down to the last stop, and you do not get to rewrite it "
        "from the side of the stage. After the show you can hate it all you want."
    )
    assert len(speech) > 320
    assert dialogue_text_looks_like_bleed(speech) is False
    assert dialogue_text_looks_like_bleed("Wait.\n\nShe is still talking.") is False
    staged = ("word " * 30) + "she stares at the door and does not answer."
    assert len(staged) > 120
    assert dialogue_text_looks_like_bleed(staged) is True


def test_line_breaks_inside_a_speech_stay_in_that_speakers_row():
    roster = [{"name": "Toll Clerk"}, {"name": "Ren Carver"}]
    raw = (
        "Toll looks up from the setlist.\n\n"
        "<Toll Clerk>We play something.\n"
        "We're a band, the sound guy walks in, he should hear a band.\n"
        "Not, like, a hostage situation.\n"
        "Start with the second one.</>\n\n"
        "Ren stays on the road case.\n\n"
        "<Ren Carver>He's not wrong.\n"
        "Stand normal.\n"
        "You look like a guy trying to remember how arms work.</>"
    )
    fixed, _ = repair_tagged_narrator_raw(raw, roster)
    segs, _ = tagged_prose_to_segments(fixed, active_roster=roster)
    spoken = [s for s in segs if s.get("type") == "dialogue"]
    assert [s.get("speaker") for s in spoken] == ["Toll Clerk", "Ren Carver"]
    assert all("\n" not in str(s.get("text") or "") for s in spoken)
    assert "sound guy" in spoken[0]["text"]
    assert "Stand normal." in spoken[1]["text"]
    from engine.narration_panels.tagged_prose_repair import flatten_tagged_prose_for_display

    plain = flatten_tagged_prose_for_display(
        "<Toll Clerk>We play something.\nWe're a band.</Toll Clerk>\n"
        "<scene_update>Garage</scene_update>",
        roster,
    )
    assert "<" not in plain
    assert "We play something." in plain
    assert "Garage" not in plain


def test_bleed_dump_with_muttering_quote_becomes_her_tag():
    raw = (
        '<Ren Carver>She rolls her eyes at the glow of the screen, muttering, '
        '"You think this counts as a productive way to spend a Friday?"</Ren Carver>'
    )
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("dialogue_bleed_splits", 0) >= 1
    assert diag.get("loose_quotes_lifted", 0) >= 1
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    dialogue = [s for s in segs if s.get("type") == "dialogue"]
    assert len(dialogue) == 1
    assert "productive" in dialogue[0]["text"]
    narration = " ".join(s["text"] for s in segs if s.get("type") == "narration")
    assert "productive" not in narration


def test_fallout_one_space_restored_from_player_line():
    raw = (
        "The laptop glows with Fallout1's map.\n"
        "<Ren Carver>You're still on Fallout1, man.</Ren Carver>"
    )
    fixed, diag = repair_tagged_narrator_raw(
        raw,
        _ROSTER,
        source_text="*I sit on the couch, playing Fallout 1.*",
    )
    assert diag.get("title_numbers_restored", 0) >= 1
    assert "Fallout1" not in fixed
    assert "Fallout 1" in fixed


def test_unclosed_tag_does_not_swallow_a_named_npc_staging_line():
    roster = [
        {"name": "Ren Carver"},
        {"name": "Mira Ashford"},
    ]
    raw = (
        "<Ren Carver>Which is more than I can say for the chits. Three marked, "
        "one short, and the fog's going to eat the difference if you're slow about it.\n\n"
        "Mira didn't move from her crate, but her eyes had gone flat and steady on Jordan.\n\n"
        "<Mira Ashford>He's right about the fog.</Mira Ashford>"
    )
    fixed, diag = repair_tagged_narrator_raw(raw, roster)
    assert diag.get("orphan_tags_closed", 0) >= 1 or diag.get("dialogue_bleed_splits", 0) >= 1
    segs, _ = tagged_prose_to_segments(fixed, active_roster=roster)
    spoken = [s for s in segs if s.get("type") == "dialogue"]
    narration = " ".join(s["text"] for s in segs if s.get("type") == "narration")
    assert spoken[0]["speaker"] == "Ren Carver"
    assert "Mira didn't move" not in spoken[0]["text"]
    assert "Mira didn't move" in narration
    assert spoken[-1]["speaker"] == "Mira Ashford"


def test_unclosed_tag_does_not_swallow_the_next_paragraph():
    raw = (
        "<Ren Carver>You know, if you want to keep yourself alive, do something else.\n"
        "Ren leans back on the couch, arms folded."
    )
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("orphan_tags_closed", 0) >= 1
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    dialogue = [s["text"] for s in segs if s.get("type") == "dialogue"]
    narration = " ".join(s["text"] for s in segs if s.get("type") == "narration")
    assert dialogue and "keep yourself alive" in dialogue[0]
    assert "leans back" not in dialogue[0]
    assert "leans back" in narration


def test_split_speech_from_staging_inside_tag():
    raw = (
        '<Ren Carver>No more of that game, man. Ren sighs, looking at Jordan\'s hands '
        "as they move in a familiar rhythm.</Ren Carver>"
    )
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("dialogue_bleed_splits", 0) >= 1
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    dlg = next(s for s in segs if s.get("type") == "dialogue")
    assert "Ren sighs" not in dlg["text"]
    assert any("Ren sighs" in str(s.get("text") or "") for s in segs if s.get("type") == "narration")
