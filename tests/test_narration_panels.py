"""Narration → panel splitting for play UI."""

from engine.narration_panels import narration_to_panels, validate_patched_panels


def test_line_dialogue_with_speaker_prefix():
    panels = narration_to_panels('Kesh: "Keep him upright."')
    assert len(panels) == 1
    assert panels[0]["type"] == "dialogue"
    assert panels[0]["speaker"] == "Kesh"
    assert panels[0]["text"] == "Keep him upright."


def test_mixed_prose_splits_dialogue_and_narration():
    raw = (
        'Jordan dives low. Kesh shouts, "Sector four, more sashes!" '
        'Ren Carver lets out a yelp.'
    )
    panels = narration_to_panels(raw)
    types = [p["type"] for p in panels]
    assert "dialogue" in types
    assert "narration" in types
    dlg = next(p for p in panels if p["type"] == "dialogue")
    assert dlg["text"] == "Sector four, more sashes!"
    assert dlg.get("speaker") == "Kesh"


def test_post_quote_she_resolves_to_last_mentioned():
    raw = 'Lane: "Told you, Reed. The Guild doesn\'t do fair."'
    panels = narration_to_panels(raw)
    dlg = next(p for p in panels if p["type"] == "dialogue")
    assert dlg.get("speaker") == "Lane"


def test_julie_paragraph_same_line_she_says():
    raw = (
        'Lane Ash stands in the doorway, glaring at the pair. '
        '"You think you\'re so special, don\'t you, Jordan?" she says, her voice loud.'
    )
    panels = narration_to_panels(
        raw,
        characters=[{"name": "Lane Ash"}, {"name": "Ren Carver"}, {"name": "Jordan Reed"}],
        player_name="Jordan Reed",
    )
    dlg = next(p for p in panels if p["type"] == "dialogue")
    assert dlg.get("speaker") == "Lane Ash"


def test_kim_speaks_up_attribution():
    raw = (
        'Ren Carver, sitting on the couch behind Jordan, speaks up in a monotone drawl, '
        '"Oh, great, here we go again."'
    )
    panels = narration_to_panels(
        raw,
        characters=[{"name": "Ren Carver"}, {"name": "Jordan Reed"}],
    )
    dlg = next(p for p in panels if p["type"] == "dialogue")
    assert dlg.get("speaker") == "Ren Carver"


def test_cross_line_solo_quote_after_julie_narration():
    raw = (
        "Lane Ash stands in the doorway, glaring at Jordan and Ren.\n"
        '"You think you\'re so special, don\'t you, Jordan?"\n'
        "she says, her voice loud and aggressive."
    )
    panels = narration_to_panels(
        raw,
        characters=[{"name": "Lane Ash"}, {"name": "Ren Carver"}, {"name": "Jordan Reed"}],
        player_name="Jordan Reed",
    )
    dlg = next(p for p in panels if p["type"] == "dialogue")
    assert dlg.get("speaker") == "Lane Ash"


def test_novel_dialogue_not_attributed_to_prior_mention():
    raw = (
        'Ren Carver raises an eyebrow, unimpressed.\n'
        '"This isn\'t over, Jordan," she snarls, her voice dripping with venom.'
    )
    panels = narration_to_panels(
        raw,
        characters=[{"name": "Ren Carver"}, {"name": "Lane Ash"}, {"name": "Jordan Reed"}],
        player_name="Jordan Reed",
    )
    dlg = next(p for p in panels if p["type"] == "dialogue")
    assert dlg["text"] == "This isn't over, Jordan."
    # Single roster mention in previous line attributes solo dialogue.
    assert dlg.get("speaker") == "Ren Carver"


def test_strict_name_prefix_after_action_line():
    raw = 'Ren Carver raises an eyebrow.\nLane: "This isn\'t over, Jordan."'
    panels = narration_to_panels(raw)
    dlg = next(p for p in panels if p["type"] == "dialogue")
    assert dlg.get("speaker") == "Lane"
    assert dlg["text"] == "This isn't over, Jordan."


def test_pending_speaker_label_multiline():
    raw = 'Lane:\n"This isn\'t over, Jordan."'
    panels = narration_to_panels(raw)
    assert len(panels) == 1
    assert panels[0]["speaker"] == "Lane"
    assert panels[0]["text"] == "This isn't over, Jordan."


def test_attribution_does_not_use_pronoun_speaker():
    raw = 'Mira Ashford slides back.\nMira Ashford: "Safe?"'
    panels = narration_to_panels(raw)
    dlg = next(p for p in panels if p["type"] == "dialogue")
    assert dlg["text"] == "Safe?"
    assert dlg.get("speaker") == "Mira Ashford"


def test_multiline_speaker_lines():
    raw = 'Kesh: "Keep him upright."\nMira: "Don\'t die on my boots, Reed."'
    panels = narration_to_panels(raw)
    assert len(panels) == 2
    assert panels[0]["speaker"] == "Kesh"
    assert panels[1]["speaker"] == "Mira"


def test_strips_attribution_comma_from_dialogue():
    raw = '"State your business or clear the hall," Kesh commands, his voice flat.'
    panels = narration_to_panels(raw)
    dlg = next(p for p in panels if p["type"] == "dialogue")
    assert dlg["text"] == "State your business or clear the hall."
    assert dlg.get("speaker") == "Kesh"


def test_post_quote_commands_resolves_speaker():
    raw = '"Hall\'s only empty if you aren\'t buying," Ren adds, his words tumbling out.'
    panels = narration_to_panels(raw)
    dlg = next(p for p in panels if p["type"] == "dialogue")
    assert dlg["text"] == "Hall's only empty if you aren't buying."
    assert dlg.get("speaker") == "Ren"


def test_officer_dialogue_not_attributed_to_pc():
    raw = (
        'A gray-sashed officer eyes Jordan Reed with suspicion, their hand resting on the hilt of their sword. '
        '"Can I help you, traveler?" they ask, their voice firm but not unfriendly.'
    )
    panels = narration_to_panels(raw, player_name="Jordan Reed")
    dlg = next(p for p in panels if p["type"] == "dialogue")
    assert dlg["text"] == "Can I help you, traveler?"
    assert dlg.get("speaker") is None


def test_validate_patched_panels_rejects_unknown_speaker():
    roster = [{"name": "Jordan Reed"}, {"name": "Mira Ashford"}]
    _ok, err = validate_patched_panels(
        [{"type": "dialogue", "speaker": "Lane Ash", "text": "Hello."}],
        active_roster=roster,
    )
    assert err and "not on active roster" in err


def test_validate_patched_panels_rejects_empty_list():
    _ok, err = validate_patched_panels([], active_roster=[{"name": "Kesh"}])
    assert err and "non-empty" in err


def test_validate_patched_panels_rejects_blank_text():
    _ok, err = validate_patched_panels(
        [{"type": "narration", "text": "   "}],
        active_roster=[{"name": "Kesh"}],
    )
    assert err and "narration text" in err


def test_validate_patched_panels_accepts_roster_speaker():
    roster = [{"name": "Jordan Reed"}, {"name": "Mira Ashford"}]
    panels, err = validate_patched_panels(
        [
            {"type": "narration", "text": "The caldera wind picks up."},
            {"type": "dialogue", "speaker": "mira ashford", "text": "Stay low."},
        ],
        active_roster=roster,
    )
    assert err is None
    assert panels is not None
    assert panels[1]["speaker"] == "Mira Ashford"
