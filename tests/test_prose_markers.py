from engine.message_format import (
    MESSAGE_FORMAT_PROMPT_BLOCK,
    compose_prose_markers_prompt_block,
    format_user_action_for_prompt,
    load_prose_markers,
    save_prose_markers,
)
from engine.user_input_segments import (
    DEFAULT_PROSE_MARKERS,
    normalize_prose_markers,
    parse_user_input_segments,
    wrap_pair,
)


def test_wrap_pair_reverse_nested_thought():
    assert wrap_pair('*"') == ('*"', '"*')
    assert wrap_pair("*") == ("*", "*")
    assert wrap_pair("") == ("", "")
    assert wrap_pair("[[...]]") == ("[[", "]]")


def test_normalize_defaults_and_collision():
    assert normalize_prose_markers({}) == dict(DEFAULT_PROSE_MARKERS)
    collided = normalize_prose_markers({"action": "*", "thought": "*"})
    assert collided["action"] == "*"
    assert collided["thought"] != "*"


def test_parse_default_mixed_line_unchanged():
    segs = parse_user_input_segments(
        'Jordan tenses. *I stumble back.* \'Don\'t pass out.\' "Hey—"'
    )
    assert segs == [
        {"type": "narration", "text": "Jordan tenses."},
        {"type": "prose", "text": "I stumble back."},
        {"type": "narration", "text": " 'Don't pass out.'"},
        {"type": "dialogue", "text": "Hey—"},
    ]


def test_default_prompt_block_only_configured_wrappers():
    block = compose_prose_markers_prompt_block(DEFAULT_PROSE_MARKERS)
    assert '"..."' in block or '"...' in block
    assert "*...*" in block
    assert "unmarked / plain prose" not in block
    assert "thought (internal thought" not in block
    assert "'...'" not in block


def test_parse_custom_tilde_action():
    markers = {
        "narration": "",
        "action": "~",
        "dialogue": '"',
        "thought": "'",
    }
    segs = parse_user_input_segments('~I wave.~ "Hi."', markers)
    assert segs == [
        {"type": "prose", "text": "I wave."},
        {"type": "dialogue", "text": "Hi."},
    ]


def test_format_user_action_respects_custom_markers():
    markers = {
        "narration": "",
        "action": "#",
        "dialogue": '"',
        "thought": "'",
    }
    out = format_user_action_for_prompt("Alex", '#I nod.# "Okay."', markers=markers)
    assert "<player_prose>I nod.</player_prose>" in out
    assert "<player_dialogue>Okay.</player_dialogue>" in out


def test_save_and_load_app_wide_markers():
    saved = save_prose_markers({"action": "~", "thought": "#", "dialogue": '"', "narration": ""})
    assert saved["action"] == "~"
    assert saved["thought"] == "#"
    loaded = load_prose_markers()
    assert loaded["action"] == "~"
    assert loaded["thought"] == "#"


def test_prompt_block_teaches_custom_thought_wrapper():
    block = compose_prose_markers_prompt_block(
        {"thought": "#", "action": "*", "dialogue": '"', "narration": ""}
    )
    assert "#...#" in block
    assert "thought" in block
    assert "<prose_markers>" in block
    assert "player_dialogue" in MESSAGE_FORMAT_PROMPT_BLOCK


def test_compile_system_prompt_includes_prose_markers():
    from engine.context.runtime import compile_system_prompt

    save_prose_markers({"thought": "%%", "action": "*", "dialogue": '"', "narration": ""})
    prompt = compile_system_prompt("tier2", "Player", context={})
    assert "<prose_markers>" in prompt
    assert "%%...%%" in prompt
    assert "roster element tags" in prompt


def test_compile_omits_default_markers_and_prompt_tags():
    from engine.context.runtime import compile_system_prompt
    from engine.user_input_segments import DEFAULT_PROSE_MARKERS

    save_prose_markers(DEFAULT_PROSE_MARKERS)
    prompt = compile_system_prompt("tier2", "Player", context={})
    assert "<prose_markers>" not in prompt
    assert "<prompt_tags>" not in prompt
    assert "<protocol>" in prompt
    assert "<output_contract>" in prompt
