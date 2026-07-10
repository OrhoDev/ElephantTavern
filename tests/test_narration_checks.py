"""Post-narration grounding checks."""

from engine.narration_checks import check_weapon_prose_vs_state


def test_weapon_check_empty_when_no_npcs_in_roster():
    """Solo scenes pass an empty NPC list — officer pronouns must not flag the PC."""
    narration = (
        'A gray-sashed officer eyes Jordan Reed with suspicion, their hand resting on the hilt of their sword. '
        '"Can I help you, traveler?" they ask.'
    )
    violations = check_weapon_prose_vs_state(narration, [], proximity_chars=160)
    assert violations == []


def test_weapon_check_flags_npc_without_gear():
    narration = 'Kesh rests his hand on the hilt and waits.'
    npc = {
        "name": "Kesh",
        "appearance": "no sword",
        "state": {"inventory": []},
    }
    violations = check_weapon_prose_vs_state(narration, [npc], proximity_chars=160)
    assert len(violations) == 1
    assert violations[0]["character"] == "Kesh"
