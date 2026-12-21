from engine.user_input_segments import (
    format_segments_for_prompt,
    parse_user_input_segments,
    segments_have_markup,
    user_body_for_play,
)


def test_user_body_strips_name_prefix():
    assert user_body_for_play('Jordan Reed: "Hello"', "Jordan Reed") == '"Hello"'


def test_parse_mixed_line():
    segs = parse_user_input_segments(
        'Jordan tenses. *I stumble back.* \'Don\'t pass out.\' "Hey—"'
    )
    assert segs == [
        {"type": "narration", "text": "Jordan tenses."},
        {"type": "prose", "text": "I stumble back."},
        {"type": "narration", "text": " 'Don't pass out.'"},
        {"type": "dialogue", "text": "Hey—"},
    ]


def test_thought_gap_space():
    markers = {"narration": "", "action": "*", "dialogue": '"', "thought": "'"}
    segs = parse_user_input_segments("'I'll kill him' I thought.", markers)
    assert segs[1]["text"].startswith(" ")


def test_format_structured_prompt():
    segs = parse_user_input_segments('"Stop!" *I run.*')
    out = format_segments_for_prompt("Alex", segs)
    assert "<player_dialogue>Stop!</player_dialogue>" in out
    assert "<player_prose>I run.</player_prose>" in out
    assert out.startswith("Alex:")


def test_segments_have_markup_plain():
    body = "Jordan scans the room."
    segs = parse_user_input_segments(body)
    assert segments_have_markup(segs, body) is False


def test_parse_dialogue_thought_dialogue():
    markers = {"narration": "", "action": "*", "dialogue": '"', "thought": "'"}
    segs = parse_user_input_segments(
        '"Bastards!" \'I manage to duck under and shove them aside, crashing into Ren\'s stall.\' "Gah..."',
        markers,
    )
    assert segs == [
        {"type": "dialogue", "text": "Bastards!"},
        {
            "type": "thought",
            "text": "I manage to duck under and shove them aside, crashing into Ren's stall.",
        },
        {"type": "dialogue", "text": "Gah..."},
    ]


def test_parse_mid_sentence_thought():
    markers = {"narration": "", "action": "*", "dialogue": '"', "thought": "'"}
    segs = parse_user_input_segments(
        "Reed decides to keep yelling, 'I'm being loud', he tells himself.",
        markers,
    )
    assert segs == [
        {"type": "narration", "text": "Reed decides to keep yelling,"},
        {"type": "thought", "text": "I'm being loud"},
        {"type": "narration", "text": ", he tells himself."},
    ]


def test_prose_emphasis():
    assert parse_user_input_segments("**I slam the door.**") == [
        {"type": "prose_emphasis", "text": "I slam the door."}
    ]


def test_asterisk_quoted_is_prose_catch_all():
    assert parse_user_input_segments('*"He will not last."*') == [
        {"type": "prose", "text": "He will not last."}
    ]


def test_asterisk_prose_and_dialogue():
    segs = parse_user_input_segments(
        '*Retsu lunges.* *"Too slow."* "You swung at wind."'
    )
    assert segs == [
        {"type": "prose", "text": "Retsu lunges."},
        {"type": "prose", "text": "Too slow."},
        {"type": "dialogue", "text": "You swung at wind."},
    ]


def test_asterisk_spans_are_all_prose():
    segs = parse_user_input_segments(
        '*I raise an eyebrow.* "Really?" *I ask, intrigued. She does know Mira the best, probably.*'
    )
    assert segs[0]["type"] == "prose"
    assert segs[1]["type"] == "dialogue"
    assert segs[2]["type"] == "prose"


def test_internal_question_asterisks_are_prose():
    segs = parse_user_input_segments(
        '*Is that Ren...standing up for me?*\n'
        '"You\'re leaving?"\n'
        "*That's a bit rude, given that they're the ones that invited us.*"
    )
    assert [s["type"] for s in segs] == ["prose", "dialogue", "prose"]


def test_plain_narration():
    assert parse_user_input_segments("Jordan scans the crowd.") == [
        {"type": "narration", "text": "Jordan scans the crowd."}
    ]


def test_asleep_asterisk_block_is_prose():
    s = (
        "*I've already fallen asleep, so she's just rambling to herself. "
        "I know she'll go back to sleep too, so I'm just fine.*"
    )
    segs = parse_user_input_segments(s)
    assert len(segs) == 1
    assert segs[0]["type"] == "prose"


def test_analyst_turn_message_tags_prose_not_raw_asterisks():
    from engine.analyst.context import assemble_analyst_turn_message

    msg = assemble_analyst_turn_message(
        "Jordan Reed",
        '*Is that Ren?* "Hey."',
        "Ren looks over.",
        context={},
    )
    assert "<player_prose>Is that Ren?</player_prose>" in msg
    assert "<player_dialogue>Hey.</player_dialogue>" in msg
