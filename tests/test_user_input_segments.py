from engine.user_input_segments import (
    format_segments_for_prompt,
    parse_user_input_segments,
    segments_have_markup,
    strip_user_thought_quotes,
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
        {"type": "action", "text": "I stumble back."},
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
    assert "<player_thought>I run.</player_thought>" in out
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


def test_action_emphasis():
    assert parse_user_input_segments("**I slam the door.**") == [
        {"type": "action_emphasis", "text": "I slam the door."}
    ]


def test_asterisk_quoted_thought():
    assert parse_user_input_segments('*"He will not last."*') == [
        {"type": "action", "text": "He will not last."}
    ]


def test_asterisk_action_thought_dialogue():
    segs = parse_user_input_segments(
        '*Retsu lunges.* *"Too slow."* "You swung at wind."'
    )
    assert segs == [
        {"type": "action", "text": "Retsu lunges."},
        {"type": "action", "text": "Too slow."},
        {"type": "dialogue", "text": "You swung at wind."},
    ]


def test_plain_narration():
    assert parse_user_input_segments("Jordan scans the crowd.") == [
        {"type": "narration", "text": "Jordan scans the crowd."}
    ]
