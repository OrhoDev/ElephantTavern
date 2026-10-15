"""Player lines stay the player's, and a private aside is not answered by the room."""

from engine.narration_panels.player_speech import (
    enforce_player_speech,
    player_engagement_prompt_block,
    player_speech_prompt_block,
    player_spoken_lines,
    private_hearers,
)

JACK = (
    "*I raise an eyebrow, lowering my voice so only Kim hears.*\n"
    '"Really? Does he do that?"\n'
    "*I ask, intrigued. She does know Scott the best, probably.*"
)
ROSTER = [{"name": "Jack Doyle", "is_player": True}, {"name": "Kim Pine"}, {"name": "Scott Pilgrim"}]

ASLEEP = (
    "*I've already fallen asleep, so she's just rambling to herself. "
    "I know she'll go back to sleep too, so I'm just fine.*"
)


def test_no_dialogue_engagement_block_discourages_air_monologue():
    block = player_engagement_prompt_block(ASLEEP, ROSTER, player_name="Jack Doyle")
    assert "did not speak aloud" in block
    assert "player_prose" in block
    assert "mind-read" in block.lower() or "not spoken" in block.lower()


def test_whisper_extracts_the_spoken_line_and_kim_as_hearer():
    assert player_spoken_lines(JACK) == ["Really? Does he do that?"]
    assert private_hearers(JACK, ROSTER) == ["Kim Pine"]


def test_prompt_names_the_line_and_the_only_hearer():
    block = player_speech_prompt_block(JACK, ROSTER, player_name="Jack Doyle")
    assert "Really? Does he do that?" in block
    assert "Only Kim Pine heard" in block
    assert "Jack Doyle already said" in block


def test_echo_and_outsider_reply_are_dropped():
    doc = {
        "narration": (
            "Jack leans in, voice low enough that only Kim hears, eyebrows raised. "
            "[[D1:Kim Pine]] Scott glances up, coffee cup in hand. [[D2:Scott Pilgrim]]"
        ),
        "dialogue": [
            {"id": "D1", "speaker": "Kim Pine", "text": "Really? Does he do that?"},
            {"id": "D2", "speaker": "Scott Pilgrim", "text": "Yeah, he does that sometimes, man."},
        ],
    }
    out, dropped = enforce_player_speech(
        doc, user_input=JACK, roster=ROSTER, player_name="Jack Doyle"
    )
    assert [row["reason"] for row in dropped] == ["player_line_echo", "not_private_hearer"]
    assert out["dialogue"] == []
    assert "[[D1:" not in out["narration"]
    assert "[[D2:" not in out["narration"]
    assert "Scott glances up" in out["narration"]


def test_kim_can_answer_a_whisper_in_her_own_words():
    doc = {
        "narration": "Kim doesn't look up from the seam. [[D1:Kim Pine]]",
        "dialogue": [
            {"id": "D1", "speaker": "Kim Pine", "text": "He tunes for twenty minutes and then blames the monitor."},
        ],
    }
    out, dropped = enforce_player_speech(
        doc, user_input=JACK, roster=ROSTER, player_name="Jack Doyle"
    )
    assert dropped == []
    assert out["dialogue"][0]["text"].startswith("He tunes")
