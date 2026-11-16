"""Tagged narrator format repair."""

from engine.narration_panels.tagged_prose import tagged_prose_to_segments
from engine.narration_panels.tagged_prose_repair import (
    repair_tagged_narrator_raw,
    segments_have_leaked_roster_tags,
)

_ROSTER = [{"name": "Kim Pine", "char_key": "kim_pine"}]


def test_screenplay_line_to_tags():
    raw = 'Kim Pine: "You smell like radiator dust."\nShe folds her arms.'
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("screenplay_converted") == 1
    assert "<Kim Pine>" in fixed
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    assert any(s.get("type") == "dialogue" for s in segs)
    assert not segments_have_leaked_roster_tags(segs, _ROSTER)


def test_escaped_close_tag_is_a_real_close():
    raw = "<Kim Pine>Yeah. He's got an ex.&lt;/Kim Pine&gt;"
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
        "Kim watched the sign.\n"
        "<Kim Pine>Anyway. You asked, that's all.&</>\n"
        "She killed the heat."
    )
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("amp_before_close") == 1
    assert "&</>" not in fixed
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    assert [s["type"] for s in segs] == ["narration", "dialogue", "narration"]
    assert segs[1]["text"] == "Anyway. You asked, that's all."
    raw = "<Kim Pine>Line one without close\nMore narration."
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("orphan_tags_closed", 0) >= 1
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    assert not segments_have_leaked_roster_tags(segs, _ROSTER)


def test_leak_detected_without_repair():
    raw = "<Kim Pine>still open\nNarration."
    segs, _ = tagged_prose_to_segments(raw, active_roster=_ROSTER)
    assert segments_have_leaked_roster_tags(segs, _ROSTER)


def test_merge_glued_same_speaker_tags_and_empty_tag():
    raw = (
        "<Kim Pine>Hey.</Kim Pine><Kim Pine>Second line.</Kim Pine>\n"
        "<Kim Pine>Line.</Kim Pine><Kim Pine>She flicks her phone and sighs.</Kim Pine>"
    )
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("same_speaker_tags_merged", 0) >= 1
    assert diag.get("empty_tags_removed", 0) >= 0
    assert "</Kim Pine><Kim Pine>" not in fixed.replace(" ", "")
    assert "Hey. Second line." in fixed
    assert "</Kim Pine><Kim Pine>" not in fixed.replace(" ", "")
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    dialogue = [s for s in segs if s.get("type") == "dialogue"]
    assert len(dialogue) == 1
    assert not any("She flicks" in str(s.get("text") or "") for s in dialogue)


def test_loose_quote_after_she_mutters_becomes_her_tag():
    raw = (
        "She leans back on the couch, drumsticks clacking on the pad. She mutters,\n"
        '"Yeah, sure, that game\'s a great way to spend a Friday, man."'
    )
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("loose_quotes_lifted") == 1
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    dialogue = [s for s in segs if s.get("type") == "dialogue"]
    assert len(dialogue) == 1
    assert dialogue[0]["speaker"] == "Kim Pine"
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


def test_embedded_title_quote_stays_narration():
    raw = 'The menu is set to "exploration" and he keeps scrolling.'
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert "loose_quotes_lifted" not in diag
    assert "<Kim Pine>" not in fixed
    assert "exploration" in fixed


def test_player_quote_and_ambiguous_she_stay_put():
    roster = [
        {"name": "Jack Doyle", "is_player": True, "gender": "he"},
        {"name": "Kim Pine", "gender": "she"},
        {"name": "Stephen Stills", "gender": "he"},
    ]
    player_line = 'Jack leans back. Jack says, "Pass the controller."'
    fixed, diag = repair_tagged_narrator_raw(player_line, roster)
    assert "loose_quotes_lifted" not in diag
    assert "<Kim Pine>" not in fixed
    ambiguous = 'Someone in the kitchen mutters, "This again." She says nothing else.'
    fixed, diag = repair_tagged_narrator_raw(ambiguous, roster)
    assert "<Kim Pine>" not in fixed
    assert "loose_quotes_lifted" not in diag


def test_named_mutter_picks_the_matching_pronoun():
    roster = [
        {
            "name": "Kim Pine",
            "speech_style": "She speaks in a flat drawl. She keeps it short.",
        },
        {
            "name": "Stephen Stills",
            "speech_style": "He panics before a show. He talks through the whole set.",
        },
    ]
    raw = 'The amp hums. She mutters, "Turn it down, man."'
    fixed, _diag = repair_tagged_narrator_raw(raw, roster)
    segs, _ = tagged_prose_to_segments(fixed, active_roster=roster)
    dialogue = [s for s in segs if s.get("type") == "dialogue"]
    assert len(dialogue) == 1
    assert dialogue[0]["speaker"] == "Kim Pine"


def test_quote_already_inside_a_tag_is_not_lifted_again():
    raw = '<Kim Pine>"Nice choice, man. Did you wing it?"</Kim Pine>\nShe stays on the couch.'
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert "loose_quotes_lifted" not in diag
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    dialogue = [s for s in segs if s.get("type") == "dialogue"]
    assert len(dialogue) == 1
    assert dialogue[0]["text"].startswith("Nice choice")


def test_bleed_dump_with_muttering_quote_becomes_her_tag():
    raw = (
        '<Kim Pine>She rolls her eyes at the glow of the screen, muttering, '
        '"You think this counts as a productive way to spend a Friday?"</Kim Pine>'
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
        "<Kim Pine>You're still on Fallout1, man.</Kim Pine>"
    )
    fixed, diag = repair_tagged_narrator_raw(
        raw,
        _ROSTER,
        source_text="*I sit on the couch, playing Fallout 1.*",
    )
    assert diag.get("title_numbers_restored", 0) >= 1
    assert "Fallout1" not in fixed
    assert "Fallout 1" in fixed


def test_unclosed_tag_does_not_swallow_the_next_paragraph():
    raw = (
        "<Kim Pine>You know, if you want to keep yourself alive, do something else.\n"
        "Kim leans back on the couch, arms folded."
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
        '<Kim Pine>No more of that game, man. Kim sighs, looking at Jack\'s hands '
        "as they move in a familiar rhythm.</Kim Pine>"
    )
    fixed, diag = repair_tagged_narrator_raw(raw, _ROSTER)
    assert diag.get("dialogue_bleed_splits", 0) >= 1
    segs, _ = tagged_prose_to_segments(fixed, active_roster=_ROSTER)
    dlg = next(s for s in segs if s.get("type") == "dialogue")
    assert "Kim sighs" not in dlg["text"]
    assert any("Kim sighs" in str(s.get("text") or "") for s in segs if s.get("type") == "narration")
