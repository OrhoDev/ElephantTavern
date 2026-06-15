from engine.text_format import normalize_opening_message


def test_normalize_opening_message_preserves_newlines():
    raw = "*line one*\n\"Hello there.\""
    out = normalize_opening_message(raw)
    assert out.startswith("*Line one*")
    assert "\n" in out
    assert '"Hello there."' in out


def test_normalize_opening_message_keeps_wrapping_quotes():
    raw = '"Look, I\'ve got a double shift at six. If you\'re not, please go away."'
    out = normalize_opening_message(raw)
    assert out.startswith('"')
    assert out.endswith('"')
    assert "please go away." in out
