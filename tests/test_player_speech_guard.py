"""Player lines stay the player's, and a private aside is not answered by the room."""

from engine.narration_panels.player_speech import (
    enforce_player_speech,
    player_engagement_prompt_block,
    player_speech_prompt_block,
    player_spoken_lines,
    private_hearers,
)

JORDAN = (
    "*I raise an eyebrow, lowering my voice so only Ren hears.*\n"
    '"Really? Does he do that?"\n'
    "*I ask, intrigued. She does know Mira the best, probably.*"
)
ROSTER = [{"name": "Jordan Reed", "is_player": True}, {"name": "Ren Carver"}, {"name": "Mira Ashford"}]

ASLEEP = (
    "*I've already fallen asleep, so she's just rambling to herself. "
    "I know she'll go back to sleep too, so I'm just fine.*"
)


def test_no_dialogue_engagement_block_discourages_air_monologue():
    block = player_engagement_prompt_block(ASLEEP, ROSTER, player_name="Jordan Reed")
    assert "did not speak aloud" in block
    assert "keep their voice silent" in block


def test_whisper_extracts_the_spoken_line_and_ren_as_hearer():
    assert player_spoken_lines(JORDAN) == ["Really? Does he do that?"]
    assert private_hearers(JORDAN, ROSTER) == ["Ren Carver"]


def test_prompt_names_the_line_and_the_only_hearer():
    block = player_speech_prompt_block(JORDAN, ROSTER, player_name="Jordan Reed")
    assert "Really? Does he do that?" in block
    assert "Only Ren Carver heard" in block
    assert "Jordan Reed already spoke" in block


def test_echo_and_outsider_reply_are_dropped():
    doc = {
        "narration": (
            "Jordan leans in, voice low enough that only Ren hears, eyebrows raised. "
            "[[D1:Ren Carver]] Mira glances up, coffee cup in hand. [[D2:Mira Ashford]]"
        ),
        "dialogue": [
            {"id": "D1", "speaker": "Ren Carver", "text": "Really? Does he do that?"},
            {"id": "D2", "speaker": "Mira Ashford", "text": "Yeah, he does that sometimes, man."},
        ],
    }
    out, dropped = enforce_player_speech(
        doc, user_input=JORDAN, roster=ROSTER, player_name="Jordan Reed"
    )
    assert [row["reason"] for row in dropped] == ["player_line_echo", "not_private_hearer"]
    assert out["dialogue"] == []
    assert "[[D1:" not in out["narration"]
    assert "[[D2:" not in out["narration"]
    assert "Mira glances up" in out["narration"]


def test_ren_can_answer_a_whisper_in_her_own_words():
    doc = {
        "narration": "Ren doesn't look up from the seam. [[D1:Ren Carver]]",
        "dialogue": [
            {"id": "D1", "speaker": "Ren Carver", "text": "He tunes for twenty minutes and then blames the monitor."},
        ],
    }
    out, dropped = enforce_player_speech(
        doc, user_input=JORDAN, roster=ROSTER, player_name="Jordan Reed"
    )
    assert dropped == []
    assert out["dialogue"][0]["text"].startswith("He tunes")
