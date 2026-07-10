"""Narration → panel splitting for play UI."""

from engine.narration_panels import narration_to_panels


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
    raw = (
        'Mira Ashford slides her foot back. '
        '"Told you, Reed. The Guild doesn\'t do fair," she mutters.'
    )
    panels = narration_to_panels(raw)
    dlg = next(p for p in panels if p["type"] == "dialogue")
    assert dlg.get("speaker") == "Mira Ashford"


def test_attribution_does_not_use_pronoun_speaker():
    raw = 'Mira Ashford slides back. "Safe?" she mutters, her voice low.'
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
