from engine.message_format import MESSAGE_FORMAT_PROMPT_BLOCK, format_user_action_for_prompt


def test_format_user_action_no_outer_quotes():
    assert format_user_action_for_prompt("Alex", '"Hey." *waves*') == 'Alex: "Hey." *waves*'
    assert '"' not in format_user_action_for_prompt("You", "plain prose")[:6]


def test_message_format_block_present():
    assert "double quotes" in MESSAGE_FORMAT_PROMPT_BLOCK.lower()
    assert "asterisk" in MESSAGE_FORMAT_PROMPT_BLOCK.lower()
    assert "no required order" in MESSAGE_FORMAT_PROMPT_BLOCK.lower()
