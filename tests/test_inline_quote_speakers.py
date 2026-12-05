"""Inline quoted dialogue gets roster speakers (Ren / Mira, not blank)."""

from engine.narration_panels.legacy_prose import narration_to_panels

ROSTER = [
    {"name": "Ren Carver"},
    {"name": "Mira Ashford"},
    {"name": "Sera Voss"},
    {"name": "Jordan Reed"},
]

SAMPLE = (
    "Ren doesn't fill the silence so much as audit it. She points one splintered drumstick "
    "across the table like a tiny gavel, tip aimed somewhere between Mira's hoodie and "
    "Sera's suitcase. \"If the next word out of your mouth is 'vibes,' I'm leaving and "
    "taking the sugar with me.\" Mira blinks, already mid-flinch. \"I got a League notice. "
    "Formal. I figured Second Cup was safer than my living room exploding into coins.\" "
    "The espresso machine hisses like it's taking sides."
)


def test_inline_quotes_get_kim_and_scott():
    panels = narration_to_panels(SAMPLE, characters=ROSTER, player_name="Jordan Reed")
    dialogue = [p for p in panels if p.get("type") == "dialogue"]
    assert len(dialogue) >= 2
    assert dialogue[0].get("speaker") == "Ren Carver"
    assert dialogue[1].get("speaker") == "Mira Ashford"
