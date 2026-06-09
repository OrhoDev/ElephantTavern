from engine.text_format import normalize_opening_message, strip_outer_wrapping_quotes


def test_strip_outer_wrapping_quotes_only_when_whole_string_wrapped():
    assert strip_outer_wrapping_quotes('"hello"') == "hello"
    assert strip_outer_wrapping_quotes("\u201chello\u201d") == "hello"
    assert strip_outer_wrapping_quotes("'hello'") == "hello"
    assert strip_outer_wrapping_quotes('*waves* "hi"') == '*waves* "hi"'
    assert strip_outer_wrapping_quotes('He says, "hello"') == 'He says, "hello"'


def test_normalize_opening_message_preserves_newlines():
    raw = "*line one*\n\"Hello there.\""
    out = normalize_opening_message(raw)
    assert out.startswith("*Line one*")
    assert "\n" in out
    assert '"Hello there."' in out
